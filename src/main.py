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


def run_jobspy_search(seen_urls: set[str], seen_keys: set[str]) -> list[dict]:
    """Cerca annunci degli ultimi 3 mesi su Indeed nel raggio di 30 km da Ossona."""
    try:
        from jobspy import scrape_jobs
    except ImportError:
        print("[WARN] python-jobspy non installato, salto questo step.")
        return []

    queries = [
        '"R&D Engineer" OR "Ricerca e Sviluppo"',
        '"Test Engineer" OR "Validation Engineer" OR "Collaudo"',
        '"Reliability Engineer" OR "Failure Analysis" OR "DFMEA"',
        '"Systems Engineer" OR "System Engineer"',
        '"Project Engineer" (energia OR compressori OR turbine OR idraulica OR impianti)',
        '"Ingegnere Energetico" OR "Termodinamico"',
    ]
    results = []
    batch_urls = set()

    for q in queries:
        print(f"[JOBSPY] Ricerca: {q}")
        try:
            df = scrape_jobs(
                site_name=["indeed"],
                search_term=q,
                location="Ossona, Lombardy, Italy",
                distance=30,
                results_wanted=25,
                hours_old=2160,  # ultimi 90 giorni (3 mesi)
                country_indeed="Italy",
            )
            if df is None or df.empty:
                continue

            print(f"  -> {len(df)} risultati grezzi trovati")
            for _, row in df.iterrows():
                desc = str(row.get("description", ""))
                if len(desc) < 100:
                    continue

                url = str(row.get("job_url", "")).strip()
                company = str(row.get("company", "N/A")).strip()
                title = str(row.get("title", "")).strip()
                key = f"{company.lower()}|{title.lower()}"

                # Evita duplicati sia dentro la stessa ricerca sia già presenti nel DB
                if (url and (url in seen_urls or url in batch_urls)) or key in seen_keys:
                    continue

                if url:
                    batch_urls.add(url)

                results.append({
                    "azienda": company,
                    "comune": str(row.get("location", "N/A")),
                    "url": url,
                    "testo": f"Titolo: {title}\n\n{desc[:10000]}",
                })
        except Exception as e:
            print(f"[ERRORE JOBSPY] Query '{q}': {e}")

    print(f"[JOBSPY] Annunci unici nuovi da valutare: {len(results)}")
    return results


def main():
    client = get_client()
    db = load_db()

    # Reset del flag sui vecchi annunci prima della nuova scansione
    for j in db:
        j["nuovo_ultimo_run"] = False

    seen_keys = {f"{j.get('azienda', '').lower()}|{j.get('titolo', '').lower()}" for j in db}
    seen_urls = {str(j.get("url", "")).strip() for j in db if j.get("url")}
    today = datetime.date.today().isoformat()
    new_count = 0

    # 1. Controllo pagine Carriera aziendali (solo quelle cambiate rispetto all'ultimo run)
    print("=== 1. CONTROLLO PAGINE CARRIERA ===")
    changed_pages = check_career_pages("data/companies.csv")

    # 2. Ricerca mirata su Indeed (ultimi 3 mesi, max 30 km da Ossona)
    print("\n=== 2. RICERCA JOBSPY ===")
    jobspy_pages = run_jobspy_search(seen_urls, seen_keys)

    # 3. Lettura avvisi LinkedIn inoltrati su Gmail
    print("\n=== 3. LETTURA EMAIL LINKEDIN ===")
    email_pages = fetch_linkedin_alerts(days_back=3)

    # Uniamo tutto per passarlo a Gemini
    all_candidates = changed_pages + jobspy_pages + email_pages
    print(f"\n=== 4. VALUTAZIONE LLM ({len(all_candidates)} elementi da analizzare) ===")

    for item in all_candidates:
        evaluated = evaluate_career_page(client, item)
        for job in evaluated:
            key = f"{job.get('azienda', '').lower()}|{job.get('titolo', '').lower()}"
            if key in seen_keys:
                continue
            job["data_rilevazione"] = today
            job["stato"] = "Nuovo"
            job["nuovo_ultimo_run"] = True  # Flag per evidenziare l'ultima esecuzione
            db.append(job)
            seen_keys.add(key)
            if job.get("url"):
                seen_urls.add(str(job["url"]).strip())
            new_count += 1
            print(f"  + [{job['match_score']}/10] {job['titolo']} @ {job['azienda']}")

    # Ordina per punteggio decrescente e poi data
    db.sort(key=lambda x: (x.get("match_score", 0), x.get("data_rilevazione", "")), reverse=True)
    save_db(db)
    print(f"\nCompletato. Nuovi annunci salvati: {new_count} (Totale DB: {len(db)})")


if __name__ == "__main__":
    main()
