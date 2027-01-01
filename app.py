import base64
import datetime
import hmac
import json
import os
import re
import pandas as pd
import requests
import streamlit as st
from src.llm_evaluator import evaluate_career_page, get_client

st.set_page_config(page_title="Job Hunter - Dashboard", layout="wide")


def check_password() -> bool:
    """Restituisce True se l'utente ha inserito la password corretta."""
    def password_entered():
        if hmac.compare_digest(st.session_state["password"], st.secrets["APP_PASSWORD"]):
            st.session_state["password_correct"] = True
            del st.session_state["password"]  # non conserva la password in memoria
        else:
            st.session_state["password_correct"] = False

    if st.session_state.get("password_correct", False):
        return True

    st.text_input(
        "Inserisci la password per accedere",
        type="password",
        on_change=password_entered,
        key="password",
    )
    if "password_correct" in st.session_state and not st.session_state["password_correct"]:
        st.error("Password errata")
    return False


def format_ral(value) -> str:
    if value is None or pd.isna(value):
        return "N/D"
    s = str(value).strip()
    if s.lower() in ("", "nan", "none", "non specificata"):
        return "N/D"
    return s


def extract_max_ral_k(ral_str: str) -> float | None:
    """Estrae un valore indicativo in k€ (es. '45K - 60K' -> 60.0) per filtrare."""
    if not ral_str or ral_str == "N/D":
        return None
    nums = re.findall(r"(\d{2,3})[.\s]?(\d{3})|(\d{2})\s*[kK]", ral_str)
    values = []
    for full_a, full_b, short_k in nums:
        if full_a and full_b:
            values.append(float(f"{full_a}{full_b}") / 1000.0)
        elif short_k:
            values.append(float(short_k))
    return max(values) if values else None


def save_db_to_github(jobs_list: list[dict], db_file: str, commit_msg: str) -> tuple[bool, str]:
    """Salva la lista aggiornata sul file locale e committa su GitHub tramite REST API."""
    # 1. Aggiorna sempre il file locale (utile se giri in locale)
    try:
        with open(db_file, "w", encoding="utf-8") as f:
            json.dump(jobs_list, f, ensure_ascii=False, indent=2)
    except Exception as e:
        return False, f"Errore scrittura locale: {e}"

    # 2. Se mancano i secrets GitHub, salva solo in locale
    if "GITHUB_TOKEN" not in st.secrets or "GITHUB_REPO" not in st.secrets:
        return True, "Salvato in locale (aggiungi GITHUB_TOKEN e GITHUB_REPO nei Secrets per il commit su GitHub)."

    token = st.secrets["GITHUB_TOKEN"]
    repo = st.secrets["GITHUB_REPO"]      # es. "tuousername/Job-hunter"
    branch = st.secrets.get("GITHUB_BRANCH", "main")
    file_path = st.secrets.get("DB_PATH", db_file)

    url = f"https://api.github.com/repos/{repo}/contents/{file_path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }

    get_resp = requests.get(url, headers=headers, params={"ref": branch}, timeout=15)
    if get_resp.status_code != 200:
        return False, f"Errore lettura SHA da GitHub: {get_resp.status_code} - {get_resp.text}"
    sha = get_resp.json()["sha"]

    content_str = json.dumps(jobs_list, ensure_ascii=False, indent=2)
    encoded = base64.b64encode(content_str.encode("utf-8")).decode("utf-8")

    payload = {
        "message": commit_msg,
        "content": encoded,
        "sha": sha,
        "branch": branch,
    }
    put_resp = requests.put(url, headers=headers, json=payload, timeout=15)
    if put_resp.status_code in (200, 201):
        return True, "Salvato e committato su GitHub!"
    return False, f"Errore commit su GitHub: {put_resp.status_code} - {put_resp.text}"


if not check_password():
    st.stop()

st.title("Job Hunter — Annunci Filtrati")

DB_FILE = "data/jobs_db.json"

