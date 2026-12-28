import datetime
import email
import imaplib
import os
import re
from email.header import decode_header
from bs4 import BeautifulSoup

IMAP_SERVER = "imap.gmail.com"


def _decode_str(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for text, charset in parts:
        if isinstance(text, bytes):
            decoded.append(text.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(text)
    return "".join(decoded)


def _extract_html_and_text(msg: email.message.Message) -> tuple[str, str]:
    html_body, plain_body = "", ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition"))
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/html":
                html_body += text
            elif ctype == "text/plain":
                plain_body += text
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                html_body = text
            else:
                plain_body = text
    return html_body, plain_body


def _clean_linkedin_url(url: str) -> str:
    # Rimuove i parametri di tracciamento lunghi di LinkedIn
    return url.split("?")[0]


def fetch_linkedin_alerts(days_back: int = 3) -> list[dict]:
    user = os.environ.get("GMAIL_USER")
    password = os.environ.get("GMAIL_APP_PASSWORD")
    if not user or not password:
        print("[WARN] GMAIL_USER o GMAIL_APP_PASSWORD mancanti, salto lettura email.")
        return []

    results = []
    since_date = (datetime.date.today() - datetime.timedelta(days=days_back)).strftime("%d-%b-%Y")

    try:
        mail = imaplib.IMAP4_SSL(IMAP_SERVER)
        mail.login(user, password)
        mail.select("INBOX")

        # Cerca email recenti che arrivano da o menzionano LinkedIn Job Alerts (gestisce anche l'inoltro da Outlook)
        status, messages = mail.search(None, f'(SINCE "{since_date}" TEXT "jobalerts-noreply@linkedin.com")')
        if status != "OK" or not messages[0]:
            print("[EMAIL] Nessun avviso LinkedIn trovato negli ultimi giorni.")
            mail.logout()
            return []

        msg_ids = messages[0].split()
        print(f"[EMAIL] Trovate {len(msg_ids)} email di avvisi LinkedIn.")

        for msg_id in msg_ids:
            _, data = mail.fetch(msg_id, "(RFC822)")
            raw_email = data[0][1]
            msg = email.message_from_bytes(raw_email)
            subject = _decode_str(msg.get("Subject", "Avviso LinkedIn"))

            html_body, plain_body = _extract_html_and_text(msg)
            raw_content = html_body if html_body else plain_body
            if not raw_content:
                continue

            soup = BeautifulSoup(raw_content, "html.parser")
            for tag in soup(["script", "style"]):
                tag.decompose()

            # 1. Rimuove eventuali link duplicati di tracking/header,
            # ma SOSTITUISCE ogni link di un annuncio con "testo [URL: https://...]"
            seen_links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "linkedin.com/jobs/view" in href or "linkedin.com/comm/jobs/view" in href:
                    clean = _clean_linkedin_url(href)
                    if clean not in seen_links:
                        seen_links.append(clean)
                    anchor_text = re.sub(r"\s+", " ", a.get_text(separator=" ", strip=True))
                    if anchor_text:
                        a.replace_with(f" {anchor_text} [URL: {clean}] ")
                    else:
                        a.replace_with(f" [URL: {clean}] ")

            clean_text = re.sub(r"\s+", " ", soup.get_text(separator=" ", strip=True))

            results.append({
                "azienda": "LinkedIn Job Alert (Email)",
                "comune": "Da annuncio",
                "url": "",  # meglio vuoto che un job_links[0] sbagliato come fallback!
                "testo": (
                    f"Oggetto email: {subject}\n\n"
                    f"Contenuto email (ogni annuncio ha il proprio link esplicito nel formato [URL: ...]):\n"
                    f"{clean_text[:15000]}"
                ),
            })

        mail.logout()
    except Exception as e:
        print(f"[ERRORE EMAIL] {e}")

    return results
