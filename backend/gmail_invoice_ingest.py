"""
SOLGER — Ingesta Automática de Facturas desde Gmail (IMAP) + Auditoría CREG 174.

Flujo:
  1. Conecta vía IMAP SSL a Gmail (`GMAIL_USER` / `GMAIL_APP_PASSWORD`).
  2. Lee correos no leídos (`UNSEEN`) con adjuntos `.pdf` o `.zip` (extrae PDFs en memoria).
  3. Parsea cada factura con `celsia_parser.parse_celsia_pdf`.
  4. Resuelve la planta por código de cuenta/NIC o nombre de cliente.
  5. Evita duplicados (`plant_code` + `period` o `invoice_number`).
  6. Registra la factura en Supabase y ejecuta auditoría CREG 174 automática.
  7. Marca el correo como leído (`\\Seen`) y notifica por Telegram si hay nuevas facturas o sobrecostos.
"""
from __future__ import annotations

import email
import imaplib
import io
import os
import sys
import zipfile
from email.header import decode_header
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(override=True)

import celsia_parser  # noqa: E402
import invoice_store  # noqa: E402
import main as backend_main  # noqa: E402
import supabase_store  # noqa: E402


def _decode_mime_name(raw_name: str | None) -> str:
    if not raw_name:
        return ""
    parts = decode_header(raw_name)
    out = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return "".join(out).strip()


def extract_pdfs_from_attachment(filename: str, payload: bytes) -> list[tuple[str, bytes]]:
    """Extrae uno o más PDFs desde un adjunto `.pdf` directo o un `.zip` en memoria."""
    low = (filename or "").lower()
    if low.endswith(".pdf"):
        return [(filename, payload)]
    if low.endswith(".zip"):
        pdfs: list[tuple[str, bytes]] = []
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                for name in zf.namelist():
                    if name.lower().endswith(".pdf") and not name.startswith("__MACOSX"):
                        pdfs.append((Path(name).name, zf.read(name)))
        except zipfile.BadZipFile:
            return []
        return pdfs
    return []


def resolve_plant_for_invoice(
    parsed: dict[str, Any],
    plants: list[dict[str, Any]],
    account_map: dict[str, str],
) -> tuple[str, str] | None:
    """Asocia la factura parseada a `(plantCode, plantName)` usando cuenta/NIC o nombre."""
    acc = str(parsed.get("account_code") or parsed.get("account_number") or "").strip()
    niu = str(parsed.get("niu") or "").strip()

    for candidate in (acc, niu):
        if candidate and candidate in account_map:
            pcode = account_map[candidate]
            p = next((x for x in plants if x.get("plantCode") == pcode), None)
            return pcode, (p.get("plantName", pcode) if p else pcode)

    for p in plants:
        p_acc = str(p.get("account_code") or p.get("accountCode") or "").strip()
        if acc and p_acc and p_acc == acc:
            return p["plantCode"], p.get("plantName", p["plantCode"])

    client_name = str(parsed.get("client_name") or "").upper()
    if client_name:
        for p in plants:
            pname = str(p.get("plantName") or "").upper()
            if pname and (pname in client_name or client_name in pname):
                return p["plantCode"], p.get("plantName", p["plantCode"])
    return None


def process_pdf_bytes(
    filename: str,
    pdf_bytes: bytes,
    existing_invoices: list[dict[str, Any]],
    plants: list[dict[str, Any]],
    account_map: dict[str, str],
) -> dict[str, Any]:
    """Parsea, valida duplicados, guarda y audita (CREG 174) un PDF de factura."""
    parsed = celsia_parser.parse_celsia_pdf(pdf_bytes)
    matched = resolve_plant_for_invoice(parsed, plants, account_map)
    if not matched:
        return {
            "status": "unmatched",
            "filename": filename,
            "account_code": parsed.get("account_code"),
            "client_name": parsed.get("client_name"),
            "period": parsed.get("period"),
        }

    pcode, pname = matched
    period = str(parsed.get("period") or "")
    inv_no = str(parsed.get("invoice_number") or "").strip()

    for ex in existing_invoices:
        if ex.get("plant_code") == pcode and period and ex.get("period") == period:
            return {"status": "duplicate", "filename": filename, "plant_name": pname, "period": period}
        if inv_no and str(ex.get("invoice_number") or "").strip() == inv_no:
            return {"status": "duplicate", "filename": filename, "plant_name": pname, "period": period}

    payload = backend_main.InvoiceCreate(
        company=parsed.get("company") or "Celsia",
        plant_code=pcode,
        plant_name=pname,
        period=period or "2026-12",
        period_start=parsed.get("period_start"),
        period_end=parsed.get("period_end"),
        days_billed=parsed.get("days_billed"),
        client_name=parsed.get("client_name"),
        account_code=parsed.get("account_code"),
        invoice_number=inv_no or None,
        meter_number=parsed.get("meter_number"),
        kwh_billed=float(parsed.get("kwh_billed") or 0.0),
        exc_celsia=float(parsed.get("exc_celsia") or 0.0),
        price_cop_kwh=float(parsed.get("price_cop_kwh") or 0.0),
        cu_rate=parsed.get("cu_rate"),
        c_rate=parsed.get("c_rate"),
        subtotal_energia_cop=parsed.get("subtotal_energia_cop"),
        total_pagar_cop=parsed.get("total_pagar_cop"),
        total_cop=float(parsed.get("subtotal_energia_cop") or parsed.get("total_pagar_cop") or 0.0),
        componentes_cu=parsed.get("componentes_cu"),
        notes=f"Ingesta automática vía Gmail ({filename})",
    )
    res = backend_main.create_and_audit_invoice(payload)
    inv = res.get("invoice") or {}
    existing_invoices.append(inv)
    audit = inv.get("audit") or {}
    return {
        "status": "audited",
        "filename": filename,
        "plant_name": pname,
        "period": period,
        "sobrecosto_cop": float(audit.get("sobrecosto_cop") or inv.get("difference_cop") or 0.0),
        "total_pagar_cop": float(inv.get("total_pagar_cop") or inv.get("total_cop") or 0.0),
    }