if not os.path.exists(DB_FILE):
    st.info("Nessun dato ancora disponibile. Lancia la GitHub Action 'Daily Job Check' per popolare il database.")
    st.stop()

with open(DB_FILE, "r", encoding="utf-8") as f:
    jobs = json.load(f)

if not jobs:
    st.info("Database vuoto.")
    st.stop()

with st.expander("➕ Analizza e aggiungi annuncio manuale"):
    with st.form("manual_job_form", clear_on_submit=True):
        manual_url = st.text_input("URL annuncio (LinkedIn, Indeed, ecc.)")
        manual_desc = st.text_area("Incolla la descrizione completa dell'annuncio", height=200)
        submitted = st.form_submit_button("Valuta con LLM e salva nel DB")

        if submitted:
            if not manual_desc.strip():
                st.warning("Incolla almeno la descrizione dell'annuncio.")
            elif "GEMINI_API_KEY" not in st.secrets:
                st.error("Aggiungi GEMINI_API_KEY nei Secrets di Streamlit Cloud.")
            else:
                page_input = {
                    "azienda": "Da annuncio",
                    "comune": "Da annuncio",
                    "url": manual_url.strip(),
                    "testo": manual_desc.strip(),
                }
                with st.spinner("Valutazione in corso con llm_evaluator..."):
                    try:
                        client = get_client(api_key=st.secrets["GEMINI_API_KEY"])
                        evaluated_jobs = evaluate_career_page(
                            client,
                            page_input,
                            max_retries=3,
                            sleep_before=0,
                        )
                    except Exception as e:
                        evaluated_jobs = []
                        st.error(f"Errore chiamata LLM: {e}")

                if evaluated_jobs:
                    today_str = datetime.date.today().isoformat()
                    for new_job in evaluated_jobs:
                        new_job["data_rilevazione"] = today_str
                        new_job["stato"] = "Nuovo"
                        new_job["nuovo_ultimo_run"] = True
                        # Se l'URL è stato fornito a mano, garantiamo che resti quello esatto
                        if manual_url.strip():
                            new_job["url"] = manual_url.strip()
                        jobs.insert(0, new_job)

                    first = evaluated_jobs[0]
                    ok, msg = save_db_to_github(
                        jobs,
                        DB_FILE,
                        commit_msg=f"Add manual job: {first.get('azienda')} - {first.get('titolo')}",
                    )
                    if ok:
                        st.success(
                            f"Aggiunti {len(evaluated_jobs)} annunci "
                            f"(es. [{first.get('match_score')}/10] {first.get('titolo')} @ {first.get('azienda')}) — {msg}"
                        )
                        st.rerun()
                    else:
                        st.error(msg)
                else:
                    st.warning("Nessun annuncio estratto o errore LLM. Controlla i log di Streamlit o riprova tra qualche secondo.")

df = pd.DataFrame(jobs)
df["_orig_idx"] = df.index
df["ral_display"] = df["ral"].apply(format_ral) if "ral" in df.columns else "N/D"
df["ral_max_k"] = df["ral_display"].apply(extract_max_ral_k)

# Gestione sicura della novità (anche per vecchi record senza il flag)
if "nuovo_ultimo_run" not in df.columns:
    df["nuovo_ultimo_run"] = False
else:
    df["nuovo_ultimo_run"] = df["nuovo_ultimo_run"].fillna(False).astype(bool)

today_ts = pd.Timestamp(datetime.date.today())
df["data_dt"] = pd.to_datetime(df.get("data_rilevazione"), errors="coerce")
df["giorni_fa"] = (today_ts - df["data_dt"]).dt.days

# Metriche sintetiche in alto
m1, m2, m3 = st.columns(3)
m1.metric("Totale nel DB", len(df))
m2.metric("🆕 Ultimo run", int(df["nuovo_ultimo_run"].sum()))
m3.metric("⚡ Ultimi 3 giorni", int((df["giorni_fa"] <= 3).sum()))

st.divider()

col1, col2, col3, col4 = st.columns([2, 2, 2, 2])
with col1:
    min_score = st.slider("Punteggio minimo (match_score)", 0, 10, 6)
