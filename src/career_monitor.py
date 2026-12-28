import hashlib
import json
import os
import re
import pandas as pd
import requests
from bs4 import BeautifulSoup

HASH_FILE = "data/page_hashes.json"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    )
}


def load_hashes() -> dict:
    if os.path.exists(HASH_FILE):
        with open(HASH_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_hashes(hashes: dict) -> None:
    os.makedirs(os.path.dirname(HASH_FILE), exist_ok=True)
    with open(HASH_FILE, "w", encoding="utf-8") as f:
        json.dump(hashes, f, indent=2, ensure_ascii=False)


def fetch_clean_text(url: str) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "footer", "nav"]):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    return text[:15000]  # limita la lunghezza per restare leggeri nei token


def check_career_pages(csv_path: str = "data/companies.csv") -> list[dict]:
    df = pd.read_csv(csv_path)
    hashes = load_hashes()
    changed_pages = []

    for _, row in df.iterrows():
        url = str(row.get("url_carriere", "")).strip()
        if not url or url.lower() == "nan":
            continue

        company = row["azienda"]
        try:
            text = fetch_clean_text(url)
            new_hash = hashlib.md5(text.encode("utf-8")).hexdigest()

            if hashes.get(url) != new_hash:
                changed_pages.append({
                    "azienda": company,
                    "comune": row["comune"],
                    "url": url,
                    "testo": text,
                })
                hashes[url] = new_hash
                print(f"[CAMBIATA] {company} ({url})")
            else:
                print(f"[INVARIATA] {company}")
        except Exception as e:
            print(f"[ERRORE] {company} ({url}): {e}")

    save_hashes(hashes)
    return changed_pages