import json
import os
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Job Hunter - Dashboard", layout="wide")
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

df = pd.DataFrame(jobs)

col1, col2 = st.columns(2)
with col1:
    min_score = st.slider("Punteggio minimo (match_score)", 0, 10, 6)
with col2:
    search = st.text_input("Filtra per azienda o titolo", "")

filtered = df[df["match_score"] >= min_score]
if search:
    mask = (
        filtered["azienda"].str.contains(search, case=False, na=False)
        | filtered["titolo"].str.contains(search, case=False, na=False)
    )
    filtered = filtered[mask]

st.write(f"Annunci mostrati: **{len(filtered)}** su {len(df)}")

for _, row in filtered.iterrows():
    score = row.get("match_score", 0)
    badge = "🟢" if score >= 8 else ("🟡" if score >= 6 else "⚪")
    with st.expander(f"{badge} [{score}/10] {row.get('titolo')} — {row.get('azienda')} ({row.get('localita')})"):
        st.markdown(f"**Data rilevazione:** {row.get('data_rilevazione', 'N/A')}")
        st.markdown(f"**Perché è in target:** {row.get('motivo_match', '')}")
        if row.get("red_flags"):
            st.markdown(f"**Attenzione / Red flags:** {row.get('red_flags')}")
        if row.get("url"):
            st.link_button("Apri annuncio", row["url"])
