import datetime
import json
import os
import pandas as pd
from career_monitor import check_career_pages
from llm_evaluator import get_client, evaluate_career_page
from email_reader import fetch_linkedin_alerts

DB_FILE = "data/jobs_db.json"


def load_db() -> list[dict]:
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_db(jobs: list[dict]) -> None:
    os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(jobs, f, indent=2, ensure_ascii=False)


def run_jobspy_search() -> list[dict]:
    """Cerca annunci recenti su Indeed/LinkedIn nell'area ovest Milano."""
    try:
        from jobspy import scrape_jobs
    except ImportError:
        print("[WARN] python-jobspy non installato, salto questo step.")
        return []

    queries = [
        "R&D Engineer",
        "Test Engineer",
        "Validation Engineer",
        "Project Engineer energia",
    ]
    results = []

    for q in queries:
        print(f"[JOBSPY] Ricerca: {q}")
        try:
            df = scrape_jobs(
                site_name=["indeed"],
                search_term=q,
                location="Magenta, Lombardy, Italy",
                distance=25,
                results_wanted=10,
                hours_old=48,
                country_indeed="Italy",
            )
            if df is None or df.empty:
                continue

            for _, row in df.iterrows():
                desc = str(row.get("description", ""))
                if len(desc) < 100:
                    continue
                results.append({
                    "azienda": str(row.get("company", "N/A")),
                    "comune": str(row.get("location", "N/A")),
                    "url": str(row.get("job_url", "")),
                    "testo": f"Titolo: {row.get('title', '')}\n\n{desc[:10000]}",
                })
        except Exception as e:
            print(f"[ERRORE JOBSPY] Query '{q}': {e}")

    return results


def main():
    client = get_client()
    db = load_db()
    seen_keys = {f"{j.get('azienda', '').lower()}|{j.get('titolo', '').lower()}" for j in db}
    today = datetime.date.today().isoformat()
    new_count = 0

    # 1. Controllo pagine Carriera aziendali (solo quelle cambiate rispetto all'ultimo run)
    print("=== 1. CONTROLLO PAGINE CARRIERA ===")
    changed_pages = check_career_pages("data/companies.csv")

    # 2. Ricerca ibrida su Indeed/LinkedIn
    print("\n=== 2. RICERCA JOBSPY ===")
    jobspy_pages = run_jobspy_search()

    # 3. Lettura avvisi LinkedIn inoltrati su Gmail
    print("\n=== 3. LETTURA EMAIL LINKEDIN ===")
    email_pages = fetch_linkedin_alerts(days_back=3)

    # Uniamo tutto per passarlo a Gemini
    all_candidates = changed_pages + jobspy_pages + email_pages
    print(f"\n=== 3. VALUTAZIONE LLM ({len(all_candidates)} elementi da analizzare) ===")

    for item in all_candidates:
        evaluated = evaluate_career_page(client, item)
        for job in evaluated:
            key = f"{job.get('azienda', '').lower()}|{job.get('titolo', '').lower()}"
            if key in seen_keys:
                continue
            job["data_rilevazione"] = today
            job["stato"] = "Nuovo"
            db.append(job)
            seen_keys.add(key)
            new_count += 1
            print(f"  + [{job['match_score']}/10] {job['titolo']} @ {job['azienda']}")

    # Ordina per punteggio decrescente e poi data
    db.sort(key=lambda x: (x.get("match_score", 0), x.get("data_rilevazione", "")), reverse=True)
    save_db(db)
    print(f"\nCompletato. Nuovi annunci salvati: {new_count} (Totale DB: {len(db)})")


if __name__ == "__main__":
    main()