def _send_telegram(text: str) -> None:
    bot = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat = os.getenv("TELEGRAM_CHAT_ID", "")
    if not bot or not chat:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{bot}/sendMessage",
            json={"chat_id": chat, "text": text, "parse_mode": "HTML"},
            timeout=12,
        )
    except Exception:
        pass


def ingest_gmail_invoices() -> dict[str, Any]:
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not gmail_user or not gmail_pass:
        raise RuntimeError("Faltan GMAIL_USER o GMAIL_APP_PASSWORD.")

    plants = backend_main.get_portfolio_summary().get("plants", [])
    existing_invoices = invoice_store.list_invoices()
    account_map: dict[str, str] = {}

    map_file = BACKEND_DIR.parent / "data" / "processed" / "account_plant_map.json"
    if map_file.exists():
        try:
            import json
            raw_map = json.loads(map_file.read_text(encoding="utf-8")) or {}
            for k, v in raw_map.items():
                if k and v:
                    account_map[str(k).strip()] = str(v).strip()
        except Exception:
            pass

    for ex in existing_invoices:
        ac = str(ex.get("account_code") or "").strip()
        pc = str(ex.get("plant_code") or "").strip()
        if ac and pc:
            account_map[ac] = pc

    for p in plants:
        ac = str(p.get("account_code") or p.get("accountCode") or "").strip()
        if ac:
            account_map[ac] = p["plantCode"]

    results: list[dict[str, Any]] = []
    mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        mail.login(gmail_user, gmail_pass)
        mail.select("INBOX")
        typ, data = mail.search(None, "UNSEEN")
        msg_ids = (data[0] or b"").split() if typ == "OK" and data else []
        print(f"[GMAIL SOLGER] Correos no leídos encontrados: {len(msg_ids)}")

        for mid in msg_ids:
            typ_f, msg_data = mail.fetch(mid, "(BODY.PEEK[])")
            if typ_f != "OK" or not msg_data:
                continue
            raw_email = msg_data[0][1]
            if not isinstance(raw_email, (bytes, bytearray)):
                continue
            msg = email.message_from_bytes(raw_email)

            pdfs_found: list[tuple[str, bytes]] = []
            for part in msg.walk():
                if part.get_content_maintype() == "multipart":
                    continue
                fname = _decode_mime_name(part.get_filename())
                if not fname:
                    continue
                payload = part.get_payload(decode=True)
                if payload:
                    pdfs_found.extend(extract_pdfs_from_attachment(fname, payload))

            if not pdfs_found:
                continue

            all_handled = True
            for pdf_name, pdf_bytes in pdfs_found:
                try:
                    out = process_pdf_bytes(pdf_name, pdf_bytes, existing_invoices, plants, account_map)
                    results.append(out)
                    if out["status"] == "unmatched":
                        all_handled = False
                except Exception as exc:
                    all_handled = False
                    results.append({"status": "error", "filename": pdf_name, "error": str(exc)})

            if all_handled:
                mail.store(mid, "+FLAGS", "\\Seen")
    finally:
        try:
            mail.logout()
        except Exception:
            pass

    audited = [r for r in results if r["status"] == "audited"]
    unmatched = [r for r in results if r["status"] == "unmatched"]
    if audited or unmatched:
        lines = ["🧾 <b>INGESTA AUTOMÁTICA DE FACTURAS (GMAIL)</b>"]
        for a in audited:
            sc = a["sobrecosto_cop"]
            tag = f"⚠️ Sobrecosto +${sc:,.0f} COP" if sc > 50000 else "✅ CREG 174 OK"
            lines.append(f"• <b>{a['plant_name']}</b> ({a['period']}): {tag}")
        for u in unmatched:
            lines.append(f"• ❓ Sin planta asociada: <code>{u['filename']}</code> (Cuenta: {u.get('account_code') or 'N/D'})")
        _send_telegram("\n".join(lines))

    summary = {
        "audited": len(audited),
        "duplicates": sum(1 for r in results if r["status"] == "duplicate"),
        "unmatched": len(unmatched),
        "errors": sum(1 for r in results if r["status"] == "error"),
    }
    print(f"[GMAIL SOLGER] Resultado: {summary}")
    return summary


if __name__ == "__main__":
    ingest_gmail_invoices()
