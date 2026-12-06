"""
Generador de Informe PDF Ejecutivo (SOLGER Post-Venta & Auditoría CREG 174).
Usa `fpdf2` en memoria para adjuntar directo en correos de post-venta sin depender de Chrome/OS.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fpdf import FPDF


def _fmt_cop(v: float | int | None) -> str:
    try:
        return "$" + f"{round(float(v or 0)):,.0f}".replace(",", ".")
    except Exception:
        return "$0"


def _fmt_kwh(v: float | int | None) -> str:
    try:
        return f"{float(v or 0):,.1f} kWh".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return "0,0 kWh"


def _safe_txt(text: Any) -> str:
    """Normaliza caracteres fuera de Latin-1 para fuentes estándar de FPDF."""
    s = str(text or "—")
    return s.encode("latin-1", errors="replace").decode("latin-1")


class _SolgerPDF(FPDF):
    def header(self) -> None:
        self.set_fill_color(23, 32, 51)
        self.rect(0, 0, 210, 24, "F")
        self.set_fill_color(88, 174, 50)
        self.rect(0, 24, 210, 1.5, "F")
        self.set_xy(14, 6)
        self.set_font("Helvetica", "B", 14)
        self.set_text_color(255, 255, 255)
        self.cell(0, 7, "SOLGER - Informe Post-Venta y Auditoria CREG 174", ln=True)
        self.set_x(14)
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(203, 213, 225)
        self.cell(
            0,
            5,
            _safe_txt(f"Gestion de Activos Solares | Generado {datetime.now().strftime('%d/%m/%Y %H:%M')}"),
            ln=True,
        )
        self.ln(8)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 8, _safe_txt(f"SOLGER Gestion Solar | Pagina {self.page_no()}"), align="C")


def generate_invoice_audit_pdf_bytes(
    inv: dict[str, Any],
    audit: dict[str, Any] | None,
    plant_info: dict[str, Any] | None = None,
) -> bytes:
    """
    Genera el PDF exacto del informe de auditoría CREG 174 renderizando el HTML oficial
    de `invoice_report.generate_invoice_audit_html` vía Chromium (Playwright),
    con respaldo automático en `fpdf2` si no hay navegador disponible.
    """
    try:
        from playwright.sync_api import sync_playwright
        import invoice_report

        html = invoice_report.generate_invoice_audit_html(inv, audit or {}, plant_info or {})
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(html, wait_until="load")
                page.emulate_media(media="print")
                return page.pdf(
                    format="A4",
                    print_background=True,
                    margin={"top": "10mm", "bottom": "10mm", "left": "10mm", "right": "10mm"},
                )
            finally:
                browser.close()
    except Exception:
        return _generate_fpdf_fallback(inv, audit, plant_info)


def _generate_fpdf_fallback(
    inv: dict[str, Any],
    audit: dict[str, Any] | None,
    plant_info: dict[str, Any] | None = None,
) -> bytes:
    """Respaldo liviano en `fpdf2` si Chromium/Playwright no está instalado."""
    pdf = _SolgerPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    plant_name = (plant_info or {}).get("plantName") or inv.get("plant_name") or "Planta Solar"
    client_name = inv.get("client_name") or plant_name
    period = inv.get("period") or "—"
    company = inv.get("company") or "Celsia"
    account_code = inv.get("account_code") or "—"
    inv_no = inv.get("invoice_number") or "—"

    # ── Bloque resumen de planta y factura ────────────────────────────────────
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(23, 32, 51)
    pdf.cell(0, 7, _safe_txt(plant_name), ln=True)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(71, 85, 105)
    pdf.cell(
        0,
        5.5,
        _safe_txt(
            f"Cliente: {client_name}  |  Operador: {company}  |  Cuenta: {account_code}  |  Periodo: {period}  |  Factura: {inv_no}"
        ),
        ln=True,
    )
    pdf.ln(4)

    audit = audit or {}
    sobrecosto = float(audit.get("sobrecosto_cop") or inv.get("difference_cop") or 0.0)
    gen_kwh = float(audit.get("gen_fusion") or 0.0)
    self_kwh = float(audit.get("self_fusion") or 0.0)
    imp_celsia = float(audit.get("imp_celsia") or inv.get("kwh_billed") or 0.0)
    exc_celsia = float(audit.get("exc_celsia") or inv.get("exc_celsia") or 0.0)
    exc_fusion = float(audit.get("exc_fusion") or 0.0)
    cu_rate = float(audit.get("cu_rate") or inv.get("cu_rate") or inv.get("price_cop_kwh") or 0.0)
    ahorro_est = self_kwh * cu_rate + exc_celsia * max(0.0, cu_rate - float(audit.get("c_rate") or inv.get("c_rate") or 0.0))

    # ── Dictamen CREG 174 ─────────────────────────────────────────────────────
    is_alert = sobrecosto > 50000
    if is_alert:
        pdf.set_fill_color(254, 242, 242)
        pdf.set_draw_color(220, 38, 38)
        verdict_title = f"ALERTA DE REVISION CREG 174: Posible diferencia de +{_fmt_cop(sobrecosto)}"
        verdict_desc = (
            "Se detecto una desviacion significativa entre la telemetria del inversor y la energia liquidada en el recibo. "
            "El equipo de ingenieria de SOLGER revisara el caso para gestionar la reclamacion si aplica."
        )
    else:
        pdf.set_fill_color(240, 253, 244)
        pdf.set_draw_color(22, 163, 74)
        verdict_title = "VALIDACION CREG 174 CONFORME: Liquidacion dentro del rango esperado"
        verdict_desc = (
            "Los consumos importados y excedentes registrados en la factura son consistentes con la medicion de la planta solar."
        )

    pdf.set_line_width(0.4)
    pdf.rect(14, pdf.get_y(), 182, 20, "DF")
    y0 = pdf.get_y() + 3
    pdf.set_xy(18, y0)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(185, 28, 28) if is_alert else pdf.set_text_color(22, 101, 52)
    pdf.cell(0, 5.5, _safe_txt(verdict_title), ln=True)
    pdf.set_x(18)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(51, 65, 85)
    pdf.multi_cell(174, 4.2, _safe_txt(verdict_desc))
    pdf.set_y(y0 + 21)

    # ── Tabla comparativa de energía y valores ────────────────────────────────
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(23, 32, 51)
    pdf.cell(0, 7, "Resumen Energetico y Economico del Periodo", ln=True)

    rows = [
        ("Generacion solar total (Inversor)", _fmt_kwh(gen_kwh)),
        ("Autoconsumo directo solar", _fmt_kwh(self_kwh)),
        ("Energia importada facturada (Red)", _fmt_kwh(imp_celsia)),
        ("Excedentes liquidados en factura", _fmt_kwh(exc_celsia)),
        ("Excedentes medidos por telemetria", _fmt_kwh(exc_fusion)),
        ("Tarifa unitaria CU aplicada", f"{_fmt_cop(cu_rate)} / kWh"),
        ("Total factura energia / pagar", _fmt_cop(inv.get("total_pagar_cop") or inv.get("subtotal_energia_cop") or inv.get("total_cop"))),
        ("Ahorro solar estimado del periodo", _fmt_cop(ahorro_est)),
    ]

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(122, 7, "Concepto", border=1, fill=True)
    pdf.cell(60, 7, "Valor", border=1, fill=True, align="R", ln=True)

    pdf.set_font("Helvetica", "", 9)
    for lbl, val in rows:
        pdf.cell(122, 6.8, _safe_txt(lbl), border=1)
        pdf.cell(60, 6.8, _safe_txt(val), border=1, align="R", ln=True)

    pdf.ln(6)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(
        0,
        4.5,
        _safe_txt(
            "Nota: Este informe es generado por el modulo de Post-Venta y O&M de SOLGER. "
            "Para cualquier inquietud sobre su sistema fotovoltaico o su liquidacion tarifaria, responda a este correo."
        ),
    )
    return bytes(pdf.output())
