import json
import os
import time
from typing import List
from google import genai
from google.genai import types
from pydantic import BaseModel

MODEL_NAME = "gemini-3.5-flash-lite"


SYSTEM_PROMPT = """
Sei un recruiter tecnico specializzato in ingegneria industriale ed energetica.
Valuta le offerte di lavoro per questo profilo:
- Formazione: Ingegnere Energetico (produzione di potenza), oltre 7 anni di esperienza.
- Punti di forza: analisi di causa radice (RCA), validazione sperimentale, sale prova/prototipi, problem solving funzionale, sistemi elettromeccanici/controllo macchina, analisi dati (MATLAB, C++, script AI-assisted).
- Cosa CERCA: ruoli pratici e sperimentali in ambito R&D, test & validation, systems engineering, project engineering su macchinari industriali o impianti energetici (ORC, compressori, pompe, turbine, biogas, power gen).
- Cosa ESCLUDE: ruoli puramente commerciali, pura progettazione meccanica CAD tradizionale, ruoli da ingegnere di processo standard o pure ispezioni normative/burocratiche senza risoluzione di problemi funzionali.
- Area geografica: massimo ~45 min da Ossona (Ovest Milano, Alto Milanese, Abbiatense, Novara/Trecate, asse S6 fino a Porta Venezia).

Assegna un `match_score` da 0 a 10 (dove >= 7 indica un ottimo match da approfondire).
Se nella pagina aziendale NON ci sono posizioni aperte pertinenti o ci sono solo form generici, restituisci una lista vuota `jobs: []`.
"""
PROFILE_PATH = "data/my_profile.md"


def load_system_prompt() -> str:
    base_rules = (
        "Sei un recruiter tecnico rigoroso specializzato in ingegneria industriale ed energetica.\n"
        "Valuta ogni annuncio rispetto al profilo qui sotto e assegna un `match_score` da 0 a 10.\n"
        "Nel campo `motivo_match` scrivi in 1-2 righe concrete il collegamento con le competenze del profilo.\n"
        "Nel campo `red_flags` segnala eventuali criticità (distanza, body rental, ruolo troppo CAD/normativo/commerciale, lingua, ecc.).\n"
        "Se nella pagina aziendale NON ci sono posizioni aperte pertinenti o ci sono solo form generici, restituisci `jobs: []`.\n\n"
        "Nel campo `ral` riporta la retribuzione o l'intervallo di RAL se indicato nell'annuncio (altrimenti scrivi 'Non specificata').\n"
    )
    if os.path.exists(PROFILE_PATH):
        with open(PROFILE_PATH, "r", encoding="utf-8") as f:
            return base_rules + f.read()
    return base_rules + SYSTEM_PROMPT  # fallback se il file manca

class EvaluatedJob(BaseModel):
    titolo: str
    azienda: str
    localita: str
    ral: str  # es. "40.000 - 45.000 €" oppure "Non specificata"
    match_score: int
    motivo_match: str
    red_flags: str
    url: str


class EvaluationBatch(BaseModel):
    jobs: List[EvaluatedJob]


def get_client(api_key: str | None = None) -> genai.Client:
    key = api_key or os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ValueError("Variabile d'ambiente GEMINI_API_KEY mancante.")
    return genai.Client(api_key=key)


def evaluate_career_page(
    client: genai.Client,
    page: dict,
    max_retries: int = 4,
    sleep_before: int = 10,
) -> list[dict]:
    prompt = (
        f"Azienda: {page['azienda']}\n"
        f"Comune sede: {page['comune']}\n"
        f"URL pagina: {page['url']}\n\n"
        f"Testo estratto dalla pagina carriere:\n{page['testo']}\n\n"
        "Estrai le eventuali posizioni ingegneristiche/tecniche aperte e valutale."
    )

    if sleep_before > 0:
        time.sleep(sleep_before)  # rispetto rate limit base Free Tier

    for attempt in range(1, max_retries + 1):
        try:
            resp = client.models.generate_content(
                model=MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=load_system_prompt(),
                    response_mime_type="application/json",
                    response_schema=EvaluationBatch,
                    temperature=0.1,
                ),
            )
            data = json.loads(resp.text)
            return data.get("jobs", [])
        except Exception as e:
            err_str = str(e)
            is_transient = "503" in err_str or "429" in err_str or "UNAVAILABLE" in err_str
            if is_transient and attempt < max_retries:
                wait_seconds = 15 * (2 ** (attempt - 1))  # 15s, 30s, 60s
                print(
                    f"[RETRY {attempt}/{max_retries}] Picco di carico LLM su {page['azienda']}. "
                    f"Attendo {wait_seconds}s..."
                )
                time.sleep(wait_seconds)
            else:
                print(f"[ERRORE LLM] {page['azienda']}: {e}")
                return []
    return []