with col2:
    search = st.text_input("Filtra per azienda o titolo", "")
with col3:
    ral_filter = st.selectbox(
        "Filtro RAL",
        ["Tutte", "Solo con RAL indicata", "Solo N/D", "RAL max ≥ 45k", "RAL max ≥ 50k"],
    )
with col4:
    novelty_filter = st.selectbox(
        "Novità",
        ["Tutti", "Solo ultimo run", "Oggi", "Ultimi 3 giorni", "Ultimi 7 giorni"],
    )

filtered = df[df["match_score"] >= min_score]
if search:
    mask = (
        filtered["azienda"].str.contains(search, case=False, na=False)
        | filtered["titolo"].str.contains(search, case=False, na=False)
    )
    filtered = filtered[mask]

if ral_filter == "Solo con RAL indicata":
    filtered = filtered[filtered["ral_display"] != "N/D"]
elif ral_filter == "Solo N/D":
    filtered = filtered[filtered["ral_display"] == "N/D"]
elif ral_filter in ("RAL max ≥ 45k", "RAL max ≥ 50k"):
    target = 45.0 if "45k" in ral_filter else 50.0
    filtered = filtered[filtered["ral_max_k"].notna() & (filtered["ral_max_k"] >= target)]

if novelty_filter == "Solo ultimo run":
    filtered = filtered[filtered["nuovo_ultimo_run"]]
elif novelty_filter == "Oggi":
    filtered = filtered[filtered["giorni_fa"] == 0]
elif novelty_filter == "Ultimi 3 giorni":
    filtered = filtered[filtered["giorni_fa"] <= 3]
elif novelty_filter == "Ultimi 7 giorni":
    filtered = filtered[filtered["giorni_fa"] <= 7]

st.write(f"Annunci mostrati: **{len(filtered)}** su {len(df)}")

for _, row in filtered.iterrows():
    orig_idx = int(row["_orig_idx"])
    score = row.get("match_score", 0)
    ral_display = row.get("ral_display", "N/D")
    giorni_fa = row.get("giorni_fa")
    is_new_run = bool(row.get("nuovo_ultimo_run", False))

    badge = "🟢" if score >= 8 else ("🟡" if score >= 6 else "⚪")
    new_tag = ""
    if is_new_run:
        new_tag = "🆕 [NUOVO] "
    elif pd.notna(giorni_fa) and giorni_fa == 0:
        new_tag = "🆕 [OGGI] "
    elif pd.notna(giorni_fa) and giorni_fa == 1:
        new_tag = "⚡ [IERI] "

    header = (
        f"{new_tag}{badge} [{score}/10] {row.get('titolo')} — {row.get('azienda')} "
        f"({row.get('localita')}) | 💰 {ral_display}"
    )

    with st.expander(header):
        st.markdown(f"**Data rilevazione:** {row.get('data_rilevazione', 'N/A')} | **RAL:** {ral_display}")
        st.markdown(f"**Perché è in target:** {row.get('motivo_match', '')}")
        if row.get("red_flags"):
            st.markdown(f"**Attenzione / Red flags:** {row.get('red_flags')}")

        col_ral, col_btn = st.columns([3, 1])
        with col_ral:
            new_ral = st.text_input(
                "Modifica RAL",
                value="" if ral_display == "N/D" else ral_display,
                placeholder="es. 45.000€ - 55.000€",
                key=f"ral_input_{orig_idx}",
            )
        with col_btn:
            st.write("")
            if st.button("Salva RAL", key=f"save_ral_{orig_idx}"):
                jobs[orig_idx]["ral"] = new_ral.strip() if new_ral.strip() else "Non specificata"
                ok, msg = save_db_to_github(
                    jobs,
                    DB_FILE,
                    commit_msg=f"Update RAL: {row.get('azienda')} - {row.get('titolo')}",
                )
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

        if row.get("url"):
            st.link_button("Apri annuncio", row["url"])
