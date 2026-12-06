"""
SOLGER Gestión Solar — Generador de Reporte Ejecutivo de Cierre.
Genera y envía por correo un reporte profesional de nivel gerencial con:
  · KPIs del portafolio
  · Diagnóstico de rendimiento por planta (PR + HSP real)
  · Gráficos matplotlib: portafolio, HSP y perfiles de potencia
  · Clasificación de alarmas: Operativas vs. Pérdida de Comunicación
  · Calendario de mantenimiento preventivo estimado

Uso:
    python report_generator.py
"""

import os
import io
import sys
import base64
import smtplib
import requests
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from datetime import datetime
from dotenv import load_dotenv

# Caché en memoria para imágenes/HTML (evita errores de bloqueo OneDrive Errno 22 y soporta entornos serverless /tmp)
_MEM_BINARY_CACHE: dict[str, bytes] = {}


def _safe_savefig(filename: str, facecolor: str) -> None:
    """Guarda la figura matplotlib en memoria y en disco evitando bloqueos de OneDrive (Errno 22)."""
    buf = io.BytesIO()
    plt.savefig(buf, format="png", facecolor=facecolor, bbox_inches="tight")
    data_bytes = buf.getvalue()
    _MEM_BINARY_CACHE[os.path.abspath(filename)] = data_bytes
    try:
        if os.path.exists(filename):
            try:
                os.remove(filename)
            except Exception:
                pass
        with open(filename, "wb") as f:
            f.write(data_bytes)
    except Exception:
        pass


def _safe_write_text(filename: str, content: str) -> None:
    """Escribe un archivo de texto/HTML evitando bloqueos de placeholders de OneDrive."""
    data_bytes = content.encode("utf-8")
    _MEM_BINARY_CACHE[os.path.abspath(filename)] = data_bytes
    try:
        if os.path.exists(filename):
            try:
                os.remove(filename)
            except Exception:
                pass
        with open(filename, "wb") as f:
            f.write(data_bytes)
    except Exception:
        pass


def _safe_read_bytes(path: str) -> bytes | None:
    if not path:
        return None
    abs_p = os.path.abspath(path)
    if abs_p in _MEM_BINARY_CACHE:
        return _MEM_BINARY_CACHE[abs_p]
    if os.path.exists(path):
        try:
            with open(path, "rb") as f:
                return f.read()
        except Exception:
            return None
    return None


def get_base64_image(path: str) -> str:
    """Convierte una imagen local o en memoria a formato data URI base64."""
    raw = _safe_read_bytes(path)
    if raw:
        b64 = base64.b64encode(raw).decode("utf-8")
        if raw.lstrip().startswith(b"<svg"):
            return f"data:image/svg+xml;base64,{b64}"
        ext = os.path.splitext(path)[1].lower().replace(".", "")
        mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/svg+xml" if ext == "svg" else "image/png"
        return f"data:{mime};base64,{b64}"
    return ""

def get_logo_path() -> str:
    """Busca la ruta del logo de SOLGER."""
    candidates = [
        os.path.abspath(os.path.join(os.path.dirname(__file__), "logo.png")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "../webapp/public/logo.png")),
        os.path.abspath(os.path.join(os.getcwd(), "analytics/logo.png")),
        os.path.abspath(os.path.join(os.getcwd(), "../webapp/public/logo.png")),
        os.path.abspath(os.path.join(os.getcwd(), "webapp/public/logo.png")),
        "../webapp/public/logo.png",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "logo.png"))

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches
    import numpy as np
    HAS_MPL = True
except ImportError:
    HAS_MPL = False
    plt = None
    mpatches = None
    np = None

load_dotenv(override=True)

# ─── Variables de entorno ────────────────────────────────────────────────────
FUSIONSOLAR_BASE_URL = os.getenv("FUSIONSOLAR_BASE_URL", "https://la5.fusionsolar.huawei.com")
FUSIONSOLAR_USERNAME = os.getenv("FUSIONSOLAR_USERNAME", "")
FUSIONSOLAR_PASSWORD = os.getenv("FUSIONSOLAR_PASSWORD", "")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
EMAIL_TO  = os.getenv("EMAIL_TO", "")

# ─── Constantes de dominio solar ─────────────────────────────────────────────
HSP_REF  = 4.5   # Horas sol pico referencia — Valle del Cauca
EFF      = 0.80  # Factor de pérdidas típico (inversor + cableado + suciedad base)
PR_WARN  = 70    # PR% umbral de alerta
PR_CRIT  = 50    # PR% umbral crítico

# ─── Paleta de colores SOLGER ─────────────────────────────────────────────────
C_GOLD   = '#F5B914'
C_GREEN  = '#58AE32'
C_TEAL   = '#24A5AE'
C_RED    = '#EF4444'
C_DARK   = '#172033'
C_BG     = '#FAF8F2'
C_MUTED  = '#64748B'
C_DIM    = '#94A3B8'
C_BORDER = '#E2E8F0'

# ─── Clasificación de alarmas ─────────────────────────────────────────────────
# Pérdida de comunicación: problema de conectividad del logger, NO del inversor
_COMM_KW = [
    'comunicaci', 'communication', 'pérdida de comuni', 'perdida de comuni',
    'connection lost', 'link down', 'desconect', 'offline',
]
# Alarmas operativas: requieren revisión técnica presencial o remota
_CRITICAL_KW = [
    'operativa', 'inversor', 'inverter', 'string', 'aislamiento', 'insulation',
    'fallo', 'fault', 'sobretensión', 'overcurrent', 'cortocircuito', 'short',
    'arco', 'arc', 'overtemp', 'sobretemperatura', 'protección', 'alarma act',
]
_GENERIC_KW = [
    'radiaci', 'sombreado', 'irradiancia', 'irradiance', 'noche', 'night',
    'baja generaci',
]

def classify_alarm(name: str, cause: str = '') -> str:
    """
    Clasifica una alarma en:
      REVISAR   → Alarma operativa que requiere atención técnica.
      MONITOREO → Pérdida de comunicación del logger (no es falla de equipo).
      GENERICA  → Evento ambiental/informativo.
    """
    text = f"{name or ''} {cause or ''}".lower()
    if any(k in text for k in _COMM_KW):
        return 'MONITOREO'
    if any(k in text for k in _GENERIC_KW):
        return 'GENERICA'
    if any(k in text for k in _CRITICAL_KW):
        return 'REVISAR'
    return 'REVISAR'  # Por precaución: desconocida → revisar


# ─── Mantenimiento preventivo ─────────────────────────────────────────────────
_MAINT_SCHEDULE = [
    {'type': 'limpieza',    'label': 'Limpieza de Módulos',    'icon': '🧹', 'interval': 6 },
    {'type': 'electrica',   'label': 'Inspección Eléctrica',   'icon': '⚡', 'interval': 12},
    {'type': 'termografia', 'label': 'Termografía Infrarroja', 'icon': '🌡️', 'interval': 24},
]

def _add_months(dt: datetime, months: int) -> datetime:
    m = dt.month - 1 + months
    y = dt.year + m // 12
    m = m % 12 + 1
    days_in_month = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28,
                     31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return datetime(y, m, min(dt.day, days_in_month))

def calc_maintenance_due(grid_date_str) -> list:
    """Calcula tareas de mantenimiento preventivo pendientes desde la fecha de conexión."""
    if not grid_date_str:
        return []
    try:
        gd = datetime.strptime(str(grid_date_str)[:10], '%Y-%m-%d')
    except Exception:
        return []
    now = datetime.now()
    months_since = (now.year - gd.year) * 12 + (now.month - gd.month)
    results = []
    for task in _MAINT_SCHEDULE:
        iv = task['interval']
        cycles = months_since // iv
        months_until = (cycles + 1) * iv - months_since
        next_dt = _add_months(gd, (cycles + 1) * iv)
        is_overdue = months_until <= 0
        priority = 'alta' if (is_overdue or months_until <= 1) else 'media' if months_until <= 3 else 'baja'
        results.append({
            'label': task['label'], 'icon': task['icon'],
            'months_until': months_until, 'next_due': next_dt.strftime('%d/%m/%Y'),
            'is_overdue': is_overdue, 'priority': priority, 'cycles': cycles,
        })
    return results


# ─── Fetch de datos del proxy (con fallback directo a backend en proceso) ─────
def _get_backend_main():
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../backend"))
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    import main as backend_main
    return backend_main

def fetch_data_from_proxy():
    """Consulta el portafolio completo desde el backend proxy o directamente en proceso (GitHub Actions)."""
    try:
        r = requests.get("http://127.0.0.1:8000/api/plants/summary", timeout=10)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    try:
        bm = _get_backend_main()
        return bm.get_portfolio_summary()
    except Exception as exc:
        print(f"  [WARN] Error consultando resumen en proceso: {exc}")
    return None

def fetch_alerts_from_proxy():
    """Consulta las alarmas activas desde el backend proxy o directamente en proceso."""
    try:
        r = requests.get("http://127.0.0.1:8000/api/alerts", timeout=10)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    try:
        bm = _get_backend_main()
        return bm.get_alerts()
    except Exception:
        pass
    return None

def fetch_series_from_proxy(plant_code: str):
    """Consulta las series horarias y mensuales de una planta."""
    day_data, month_data = [], []
    enc = plant_code.replace("=", "__")
    try:
        r = requests.get(f"http://127.0.0.1:8000/api/plants/{enc}/kpi/day", timeout=8)
        if r.status_code == 200:
            day_data = r.json().get("data", [])
    except Exception:
        pass
    try:
        r = requests.get(f"http://127.0.0.1:8000/api/plants/{enc}/kpi/month", timeout=8)
        if r.status_code == 200:
            month_data = r.json().get("data", [])
    except Exception:
        pass
    if not month_data:
        try:
            bm = _get_backend_main()
            month_data = bm.get_plant_kpi_month(plant_code).get("data", [])
        except Exception:
            pass
    return day_data, month_data


# ─── Helpers de matplotlib ────────────────────────────────────────────────────
def _setup_ax(fig, ax):
    fig.patch.set_facecolor(C_BG)
    ax.set_facecolor('#FFFFFF')
    for sp in ['top', 'right', 'left', 'bottom']:
        ax.spines[sp].set_visible(False)
    ax.tick_params(colors='none', which='both')

def get_safe_filename(name: str) -> str:
    return "".join(c if c.isalnum() or c in ('-', '_') else '_' for c in name).strip('_')


def generate_power_chart(day_data: list, filename: str, month_data: list | None = None) -> bool:
    """Curva de potencia activa horaria (kW): Generación FV, Exportación, Autoconsumo, Importación."""
    if not HAS_MPL:
        raw_items = [
            item for item in (day_data or [])
            if 5 <= datetime.fromtimestamp(item.get("collectTime", 0) / 1000).hour <= 20
        ]
        if not raw_items:
            return False
        w, h = 640, 210
        pad_l, pad_r, pad_t, pad_b = 46, 18, 22, 30
        pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
        vals_gen = [max(0.0, float((it.get("dataItemMap") or {}).get("inverter_power") or 0)) for it in raw_items]
        vals_exp = [min(max(0.0, float((it.get("dataItemMap") or {}).get("ongrid_power") or 0)), g) for it, g in zip(raw_items, vals_gen)]
        vals_self = [max(0.0, g - e) for g, e in zip(vals_gen, vals_exp)]
        max_y = max(max(vals_gen + [1.0]) * 1.15, 1.0)
        n = max(1, len(raw_items) - 1)
        def _pts(arr):
            return " ".join(f"{pad_l + (i / n) * pw:.1f},{pad_t + ph - (v / max_y) * ph:.1f}" for i, v in enumerate(arr))
        p_gen = _pts(vals_gen)
        p_self = _pts(vals_self)
        p_exp = _pts(vals_exp)
        area_gen = f"{pad_l},{pad_t+ph} {p_gen} {pad_l+pw},{pad_t+ph}"
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<rect width="{w}" height="{h}" fill="#FAF8F2" rx="8"/>'
            f'<rect x="{pad_l}" y="{pad_t}" width="{pw}" height="{ph}" fill="#FFFFFF" rx="4"/>'
            f'<polygon points="{area_gen}" fill="{C_GOLD}" fill-opacity="0.16"/>'
            f'<polyline fill="none" stroke="{C_GOLD}" stroke-width="2.2" points="{p_gen}"/>'
            f'<polyline fill="none" stroke="{C_GREEN}" stroke-width="1.6" points="{p_self}"/>'
            f'<polyline fill="none" stroke="{C_TEAL}" stroke-width="1.6" points="{p_exp}"/>'
            f'<text x="{pad_l}" y="14" font-family="Segoe UI,sans-serif" font-size="10" fill="{C_MUTED}">Generación FV (pico {max(vals_gen):.1f} kW) · Autoconsumo · Exportación</text>'
            f'</svg>'
        )
        _safe_write_text(filename, svg)
        return True
    buy_today = 0.0
    load_today = 0.0
    if month_data:
        latest = month_data[-1].get("dataItemMap", {}) if month_data else {}
        gen_d = float(latest.get("inverterYield") or 0)
        exp_d = min(float(latest.get("ongrid_power") or 0), gen_d)
        self_d = max(0.0, gen_d - exp_d)
        buy_today = float(latest.get("buyPower") or 0)
        load_today = float(latest.get("use_power") or (self_d + buy_today))

    raw_items = [
        item for item in day_data
        if 5 <= datetime.fromtimestamp(item.get("collectTime", 0) / 1000).hour <= 20
    ]
    has_direct_buy = any(
        float((item.get("dataItemMap", {}) or {}).get("buy_power") or (item.get("dataItemMap", {}) or {}).get("buyPower") or 0) > 0.01
        for item in raw_items
    )
    count = len(raw_items)
    avg_load_kw = (load_today / count) if (count > 0 and load_today > 0) else 0.0

    series = []
    for item in raw_items:
        dt = datetime.fromtimestamp(item.get("collectTime", 0) / 1000)
        d = item.get("dataItemMap", {}) or {}
        gen  = max(0.0, float(d.get("inverter_power") or 0))
        exp  = min(max(0.0, float(d.get("ongrid_power") or 0)), gen)
        self_use = min(float(d.get("selfProvide") or max(0.0, gen - exp)), gen)
        buy  = max(0.0, float(d.get("buy_power") or d.get("buyPower") or 0))
        if not has_direct_buy and buy_today > 0:
            buy = max(0.0, avg_load_kw - self_use)

        series.append({"time": dt.strftime("%H:%M"), "gen": gen, "exp": exp,
                       "self": self_use, "buy": buy})

    fig, ax = plt.subplots(figsize=(7, 3), dpi=120)
    _setup_ax(fig, ax)

    if not series:
        ax.text(0.5, 0.5, 'Sin datos horarios disponibles hoy',
                ha='center', va='center', color=C_DIM, fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
        plt.tight_layout()
        _safe_savefig(filename, facecolor=C_BG)
        plt.close()
        return False

    times = [s["time"] for s in series]
    xi = np.linspace(0, len(times) - 1, 6, dtype=int)

    ax.plot(times, [s["gen"]  for s in series], color=C_GOLD,  label='Generación FV',  linewidth=1.8)
    ax.fill_between(times, [s["gen"]  for s in series], color=C_GOLD,  alpha=0.12)
    ax.plot(times, [s["exp"]  for s in series], color=C_TEAL,  label='Exportación',     linewidth=1.3)
    ax.fill_between(times, [s["exp"]  for s in series], color=C_TEAL,  alpha=0.10)
    ax.plot(times, [s["self"] for s in series], color=C_GREEN, label='Autoconsumo',     linewidth=1.3)
    ax.fill_between(times, [s["self"] for s in series], color=C_GREEN, alpha=0.10)
    ax.plot(times, [s["buy"]  for s in series], color=C_RED,   label='Importación',     linewidth=1.3)
    ax.fill_between(times, [s["buy"]  for s in series], color=C_RED,   alpha=0.10)

    ax.set_xticks(xi)
    ax.set_xticklabels([times[i] for i in xi], color=C_MUTED, fontsize=8)
    ax.yaxis.set_tick_params(labelcolor=C_MUTED, labelsize=8)
    ax.yaxis.grid(True, linestyle='--', alpha=0.4, color=C_BORDER)
    ax.legend(frameon=False, loc='upper left', fontsize=8, labelcolor=C_MUTED, ncol=4)
    plt.tight_layout()
    _safe_savefig(filename, facecolor=C_BG)
    plt.close()
    return True


# ─── GRÁFICO 2: Balance mensual de energía (por planta) ──────────────────────
def generate_monthly_chart(month_data: list, filename: str) -> bool:
    """Barras agrupadas: Autoconsumo + Exportación vs. Importación por día del mes."""
    if not HAS_MPL:
        if not month_data:
            return False
        w, h = 640, 210
        pad_l, pad_r, pad_t, pad_b = 46, 18, 22, 30
        pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
        items = month_data[-30:]
        gens = [max(0.0, float((it.get("dataItemMap") or {}).get("inverter_power") or (it.get("dataItemMap") or {}).get("inverterYield") or 0)) for it in items]
        exps = [min(max(0.0, float((it.get("dataItemMap") or {}).get("ongrid_power") or 0)), g) for it, g in zip(items, gens)]
        selfs = [max(0.0, g - e) for g, e in zip(gens, exps)]
        max_y = max(max(gens + [1.0]) * 1.15, 1.0)
        slot = pw / max(1, len(items))
        bw = max(4.0, slot * 0.62)
        bars_svg = []
        for i, (s_v, e_v) in enumerate(zip(selfs, exps)):
            x = pad_l + i * slot + (slot - bw) / 2
            hs = (s_v / max_y) * ph
            he = (e_v / max_y) * ph
            ys = pad_t + ph - hs
            ye = ys - he
            bars_svg.append(f'<rect x="{x:.1f}" y="{ys:.1f}" width="{bw:.1f}" height="{hs:.1f}" fill="{C_GREEN}" rx="1.5"/>')
            if he > 0.5:
                bars_svg.append(f'<rect x="{x:.1f}" y="{ye:.1f}" width="{bw:.1f}" height="{he:.1f}" fill="{C_TEAL}" rx="1.5"/>')
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<rect width="{w}" height="{h}" fill="#FAF8F2" rx="8"/>'
            f'<rect x="{pad_l}" y="{pad_t}" width="{pw}" height="{ph}" fill="#FFFFFF" rx="4"/>'
            f'{"".join(bars_svg)}'
            f'<text x="{pad_l}" y="14" font-family="Segoe UI,sans-serif" font-size="10" fill="{C_MUTED}">Balance Diario ({len(items)} días) — Autoconsumo (verde) + Exportación (azul)</text>'
            f'</svg>'
        )
        _safe_write_text(filename, svg)
        return True
    days, self_v, exp_v, buy_v = [], [], [], []
    for item in month_data:
        ts = item.get("collectTime", 0)
        dt = datetime.fromtimestamp(ts / 1000)
        d  = item.get("dataItemMap", {}) or {}
        gen  = max(0.0, float(d.get("inverter_power") or d.get("inverterYield") or d.get("PVYield") or 0))
        exp  = min(max(0.0, float(d.get("ongrid_power") or 0)), gen)
        self_use = min(float(d.get("selfUsePower") or d.get("selfProvide") or max(0.0, gen - exp)), gen)
        buy  = max(0.0, float(d.get("buyPower") or 0))
        days.append(dt.strftime("%d %b"))
        self_v.append(self_use); exp_v.append(exp); buy_v.append(buy)

    fig, ax = plt.subplots(figsize=(7, 3), dpi=120)
    _setup_ax(fig, ax)

    if not days:
        ax.text(0.5, 0.5, 'Sin datos mensuales disponibles',
                ha='center', va='center', color=C_DIM, fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
        plt.tight_layout()
        _safe_savefig(filename, facecolor=C_BG)
        plt.close()
        return False

    x = np.arange(len(days)); w = 0.35
    ax.bar(x - w/2, self_v, w, label='Autoconsumo',     color=C_GREEN, alpha=0.9, zorder=3)
    ax.bar(x - w/2, exp_v,  w, bottom=self_v, label='Exportación Red', color=C_TEAL, alpha=0.9, zorder=3)
    ax.bar(x + w/2, buy_v,  w, label='Importación Red', color=C_RED,   alpha=0.9, zorder=3)

    step = max(1, len(days) // 6)
    xi = np.arange(0, len(days), step)
    ax.set_xticks(xi)
    ax.set_xticklabels([days[i] for i in xi], color=C_MUTED, fontsize=8)
    ax.yaxis.set_tick_params(labelcolor=C_MUTED, labelsize=8)
    ax.yaxis.grid(True, linestyle='--', alpha=0.4, color=C_BORDER)
    ax.legend(frameon=False, loc='upper right', fontsize=8, labelcolor=C_MUTED)
    plt.tight_layout()
    _safe_savefig(filename, facecolor=C_BG)
    plt.close()
    return True


# ─── GRÁFICO 3: Comparativo de generación del portafolio ─────────────────────
def generate_portfolio_chart(plants_data: list, filename: str) -> bool:
    """
    Barra horizontal por planta: generación real vs esperada.
    Color por estado de salud. Muestra PR% como etiqueta.
    """
    if not plants_data:
        return False
    if not HAS_MPL:
        w = 640
        row_h = 28
        pad_t, pad_b, pad_l, pad_r = 26, 20, 145, 70
        h = pad_t + pad_b + len(plants_data) * row_h
        pw = w - pad_l - pad_r
        max_x = max(max([d.get("expected") or 1.0 for d in plants_data] + [d.get("day_power") or 1.0 for d in plants_data]) * 1.15, 1.0)
        rows_svg = []
        for i, d in enumerate(plants_data):
            y = pad_t + i * row_h
            nm = str(d.get("name", ""))[:20]
            act = float(d.get("day_power") or 0)
            exp = float(d.get("expected") or 0)
            pr = d.get("pr")
            w_exp = (exp / max_x) * pw
            w_act = (act / max_x) * pw
            clr = C_GREEN if d.get("health") == 3 else C_GOLD if d.get("health") == 2 else C_RED
            pr_lbl = f"{pr:.0f}% PR" if pr is not None else f"{act:.0f} kWh"
            rows_svg.append(
                f'<text x="{pad_l - 8}" y="{y + 16}" text-anchor="end" font-family="Segoe UI,sans-serif" font-size="10.5" fill="{C_DARK}" font-weight="600">{nm}</text>'
                f'<rect x="{pad_l}" y="{y + 5}" width="{w_exp:.1f}" height="14" fill="#E2E8F0" rx="3"/>'
                f'<rect x="{pad_l}" y="{y + 7}" width="{w_act:.1f}" height="10" fill="{clr}" rx="3"/>'
                f'<text x="{pad_l + max(w_act, w_exp) + 6:.1f}" y="{y + 16}" font-family="Segoe UI,sans-serif" font-size="10" fill="{C_DARK}" font-weight="700">{pr_lbl}</text>'
            )
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<rect width="{w}" height="{h}" fill="#FAF8F2" rx="8"/>'
            f'{"".join(rows_svg)}'
            f'</svg>'
        )
        _safe_write_text(filename, svg)
        return True

    fig_h = max(3.0, len(plants_data) * 0.6 + 1.2)
    fig, ax = plt.subplots(figsize=(8, fig_h), dpi=120)
    _setup_ax(fig, ax)

    names    = [d['name'].replace('HDA ', '').replace('HACIENDA ', '')[:20] for d in plants_data]
    actual   = [d['day_power']  for d in plants_data]
    expected = [d['expected']   for d in plants_data]
    colors   = [C_GREEN if d['health'] == 3 else C_GOLD if d['health'] == 2 else C_RED
                for d in plants_data]

    y = np.arange(len(names))
    ax.barh(y, expected, height=0.55, color='#E2E8F0', zorder=2, label='Generación esperada')
    ax.barh(y, actual,   height=0.35, color=colors,    zorder=3, label='Generación real')

    x_max = max(max(expected + [1.0]), max(actual + [1.0])) * 1.22
    for i, d in enumerate(plants_data):
        pr = d.get('pr')
        lbl = f"{pr:.0f}% PR" if pr is not None else "sin cap."
        clr = C_GREEN if (pr and pr >= PR_WARN) else C_GOLD if (pr and pr >= PR_CRIT) else C_RED if pr else C_DIM
        ax.text(max(actual[i], 0.5) + x_max * 0.012, i, lbl,
                va='center', ha='left', fontsize=8, color=clr, fontweight='bold')

    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=9, color=C_DARK)
    ax.set_xlim(0, x_max)
    ax.set_xlabel('kWh generados hoy', fontsize=8, color=C_MUTED)
    ax.xaxis.set_tick_params(labelcolor=C_MUTED, labelsize=8)
    ax.xaxis.grid(True, linestyle='--', alpha=0.4, color=C_BORDER)

    legend_patches = [
        mpatches.Patch(color='#E2E8F0', label='Generación esperada'),
        mpatches.Patch(color=C_GREEN,   label='Operativa'),
        mpatches.Patch(color=C_GOLD,    label='En alarma'),
        mpatches.Patch(color=C_RED,     label='Offline'),
    ]
    ax.legend(handles=legend_patches, frameon=False, loc='lower right',
              fontsize=7.5, labelcolor=C_MUTED, ncol=2)
    plt.tight_layout()
    _safe_savefig(filename, facecolor=C_BG)
    plt.close()
    return True


# ─── GRÁFICO 4: HSP real por planta ──────────────────────────────────────────
def generate_hsp_chart(plants_data: list, filename: str) -> bool:
    """
    Barras de HSP real por planta (calculado desde generación/capacidad).
    Línea de referencia en 4.5 h/día. Coloreado por nivel de rendimiento.
    """
    data = [d for d in plants_data if d.get('capacity', 0) > 0 and d.get('day_power', 0) > 0]
    if not data:
        return False
    if not HAS_MPL:
        w, h = 640, 220
        pad_l, pad_r, pad_t, pad_b = 42, 18, 24, 48
        pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
        max_y = max(max([float(d.get("hsp_real") or 0) for d in data] + [HSP_REF]) * 1.2, 5.5)
        slot = pw / max(1, len(data))
        bw = min(32.0, slot * 0.58)
        bars_svg = []
        for i, d in enumerate(data):
            val = float(d.get("hsp_real") or 0)
            bh = (val / max_y) * ph
            x = pad_l + i * slot + (slot - bw) / 2
            y = pad_t + ph - bh
            clr = C_GREEN if val >= 3.8 else C_GOLD if val >= 2.5 else C_RED
            nm = str(d.get("name", "")).replace("HDA ", "").replace("HACIENDA ", "")[:11]
            bars_svg.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{clr}" rx="3"/>'
                f'<text x="{x + bw/2:.1f}" y="{y - 4:.1f}" text-anchor="middle" font-family="Segoe UI,sans-serif" font-size="9.5" font-weight="700" fill="{C_DARK}">{val:.1f}h</text>'
                f'<text x="{x + bw/2:.1f}" y="{pad_t + ph + 16:.1f}" text-anchor="middle" font-family="Segoe UI,sans-serif" font-size="8.5" fill="{C_MUTED}">{nm}</text>'
            )
        y_ref = pad_t + ph - (HSP_REF / max_y) * ph
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<rect width="{w}" height="{h}" fill="#FAF8F2" rx="8"/>'
            f'<rect x="{pad_l}" y="{pad_t}" width="{pw}" height="{ph}" fill="#FFFFFF" rx="4"/>'
            f'<line x1="{pad_l}" y1="{y_ref:.1f}" x2="{pad_l + pw}" y2="{y_ref:.1f}" stroke="{C_DIM}" stroke-dasharray="4,4" stroke-width="1.4"/>'
            f'{"".join(bars_svg)}'
            f'</svg>'
        )
        _safe_write_text(filename, svg)
        return True
    if not data:
        return False

    fig, ax = plt.subplots(figsize=(7, 3.2), dpi=120)
    _setup_ax(fig, ax)

    names    = [d['name'].replace('HDA ', '').replace('HACIENDA ', '')[:15] for d in data]
    hsp_vals = [d.get('hsp_real') or 0 for d in data]
    colors   = [C_GREEN if h >= 3.8 else C_GOLD if h >= 2.5 else C_RED for h in hsp_vals]

    x = np.arange(len(names))
    bars = ax.bar(x, hsp_vals, color=colors, width=0.5, zorder=3, edgecolor='white', linewidth=0.5)
    ax.axhline(y=HSP_REF, color=C_DIM, linestyle='--', linewidth=1.4,
               label=f'Referencia {HSP_REF} h/día', zorder=4)

    for bar, val in zip(bars, hsp_vals):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width() / 2, val + 0.06,
                    f'{val:.1f}h', ha='center', va='bottom',
                    fontsize=8, color=C_DARK, fontweight='bold')

    ax.set_xticks(x)
    ax.set_xticklabels(names, rotation=16, ha='right', fontsize=8, color=C_DARK)
    ax.set_ylabel('HSP Real (h)', fontsize=8, color=C_MUTED)
    ax.yaxis.set_tick_params(labelcolor=C_MUTED, labelsize=8)
    ax.yaxis.grid(True, linestyle='--', alpha=0.4, color=C_BORDER)

    legend_patches = [
        mpatches.Patch(color=C_GREEN, label='≥ 3.8 h — Buen rendimiento'),
        mpatches.Patch(color=C_GOLD,  label='2.5–3.8 h — Bajo rendimiento'),
        mpatches.Patch(color=C_RED,   label='< 2.5 h — Rendimiento crítico'),
    ]
    ax.legend(handles=legend_patches, frameon=False, fontsize=7.5,
              labelcolor=C_MUTED, loc='upper right')
    plt.tight_layout()
    _safe_savefig(filename, facecolor=C_BG)
    plt.close()
    return True


# ═══════════════════════════════════════════════════════════════════════════════
#  REPORTE EJECUTIVO — HTML GERENCIAL
# ═══════════════════════════════════════════════════════════════════════════════
def build_executive_html_report(
    data,
    alarms_data=None,
    logo_src: str = "cid:logo",
    portfolio_chart_src: str = "cid:portfolio_chart",
    hsp_chart_src: str = "cid:hsp_chart",
) -> str:
    """
    Genera el reporte ejecutivo de cierre para el gerente de SOLGER.
    Nivel: senior de gestión de activos fotovoltaicos.
    """
    now      = datetime.now()
    now_str  = now.strftime("%d de %B de %Y — %H:%M")
    today_str = now.strftime("%d/%m/%Y")

    summary  = (data or {}).get("summary", {})
    plants   = (data or {}).get("plants",  [])
    kpi_list = (data or {}).get("kpis",    [])
    alarms   = (alarms_data or {}).get("alarms", [])

    kpi_map = {
        (k.get("plantCode") or k.get("stationCode")): k.get("dataItemMap", {})
        for k in kpi_list
    }

    # ── KPIs globales del portafolio ─────────────────────────────────────────
    total_cap  = summary.get("totalCapacity_kWp", 0)
    today_kwh  = summary.get("totalEnergyToday_kWh", 0)
    month_kwh  = summary.get("totalEnergyMonth_kWh", 0)
    total_kwh  = summary.get("totalEnergyTotal_kWh", 0)
    co2        = summary.get("co2Avoided_ton", 0)
    active_p   = summary.get("activePlants", 0)
    n_plants   = summary.get("totalPlants", len(plants))

    # ── Rendimiento por planta + CREG 174 portafolio ──────────────────────────
    plants_perf = []
    hsp_list    = []
    port_exp = port_self = port_buy = port_exc1 = port_exc2 = port_net_buy = 0.0
    for p in plants:
        dim   = kpi_map.get(p.get("plantCode"), {})
        raw_cap = float(p.get("capacity") or 0)
        cap   = float(p.get("effectiveCapacity_kWp") or raw_cap or 0)
        day_p = float(dim.get("day_power") or 0)
        health = dim.get("real_health_state", 0)
        cap_est = bool(p.get("capacityEstimated")) or (raw_cap <= 0 and cap > 0)

        p_exp = min(max(0.0, float(dim.get("day_on_grid_energy") or 0)), day_p)
        p_self = max(0.0, day_p - p_exp)
        p_load = float(dim.get("day_use_energy") or 0)
        if p_load <= 0:
            p_load = p_self
        p_buy = max(0.0, p_load - p_self)
        p_e1 = min(p_exp, p_buy)
        p_e2 = max(0.0, p_exp - p_buy)
        p_nb = max(0.0, p_buy - p_e1)
        port_exp += p_exp
        port_self += p_self
        port_buy += p_buy
        port_exc1 += p_e1
        port_exc2 += p_e2
        port_net_buy += p_nb

        hsp_real = None
        pr       = None
        expected = cap * HSP_REF * EFF if cap > 0 else 0

        if cap > 0 and day_p > 0:
            hsp_real = day_p / (cap * EFF)
            hsp_list.append(hsp_real)
            pr = (day_p / expected * 100) if expected > 0 else None

        plants_perf.append({
            "name": p.get("plantName", ""),
            "capacity": cap, "cap_estimated": cap_est,
            "day_power": day_p,
            "month_power": float(dim.get("month_power") or 0),
            "health": health, "hsp_real": hsp_real, "pr": pr, "expected": expected,
            "gridConnectionDate": p.get("gridConnectionDate"),
        })

    avg_hsp = sum(hsp_list) / len(hsp_list) if hsp_list else None
    prs     = [p['pr'] for p in plants_perf if p['pr'] is not None]
    avg_pr  = sum(prs) / len(prs) if prs else None

    # ── Clasificación de alarmas ──────────────────────────────────────────────
    a_revisar, a_monitoreo, a_generica = [], [], []
    for a in alarms:
        cls = classify_alarm(a.get('alarmName', ''), a.get('alarmCause', ''))
        (a_revisar if cls == 'REVISAR' else a_monitoreo if cls == 'MONITOREO' else a_generica).append(a)

    # ── Helpers de color ──────────────────────────────────────────────────────
    def _hc(h):
        return C_GREEN if (h and h >= 3.8) else C_GOLD if (h and h >= 2.5) else C_RED if h else C_MUTED

    def _pc(p):
        return C_GREEN if (p and p >= PR_WARN) else C_GOLD if (p and p >= PR_CRIT) else C_RED if p else C_MUTED

    def _hfmt(h):
        return f"{h:.1f} h" if h else "—"

    def _pfmt(p):
        return f"{p:.0f}%" if p is not None else "N/D"

    # ── Fila KPI superior ─────────────────────────────────────────────────────
    hsp_kpi = f"{avg_hsp:.1f} h/día" if avg_hsp else "N/D"
    pr_kpi  = f"{avg_pr:.0f}%" if avg_pr else "N/D"
    kpi_cells = ""
    for lbl, val, unit, clr in [
        ("Capacidad Total",  f"{total_cap:.1f}",  "kWp instalados",   C_DARK),
        ("Generación Hoy",   f"{today_kwh:.1f}",  "kWh producidos",   C_GOLD),
        ("HSP Real Prom.",   hsp_kpi,             "horas sol pico",   _hc(avg_hsp)),
        ("PR Portafolio",    pr_kpi,              "rendimiento real",  _pc(avg_pr)),
        ("CO₂ Evitado",      f"{co2:.2f}",        "toneladas acum.",   C_TEAL),
    ]:
        kpi_cells += (
            f'<td style="width:20%;padding:16px 4px;text-align:center;'
            f'border-right:1px solid rgba(15,23,42,0.06);">'
            f'<div style="font-size:9px;color:{C_MUTED};text-transform:uppercase;'
            f'letter-spacing:0.08em;font-weight:700;margin-bottom:5px;">{lbl}</div>'
            f'<div style="font-size:17px;font-weight:800;color:{clr};'
            f'letter-spacing:-0.02em;">{val}</div>'
            f'<div style="font-size:9px;color:{C_DIM};margin-top:2px;">{unit}</div>'
            f'</td>'
        )

    # ── Tabla de rendimiento por planta ───────────────────────────────────────
    plant_rows = ""
    for pp in sorted(plants_perf, key=lambda x: -(x['day_power'] or 0)):
        h = pp['health']
        if   h == 3: hl, hc_lbl, hbg = "Operativa",  "#166534", "#DCFCE7"
        elif h == 2: hl, hc_lbl, hbg = "Alarma",     "#92400E", "#FEF9C3"
        elif h == 1: hl, hc_lbl, hbg = "Offline",    "#991B1B", "#FEE2E2"
        else:        hl, hc_lbl, hbg = "Sin datos",  C_MUTED,   "#F1F5F9"

        cap_lbl = f"{pp['capacity']:.1f} kWp{' *' if pp.get('cap_estimated') else ''}" if pp['capacity'] > 0 else f"<span style='color:{C_DIM};'>N/C *</span>"
        hsp_v = pp['hsp_real']
        hsp_lbl = f"<span style='font-weight:700;color:{_hc(hsp_v)};'>{hsp_v:.1f} h</span>" if hsp_v else f"<span style='color:{C_DIM};'>—</span>"

        pr_v = pp['pr']
        if pr_v is not None:
            pw = min(100, max(0, pr_v))
            pc = _pc(pr_v)
            pr_cell = (
                f'<div style="display:flex;align-items:center;gap:5px;min-width:90px;">'
                f'<div style="flex:1;height:5px;border-radius:3px;background:#E2E8F0;overflow:hidden;">'
                f'<div style="width:{pw:.0f}%;height:100%;background:{pc};border-radius:3px;"></div></div>'
                f'<span style="font-size:11px;font-weight:800;color:{pc};min-width:30px;">{pr_v:.0f}%</span></div>'
            )
        else:
            pr_cell = f"<span style='font-size:10px;color:{C_DIM};font-style:italic;'>Sin cap.</span>"

        # Próximo mantenimiento
        tasks = calc_maintenance_due(pp['gridConnectionDate'])
        urgent = next((t for t in tasks if t['priority'] == 'alta'), None)
        soon   = next((t for t in tasks if t['priority'] == 'media'), None)
        maint_tag = ""
        if urgent:
            maint_tag = f"<span style='font-size:10px;font-weight:700;color:{C_RED};'>⏰ {urgent['label']} ({urgent['next_due']})</span>"
        elif soon:
            maint_tag = f"<span style='font-size:10px;font-weight:700;color:#92400E;'>📅 {soon['label']} ({soon['next_due']})</span>"
        else:
            maint_tag = f"<span style='font-size:10px;color:{C_GREEN};font-weight:600;'>✅ Al día</span>"

        plant_rows += (
            f'<tr style="border-bottom:1px solid rgba(15,23,42,0.05);">'
            f'<td style="padding:9px 14px;font-weight:600;font-size:12.5px;color:{C_DARK};">{pp["name"]}</td>'
            f'<td style="padding:9px 14px;text-align:center;font-size:12px;color:{C_MUTED};">{cap_lbl}</td>'
            f'<td style="padding:9px 14px;text-align:center;font-size:13px;font-weight:800;color:{C_DARK};letter-spacing:-0.02em;">'
            f'{pp["day_power"]:.1f} <span style="font-size:10px;font-weight:500;color:{C_DIM};">kWh</span></td>'
            f'<td style="padding:9px 14px;text-align:center;">{hsp_lbl}</td>'
            f'<td style="padding:9px 14px;">{pr_cell}</td>'
            f'<td style="padding:9px 14px;text-align:center;">'
            f'<span style="display:inline-block;padding:2px 9px;border-radius:20px;font-size:10.5px;font-weight:700;color:{hc_lbl};background:{hbg};">{hl}</span></td>'
            f'<td style="padding:9px 14px;">{maint_tag}</td>'
            f'</tr>'
        )

    cap_note = (
        f'<div style="padding:5px 14px 8px;font-size:10px;color:{C_DIM};">'
        f'* Capacidad estimada estadísticamente (P90 histórico) para cálculo de HSP real y PR.</div>'
        if any(p['cap_estimated'] for p in plants_perf) else ''
    )

    # ── Cards de alarmas ──────────────────────────────────────────────────────
    def _alarm_card(a, dot_clr):
        nm   = a.get('alarmName', 'Sin nombre')
        caus = a.get('alarmCause', '')
        sug  = a.get('repairSuggestion', '')
        sta  = a.get('stationCode', '')
        dev  = a.get('devName', '')
        rt   = a.get('raiseTime')
        time_html = ''
        if rt:
            h_act = int((datetime.now().timestamp() * 1000 - rt) / 3_600_000)
            dt_f  = datetime.fromtimestamp(rt / 1000).strftime('%d/%m %H:%M')
            tc    = C_RED if h_act > 24 else C_DIM
            time_html = f"<div style='font-size:10px;color:{C_DIM};margin-top:3px;'>🕐 {dt_f} — <span style='color:{tc};font-weight:700;'>{h_act}h activa</span></div>"
        sug_html = (
            f"<div style='font-size:11px;padding:4px 8px;border-radius:4px;background:rgba(36,165,174,0.07);"
            f"border-left:3px solid {C_TEAL};color:{C_TEAL};margin-top:5px;font-weight:600;'>🔧 {sug}</div>"
        ) if sug else ''
        caus_html = (
            '<div style="font-size:10.5px;color:' + C_DIM + ';margin-top:3px;font-style:italic;">📌 ' + caus + '</div>'
            if caus else ''
        )
        return (
            f'<div style="padding:10px 0;border-bottom:1px solid rgba(15,23,42,0.05);">'
            f'<div style="display:flex;gap:8px;align-items:flex-start;">'
            f'<div style="width:7px;height:7px;border-radius:50%;background:{dot_clr};margin-top:4px;flex-shrink:0;"></div>'
            f'<div><div style="font-size:12.5px;font-weight:700;color:{C_DARK};">{nm}</div>'
            f'<div style="font-size:11px;color:{C_MUTED};margin-top:1px;">{dev or sta}</div>'
            f'{caus_html}{sug_html}{time_html}</div></div></div>'
        )

    rev_html = ("".join(_alarm_card(a, C_RED) for a in a_revisar)
                if a_revisar else
                f"<p style='text-align:center;font-size:12px;color:{C_MUTED};padding:18px 0;'>"
                f"Sin alarmas operativas activas que requieran intervención técnica.</p>")

    mon_shown = a_monitoreo[:4]
    mon_html  = "".join(_alarm_card(a, C_GOLD) for a in mon_shown)
    if len(a_monitoreo) > 4:
        mon_html += (
            f"<div style='font-size:10.5px;color:{C_DIM};padding:8px 0 0;font-style:italic;'>"
            f"... y <strong>{len(a_monitoreo) - 4}</strong> pérdidas de comunicación adicionales. "
            f"Verificar conectividad de data loggers en portal FusionSolar.</div>"
        )
    if not a_monitoreo:
        mon_html = f"<p style='text-align:center;font-size:12px;color:{C_MUTED};padding:18px 0;'>Sin pérdidas de comunicación activas.</p>"

    # ── Mantenimiento preventivo ──────────────────────────────────────────────
    maint_rows = ""
    for p in plants:
        tasks = calc_maintenance_due(p.get("gridConnectionDate"))
        pending = [t for t in tasks if t['priority'] in ('alta', 'media')]
        if not pending:
            continue
        tags = "".join(
            f"<span style='display:inline-block;padding:2px 8px;border-radius:12px;font-size:10.5px;"
            f"font-weight:700;color:{'#991B1B' if t['priority'] == 'alta' else '#92400E'};"
            f"background:{'#FEE2E2' if t['priority'] == 'alta' else '#FEF9C3'};margin:2px;'>"
            f"{'⏰' if t['is_overdue'] else '📅'} {t['label']} — {t['next_due']}</span>"
            for t in pending
        )
        maint_rows += (
            f'<tr style="border-bottom:1px solid rgba(15,23,42,0.05);">'
            f'<td style="padding:9px 14px;font-size:12.5px;font-weight:600;color:{C_DARK};">{p.get("plantName","")}</td>'
            f'<td style="padding:9px 14px;">{tags}</td>'
            f'</tr>'
        )

    if maint_rows:
        maint_section = (
            f'<div style="background:#FFFBF0;border:1px solid rgba(245,185,20,0.22);border-radius:8px;'
            f'padding:10px 14px;margin-bottom:14px;font-size:11px;color:#92400E;">'
            f'⚠️ Fechas estimadas desde la fecha de conexión a la red. '
            f'Registre las intervenciones realizadas en el portal de monitoreo para calibrar el calendario automáticamente.</div>'
            f'<table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">'
            f'<thead><tr style="background:#F8FAFC;border-bottom:2px solid rgba(15,23,42,0.07);">'
            f'<th style="padding:7px 14px;text-align:left;font-size:10px;font-weight:700;text-transform:uppercase;'
            f'letter-spacing:0.05em;color:{C_MUTED};">Planta</th>'
            f'<th style="padding:7px 14px;text-align:left;font-size:10px;font-weight:700;text-transform:uppercase;'
            f'letter-spacing:0.05em;color:{C_MUTED};">Tareas Pendientes / Próximas (estimado)</th>'
            f'</tr></thead><tbody>{maint_rows}</tbody></table>'
        )
    else:
        maint_section = (
            f'<div style="text-align:center;padding:20px;font-size:12px;color:{C_MUTED};">'
            f'✅ Todas las plantas tienen su mantenimiento preventivo al día.</div>'
        )

    # ── Generación del mes vs hoy (contexto temporal) ─────────────────────────
    month_ctx = ""
    if month_kwh > 0 and today_kwh > 0:
        days_elapsed = now.day
        proj = (today_kwh + month_kwh) / days_elapsed * 30 if days_elapsed > 1 else month_kwh
        month_ctx = (
            f'<div style="background:#F0F9FF;border:1px solid rgba(36,165,174,0.2);border-radius:8px;'
            f'padding:10px 16px;margin:0 24px 16px;display:flex;gap:24px;align-items:center;'
            f'flex-wrap:wrap;font-size:11.5px;">'
            f'<span style="color:{C_TEAL};font-weight:700;">📊 Contexto mensual:</span>'
            f'<span style="color:{C_MUTED};">Acumulado del mes: <strong style="color:{C_DARK};">{month_kwh:.0f} kWh</strong></span>'
            f'<span style="color:{C_MUTED};">Proyección mensual: <strong style="color:{C_DARK};">{proj:.0f} kWh</strong></span>'
            f'<span style="color:{C_MUTED};">Generación histórica acum.: <strong style="color:{C_DARK};">{total_kwh/1000:.1f} MWh</strong></span>'
            f'</div>'
        )

    # ══════════════════════════════════════════════════════════════════════════
    #  HTML FINAL
    # ══════════════════════════════════════════════════════════════════════════
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>SOLGER — Reporte Ejecutivo {today_str}</title>
</head>
<body style="margin:0;padding:20px 0;background:#F0F2F5;font-family:'Segoe UI',Tahoma,Geneva,Verdana,sans-serif;color:{C_DARK};">
<table width="100%" cellpadding="0" cellspacing="0">
<tr><td align="center">
<table width="680" cellpadding="0" cellspacing="0"
  style="max-width:680px;background:#FFFFFF;border-radius:16px;overflow:hidden;
         box-shadow:0 4px 24px rgba(15,23,42,0.08);border:1px solid rgba(15,23,42,0.06);">

  <!-- ═══ ENCABEZADO ══════════════════════════════════════════════════════════ -->
  <tr>
    <td style="background:linear-gradient(135deg,{C_DARK} 0%,#1E3A5F 60%,#0F2440 100%);padding:0;">
      <div style="height:4px;background:linear-gradient(90deg,{C_GOLD},{C_GREEN},{C_TEAL});"></div>
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td style="padding:22px 28px 18px;">
            <img src="{logo_src or '/logo.png'}" onerror="this.onerror=null;this.src='/logo.png';" alt="SOLGER" style="height:30px;width:auto;background:rgba(255,255,255,0.92);padding:4px 10px;border-radius:6px;" />
            <div style="margin-top:10px;font-size:19px;font-weight:800;color:#FFFFFF;letter-spacing:-0.02em;line-height:1.2;">
              Reporte Ejecutivo — Cierre Operativo Diario
            </div>
            <div style="font-size:11px;color:{C_DIM};margin-top:4px;">{now_str} · Valle del Cauca, Colombia</div>
          </td>
          <td style="padding:22px 28px 18px;text-align:right;vertical-align:middle;">
            <div style="display:inline-block;background:rgba(88,174,50,0.12);border:1px solid rgba(88,174,50,0.25);
                        border-radius:10px;padding:10px 16px;text-align:center;">
              <div style="font-size:9px;color:{C_DIM};text-transform:uppercase;letter-spacing:0.1em;font-weight:700;">PLANTAS ACTIVAS</div>
              <div style="font-size:26px;font-weight:800;color:{C_GREEN};letter-spacing:-0.03em;line-height:1.1;">
                {active_p}<span style="font-size:14px;color:{C_DIM};">/{n_plants}</span>
              </div>
              <div style="font-size:9px;color:{C_DIM};">del portafolio</div>
            </div>
          </td>
        </tr>
      </table>
    </td>
  </tr>

  <!-- ═══ KPIs ════════════════════════════════════════════════════════════════ -->
  <tr>
    <td style="background:#FAFBFC;border-bottom:1px solid rgba(15,23,42,0.06);">
      <table width="100%" cellpadding="0" cellspacing="0"><tr>{kpi_cells}</tr></table>
    </td>
  </tr>
  <tr>
    <td style="padding:10px 28px;background:#F1F5F9;border-bottom:1px solid rgba(15,23,42,0.06);font-size:11px;color:{C_MUTED};">
      <strong style="color:{C_DARK};">CREG 174 Portafolio (Hoy):</strong>
      &nbsp; Autoconsumo <strong style="color:#3D8A1F;">{port_self:.1f} kWh</strong>
      &nbsp;·&nbsp; Inyectado Red <strong style="color:#1A8A92;">{port_exp:.1f} kWh</strong>
      &nbsp;·&nbsp; Exc. Tipo 1 <strong style="color:#3D8A1F;">{port_exc1:.1f} kWh</strong>
      &nbsp;·&nbsp; Exc. Tipo 2 <strong style="color:#1A8A92;">{port_exc2:.1f} kWh</strong>
      &nbsp;·&nbsp; Neto Red <strong style="color:{C_RED if port_net_buy > 0 else '#3D8A1F'};">{port_net_buy:.1f} kWh</strong>
    </td>
  </tr>

  <!-- ═══ CONTEXTO MENSUAL ════════════════════════════════════════════════════ -->
  <tr><td style="padding-top:16px;">{month_ctx}</td></tr>

  <!-- ═══ DIAGNÓSTICO POR PLANTA ══════════════════════════════════════════════ -->
  <tr>
    <td style="padding:0;">
      <div style="padding:4px 24px 10px;">
        <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{C_MUTED};">
          Diagnóstico de Rendimiento por Planta
        </div>
        <div style="font-size:10.5px;color:{C_DIM};margin-top:2px;">
          PR = Generación real / (Capacidad × {HSP_REF}h × {EFF:.0%}) · HSP real calculado desde producción del día.
          Referencia de rendimiento óptimo: ≥ 3.6 kWh/kWp/día.
        </div>
      </div>
      <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">
        <thead>
          <tr style="background:#F8FAFC;border-bottom:2px solid rgba(15,23,42,0.07);">
            {''.join(f'<th style="padding:8px 14px;text-align:{"center" if i > 0 else "left"};font-size:9.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:{C_MUTED};">{h}</th>' for i, h in enumerate(['Planta', 'Cap. (kWp)', 'Gen. Hoy', 'HSP Real', 'PR', 'Estado', 'Próx. Mant.']))}
          </tr>
        </thead>
        <tbody>{plant_rows}</tbody>
      </table>
      {cap_note}
    </td>
  </tr>

  <!-- ═══ GRÁFICO: PORTAFOLIO ══════════════════════════════════════════════════ -->
  <tr>
    <td style="padding:20px 24px 10px;">
      <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{C_MUTED};margin-bottom:12px;">
        Generación Real vs. Esperada — Comparativo del Portafolio
      </div>
      <img src="{portfolio_chart_src}" alt="Comparativo portafolio"
           style="width:100%;max-width:628px;height:auto;border-radius:8px;border:1px solid rgba(15,23,42,0.06);" />
    </td>
  </tr>

  <!-- ═══ GRÁFICO: HSP ═════════════════════════════════════════════════════════ -->
  <tr>
    <td style="padding:10px 24px 20px;">
      <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{C_MUTED};margin-bottom:12px;">
        Horas de Sol Pico Real por Planta — Ref. {HSP_REF} h/día (Valle del Cauca)
      </div>
      <img src="{hsp_chart_src}" alt="HSP por planta"
           style="width:100%;max-width:628px;height:auto;border-radius:8px;border:1px solid rgba(15,23,42,0.06);" />
      <div style="font-size:10px;color:{C_DIM};margin-top:6px;font-style:italic;">
        HSP real = Generación diaria (kWh) / (Capacidad instalada (kWp) × {EFF:.0%} eficiencia).
        Valores bajos indican pérdidas por suciedad, sombreado parcial o degradación del inversor.
      </div>
    </td>
  </tr>

  <!-- ═══ SEPARADOR ════════════════════════════════════════════════════════════ -->
  <tr><td><div style="height:1px;background:linear-gradient(90deg,transparent,rgba(15,23,42,0.08),transparent);margin:0 24px;"></div></td></tr>

  <!-- ═══ ALARMAS ══════════════════════════════════════════════════════════════ -->
  <tr>
    <td style="padding:20px 24px 10px;">
      <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{C_MUTED};margin-bottom:4px;">
        Novedades Operativas — Alarmas Activas
      </div>
      <div style="font-size:10.5px;color:{C_DIM};margin-bottom:14px;">
        Total: <strong>{len(alarms)}</strong> alarmas ·
        <span style="color:{C_RED};font-weight:700;">{len(a_revisar)} operativas a revisar</span> ·
        <span style="color:#92400E;font-weight:700;">{len(a_monitoreo)} pérdidas de comunicación</span>
      </div>
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr valign="top">
          <td style="width:50%;padding-right:8px;">
            <div style="background:#FFF8F8;border:1px solid rgba(239,68,68,0.14);border-radius:10px;padding:14px;border-top:3px solid {C_RED};">
              <div style="font-size:10.5px;font-weight:700;color:#991B1B;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:10px;">
                🔴 Alarmas Operativas a Revisar ({len(a_revisar)})
              </div>
              {rev_html}
            </div>
          </td>
          <td style="width:50%;padding-left:8px;">
            <div style="background:#FFFBF0;border:1px solid rgba(245,185,20,0.18);border-radius:10px;padding:14px;border-top:3px solid {C_GOLD};">
              <div style="font-size:10.5px;font-weight:700;color:#92400E;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:8px;">
                🟡 Pérdida Comunicación Logger ({len(a_monitoreo)})
              </div>
              <div style="font-size:10px;color:{C_DIM};margin-bottom:8px;font-style:italic;">
                Pérdidas de conexión del data logger con FusionSolar Cloud.
                No implican detención de la planta. Verificar red y módulos de comunicación.
              </div>
              {mon_html}
            </div>
          </td>
        </tr>
      </table>
    </td>
  </tr>

  <!-- ═══ SEPARADOR ════════════════════════════════════════════════════════════ -->
  <tr><td><div style="height:1px;background:linear-gradient(90deg,transparent,rgba(15,23,42,0.08),transparent);margin:12px 24px;"></div></td></tr>

  <!-- ═══ MANTENIMIENTO ═════════════════════════════════════════════════════════ -->
  <tr>
    <td style="padding:10px 24px 20px;">
      <div style="font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{C_MUTED};margin-bottom:12px;">
        📅 Calendario de Mantenimiento Preventivo
      </div>
      <div style="font-size:10.5px;color:{C_DIM};margin-bottom:12px;">
        Limpieza de módulos: cada 6 meses · Inspección eléctrica: cada 12 meses ·
        Termografía infrarroja: cada 24 meses. Basado en fecha de conexión a la red.
      </div>
      {maint_section}
    </td>
  </tr>

  <!-- ═══ PIE DE PÁGINA ═════════════════════════════════════════════════════════ -->
  <tr>
    <td style="background:{C_DARK};padding:18px 28px;border-radius:0 0 16px 16px;">
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td>
            <div style="font-size:12px;font-weight:700;color:#CBD5E1;">SOLGER Gestión Solar</div>
            <div style="font-size:10.5px;color:#475569;margin-top:3px;">
              Operación &amp; Mantenimiento de Activos Fotovoltaicos · Valle del Cauca, Colombia
            </div>
            <div style="font-size:10px;color:#334155;margin-top:3px;">
              Datos automatizados· {now_str}
            </div>
          </td>
          <td style="text-align:right;vertical-align:top;">
            <div style="font-size:9px;color:#334155;line-height:1.6;">
              HSP ref.: {HSP_REF} h/día (Valle del Cauca)<br>
              Factor pérdidas: η = {EFF:.0%}<br>
              Factor CO₂ UPME: 0.000385 t/kWh<br>
              Gen. histórica: {total_kwh/1000:.1f} MWh acumulados
            </div>
          </td>
        </tr>
      </table>
    </td>
  </tr>

</table>
</td></tr>
</table>
</body>
</html>"""


# ─── Reporte individual de planta (preservado) ────────────────────────────────
def build_html_report(data):
    """Alias para compatibilidad — usa el reporte ejecutivo."""
    return build_executive_html_report(data)


def _fmt_cop(v: float) -> str:
    """Formato pesos colombianos: $1.234.567"""
    try:
        return "$" + f"{round(v):,.0f}".replace(",", ".")
    except Exception:
        return "$0"


def _fmt_kwh(v: float) -> str:
    if abs(v) >= 1000:
        return f"{v / 1000:,.2f} MWh".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{v:,.1f} kWh".replace(",", "X").replace(".", ",").replace("X", ".")


_MESES_ES = [
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]


def build_plant_html_report(
    plant,
    kpi_dim,
    logo_src: str = "cid:logo",
    power_chart_src: str = "cid:power_chart",
    monthly_chart_src: str = "cid:monthly_chart",
    month_data: list | None = None,
) -> str:
    """
    Reporte individual por planta enfocado en la planta como generador de dinero:
    balance energético del mes, valor económico generado (CREG 174), anticipo del
    recibo de energía y proyección al cierre del mes.
    """
    import calendar

    now = datetime.now()
    now_str = now.strftime("%d/%m/%Y %H:%M")
    plant_name = plant.get("plantName", "Planta Solar")
    capacity = float(plant.get("effectiveCapacity_kWp") or plant.get("capacity") or 0.0)
    address = plant.get("plantAddress") or "—"
    grid_date = str(plant.get("gridConnectionDate") or "—")[:10]

    # ── Supuestos tarifarios (configurables por .env) ─────────────────────────
    cu = float(os.getenv("SOLGER_TARIFA_CU", "964"))            # COP/kWh importado
    comerc = float(os.getenv("SOLGER_COSTO_COMERC", "95"))      # COP/kWh comercialización (C)
    bolsa = float(os.getenv("SOLGER_PRECIO_BOLSA", "280"))      # COP/kWh precio bolsa
    v_exc1 = max(0.0, cu - comerc)

    # ── Datos de HOY ──────────────────────────────────────────────────────────
    day_power = float(kpi_dim.get("day_power", 0) or 0)
    total_power = float(kpi_dim.get("total_power", 0) or 0)
    exp_today = min(float(kpi_dim.get("day_on_grid_energy", 0) or 0), day_power)
    self_today = max(0.0, day_power - exp_today)
    load_today = float(kpi_dim.get("day_use_energy", 0) or 0)
    if load_today <= 0:
        load_today = self_today
    buy_today = max(0.0, load_today - self_today)
    health = kpi_dim.get("real_health_state", 3)

    sl, sc, sb = "Operativa", "#166534", "#DCFCE7"
    if health == 2:
        sl, sc, sb = "Con alarma", "#92400E", "#FEF3C7"
    if health == 1:
        sl, sc, sb = "Sin comunicación", "#991B1B", "#FEE2E2"

    # ── Serie diaria del mes ──────────────────────────────────────────────────
    days = []
    for it in (month_data or []):
        d = it.get("dataItemMap") or {}
        g = max(0.0, float(d.get("inverter_power") or d.get("inverterYield") or d.get("PVYield") or 0))
        e = min(max(0.0, float(d.get("ongrid_power") or 0)), g)
        su = max(0.0, g - e)  # Autoconsumo = Generación − Exportación (balance cerrado)
        b = max(0.0, float(d.get("buyPower") or d.get("buy_power") or 0))
        ts = it.get("collectTime") or 0
        try:
            dt = datetime.fromtimestamp(ts / 1000) if ts else None
        except Exception:
            dt = None
        days.append({"dt": dt, "gen": g, "exp": e, "self": su, "buy": b})

    # Filtrar estrictamente al mes vigente (del día 1 hasta hoy)
    days = [x for x in days if x["gen"] > 0 or x["buy"] > 0]
    current_month_days = [
        x for x in days
        if x["dt"] and x["dt"].year == now.year and x["dt"].month == now.month and x["dt"].date() <= now.date()
    ]
    if current_month_days:
        days = current_month_days
        ref_dt = now
        cutoff_day = now.day
    elif days and float(kpi_dim.get("month_power", 0) or 0) <= 0 and day_power <= 0:
        # Solo para pruebas históricas aisladas sin KPI vigente
        ref_dt = next((x["dt"] for x in reversed(days) if x["dt"]), None) or now
        days = [x for x in days if not x["dt"] or (x["dt"].year == ref_dt.year and x["dt"].month == ref_dt.month)]
        cutoff_day = ref_dt.day
    else:
        # Si no hay filas diarias del mes vigente en BD, no mezclar meses anteriores
        days = []
        ref_dt = now
        cutoff_day = now.day

    n_days = max(len(days), cutoff_day if current_month_days else len(days))
    days_in_month = calendar.monthrange(ref_dt.year, ref_dt.month)[1]
    period_lbl = f"{_MESES_ES[ref_dt.month - 1]} {ref_dt.year}"

    m_gen = sum(x["gen"] for x in days)
    m_exp = sum(x["exp"] for x in days)
    m_self = sum(x["self"] for x in days)
    m_buy = sum(x["buy"] for x in days)
    if len(days) == 0:
        # Sin serie diaria del mes vigente: usar month_power real y distribuir autoconsumo/exportación según proporción de hoy
        m_gen = float(kpi_dim.get("month_power", 0) or day_power or 0.0)
        if day_power > 0:
            exp_ratio = exp_today / day_power
            m_exp = m_gen * exp_ratio
            m_self = max(0.0, m_gen - m_exp)
            m_buy = buy_today * max(1, cutoff_day) if m_gen > day_power else buy_today
        else:
            m_exp, m_self, m_buy = exp_today, max(0.0, m_gen - exp_today), buy_today
        n_days = max(1, cutoff_day)

    m_load = m_self + m_buy
    m_exc1 = min(m_exp, m_buy)
    m_exc2 = max(0.0, m_exp - m_buy)
    m_net = max(0.0, m_buy - m_exc1)

    # ── Valor económico (CREG 174) ────────────────────────────────────────────
    val_self = m_self * cu
    val_exc1 = m_exc1 * v_exc1
    val_exc2 = m_exc2 * bolsa
    val_total = val_self + val_exc1 + val_exc2
    bill_no_solar = m_load * cu
    bill_est = m_buy * cu - val_exc1 - val_exc2

    # ── Proyección al cierre del mes ──────────────────────────────────────────
    f_proj = days_in_month / n_days if n_days > 0 else 1.0
    p_gen, p_self, p_exp, p_buy = m_gen * f_proj, m_self * f_proj, m_exp * f_proj, m_buy * f_proj
    p_load = p_self + p_buy
    p_exc1 = min(p_exp, p_buy)
    p_exc2 = max(0.0, p_exp - p_buy)
    p_val_total = p_self * cu + p_exc1 * v_exc1 + p_exc2 * bolsa
    p_bill_est = p_buy * cu - p_exc1 * v_exc1 - p_exc2 * bolsa
    p_bill_no_solar = p_load * cu

    # ── Desempeño técnico ─────────────────────────────────────────────────────
    avg_day = m_gen / n_days if n_days else 0.0
    yield_sp = (avg_day / capacity) if capacity > 0 else None
    expected_day = capacity * HSP_REF * EFF if capacity > 0 else 0.0
    perf_pct = (avg_day / expected_day * 100) if expected_day > 0 else None
    self_cov = (m_self / m_load * 100) if m_load > 0 else 0.0
    self_rate = (m_self / m_gen * 100) if m_gen > 0 else 0.0
    exp_rate = 100 - self_rate if m_gen > 0 else 0.0
    best = max(days, key=lambda x: x["gen"]) if days else None
    worst = min((x for x in days if x["dt"] and x["dt"].date() != now.date()), key=lambda x: x["gen"], default=None) if days else None
    co2 = round(total_power * 0.000220, 2)

    perf_color = C_GREEN if (perf_pct or 0) >= 85 else (C_GOLD if (perf_pct or 0) >= 65 else C_RED)
    perf_txt = (
        "Rinde dentro de lo esperado" if (perf_pct or 0) >= 85
        else ("Rendimiento por debajo de lo esperado: revisar suciedad o sombras" if (perf_pct or 0) >= 65
              else "Bajo rendimiento: requiere revisión técnica")
    )

    # ── Lectura rápida (insights automáticos) ─────────────────────────────────
    insights = []
    insights.append(
        f"En lo corrido del mes la planta ha generado <b>{_fmt_kwh(m_gen)}</b>, equivalentes a "
        f"<b>{_fmt_cop(val_total)}</b> de valor para el cliente."
    )
    insights.append(
        f"El sol cubre el <b>{self_cov:.0f}%</b> del consumo de la instalación; "
        f"el <b>{exp_rate:.0f}%</b> de la generación se exporta a la red."
    )
    if m_exc2 > 0:
        insights.append(
            f"Hay <b>{_fmt_kwh(m_exc2)}</b> de excedentes Tipo 2 (por encima de lo importado), "
            f"que se liquidan a precio de bolsa (~{_fmt_cop(bolsa)}/kWh): conviene revisar si se puede aumentar el autoconsumo."
        )
    if p_bill_est <= 0:
        insights.append(
            f"Con esta tendencia el recibo de energía cerraría con <b>saldo a favor de ~{_fmt_cop(-p_bill_est)}</b>."
        )
    else:
        insights.append(
            f"Con esta tendencia el componente de energía del recibo cerraría en <b>~{_fmt_cop(p_bill_est)}</b> "
            f"frente a <b>{_fmt_cop(p_bill_no_solar)}</b> sin sistema solar."
        )
    if perf_pct is not None:
        insights.append(f"Desempeño: <b style='color:{perf_color};'>{perf_pct:.0f}%</b> de lo esperado — {perf_txt}.")
    insights_html = "".join(
        f"<li style='margin:0 0 7px 0;line-height:1.5;'>{t}</li>" for t in insights
    )

    # ── Barras de balance (generación y consumo) ──────────────────────────────
    def _bar(parts):
        tot = sum(v for v, _, _ in parts) or 1.0
        segs = "".join(
            f"<td style='width:{max(0.5, v / tot * 100):.1f}%;background:{c};height:16px;padding:0;' title='{lbl}'></td>"
            for v, c, lbl in parts if v > 0
        )
        empty_seg = "<td style='background:#E2E8F0;height:16px;'></td>"
        return (
            "<table width='100%' cellpadding='0' cellspacing='0' "
            "style='border-collapse:collapse;border-radius:8px;overflow:hidden;table-layout:fixed;'>"
            f"<tr>{segs or empty_seg}</tr></table>"
        )

    gen_bar = _bar([(m_self, C_GREEN, "Autoconsumo"), (m_exp, C_TEAL, "Exportado")])
    load_bar = _bar([(m_self, C_GREEN, "Solar"), (m_buy, C_RED, "Red")])

    # ── Barras diarias HTML ───────────────────────────────────────────────────
    daily_html = ""
    if days:
        max_v = max(max(x["gen"], x["buy"]) for x in days) or 1.0
        cols = ""
        for x in days:
            hs = x["self"] / max_v * 110
            he = x["exp"] / max_v * 110
            hb = x["buy"] / max_v * 110
            lbl = x["dt"].strftime("%d") if x["dt"] else ""
            cols += (
                "<td style='vertical-align:bottom;text-align:center;padding:0 1px;'>"
                "<div style='display:inline-block;vertical-align:bottom;width:45%;'>"
                f"<div style='height:{he:.0f}px;background:{C_TEAL};border-radius:2px 2px 0 0;'></div>"
                f"<div style='height:{hs:.0f}px;background:{C_GREEN};'></div></div>"
                f"<div style='display:inline-block;vertical-align:bottom;width:35%;margin-left:1px;'>"
                f"<div style='height:{hb:.0f}px;background:{C_RED};opacity:0.75;border-radius:2px 2px 0 0;'></div></div>"
                f"<div style='font-size:8.5px;color:{C_DIM};margin-top:3px;'>{lbl}</div></td>"
            )
        daily_html = (
            "<table width='100%' cellpadding='0' cellspacing='0' style='table-layout:fixed;height:130px;'>"
            f"<tr>{cols}</tr></table>"
            f"<div style='font-size:10px;color:{C_MUTED};margin-top:6px;'>"
            f"<span style='color:{C_GREEN};'>■</span> Autoconsumo &nbsp; "
            f"<span style='color:{C_TEAL};'>■</span> Exportado &nbsp; "
            f"<span style='color:{C_RED};'>■</span> Importado de red</div>"
        )
    else:
        daily_html = f"<div style='font-size:12px;color:{C_DIM};padding:12px 0;'>Sin serie diaria disponible para este mes.</div>"

    def _row(label, a, b, color=C_DARK, bold=False, note=""):
        w = "800" if bold else "600"
        bg = "background:#F8FAFC;" if bold else ""
        note_html = f"<div style='font-size:10px;color:{C_DIM};font-weight:500;'>{note}</div>" if note else ""
        return (
            f"<tr style='border-bottom:1px solid #EEF2F6;{bg}'>"
            f"<td style='padding:9px 12px;font-size:12px;color:{C_DARK};font-weight:{w};'>{label}{note_html}</td>"
            f"<td style='padding:9px 12px;text-align:right;font-size:12.5px;font-weight:{w};color:{color};white-space:nowrap;'>{a}</td>"
            f"<td style='padding:9px 12px;text-align:right;font-size:12.5px;font-weight:{w};color:{color};white-space:nowrap;'>{b}</td>"
            "</tr>"
        )

    bill_lbl_now = _fmt_cop(bill_est) if bill_est > 0 else f"Saldo a favor {_fmt_cop(-bill_est)}"
    bill_lbl_proj = _fmt_cop(p_bill_est) if p_bill_est > 0 else f"Saldo a favor {_fmt_cop(-p_bill_est)}"

    receipt_rows = (
        _row("Consumo total de la instalación", _fmt_kwh(m_load), _fmt_kwh(p_load))
        + _row("Cubierto por el sol (autoconsumo)", _fmt_kwh(m_self), _fmt_kwh(p_self), C_GREEN)
        + _row("Energía importada de la red", _fmt_kwh(m_buy), _fmt_kwh(p_buy), C_RED,
               note=f"Se factura a CU ≈ {_fmt_cop(cu)}/kWh")
        + _row("Excedentes Tipo 1 (permuta)", _fmt_kwh(m_exc1), _fmt_kwh(p_exc1), "#3D8A1F",
               note=f"Se descuentan a CU − C ≈ {_fmt_cop(v_exc1)}/kWh")
        + _row("Excedentes Tipo 2 (venta)", _fmt_kwh(m_exc2), _fmt_kwh(p_exc2), "#1A8A92",
               note=f"Se pagan a precio bolsa ≈ {_fmt_cop(bolsa)}/kWh")
        + _row("Neto a pagar a la red (kWh)", _fmt_kwh(m_net), _fmt_kwh(max(0.0, p_buy - p_exc1)), C_DARK)
        + _row("Recibo sin sistema solar", _fmt_cop(bill_no_solar), _fmt_cop(p_bill_no_solar), C_MUTED)
        + _row("Recibo estimado con solar (energía)", bill_lbl_now, bill_lbl_proj,
               C_RED if p_bill_est > 0 else "#3D8A1F", bold=True)
        + _row("Ahorro / valor generado", _fmt_cop(val_total), _fmt_cop(p_val_total), "#3D8A1F", bold=True)
    )

    perf_rows = [
        ("Generación promedio diaria", _fmt_kwh(avg_day)),
        ("Rendimiento específico", f"{yield_sp:.2f} kWh/kWp·día" if yield_sp is not None else "—"),
        ("Desempeño vs. esperado", f"{perf_pct:.0f}%" if perf_pct is not None else "—"),
        ("Mejor día del mes", f"{best['dt'].strftime('%d/%m') if best and best['dt'] else '—'} · {_fmt_kwh(best['gen']) if best else '—'}"),
        ("Día más bajo (cerrado)", f"{worst['dt'].strftime('%d/%m') if worst and worst['dt'] else '—'} · {_fmt_kwh(worst['gen']) if worst else '—'}"),
        ("Generación hoy", _fmt_kwh(day_power)),
    ]
    perf_html = "".join(
        f"<td style='width:33%;padding:6px;vertical-align:top;'>"
        f"<div style='background:#FFFFFF;border:1px solid {C_BORDER};border-radius:10px;padding:10px 12px;'>"
        f"<div style='font-size:9.5px;color:{C_MUTED};font-weight:700;text-transform:uppercase;letter-spacing:0.04em;'>{lbl}</div>"
        f"<div style='font-size:14px;font-weight:800;color:{C_DARK};margin-top:4px;'>{val}</div></div></td>"
        + ("</tr><tr>" if i == 2 else "")
        for i, (lbl, val) in enumerate(perf_rows)
    )

    hero = [
        (f"Valor acumulado ({n_days} d)", _fmt_cop(val_total), f"{_fmt_kwh(m_gen)} · mes vigente", C_GREEN),
        (f"Proyección {period_lbl}", _fmt_cop(p_val_total), f"≈ {_fmt_kwh(p_gen)} estimados", C_TEAL),
        ("Recibo de energía estimado", bill_lbl_proj, f"vs. {_fmt_cop(p_bill_no_solar)} sin solar",
         C_RED if p_bill_est > 0 else C_GREEN),
    ]
    hero_html = "".join(
        f"<td style='width:33.3%;padding:6px;vertical-align:top;'>"
        f"<div style='background:#FFFFFF;border:1px solid {C_BORDER};border-top:3px solid {clr};border-radius:12px;padding:14px;'>"
        f"<div style='font-size:9.5px;color:{C_MUTED};font-weight:700;text-transform:uppercase;letter-spacing:0.05em;'>{lbl}</div>"
        f"<div style='font-size:20px;font-weight:800;color:{C_DARK};margin-top:6px;letter-spacing:-0.02em;'>{val}</div>"
        f"<div style='font-size:10.5px;color:{C_MUTED};margin-top:3px;'>{sub}</div></div></td>"
        for lbl, val, sub, clr in hero
    )

    section = (
        "font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:0.06em;"
        f"color:{C_MUTED};margin:0 0 10px 0;"
    )

    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Reporte — {plant_name}</title></head>
<body style="font-family:'Segoe UI',Roboto,Arial,sans-serif;background:{C_BG};color:{C_DARK};margin:0;padding:20px;">
<div style="max-width:720px;margin:0 auto;background:#FFFFFF;border-radius:16px;border:1px solid rgba(15,23,42,0.08);box-shadow:0 6px 24px rgba(15,23,42,0.06);overflow:hidden;">

  <!-- Encabezado -->
  <div style="background:linear-gradient(135deg,{C_DARK} 0%,#1E3A5F 70%);padding:0;">
    <div style="height:4px;background:linear-gradient(90deg,{C_GOLD},{C_GREEN},{C_TEAL});"></div>
    <table width="100%" cellpadding="0" cellspacing="0"><tr>
      <td style="padding:20px 24px;">
        <div style="font-size:11px;color:{C_DIM};text-transform:uppercase;letter-spacing:0.1em;font-weight:700;">Reporte Diario · Mes vigente: {period_lbl}</div>
        <div style="font-size:22px;font-weight:800;color:#FFFFFF;margin-top:4px;letter-spacing:-0.02em;">{plant_name}</div>
        <div style="font-size:11.5px;color:{C_DIM};margin-top:4px;">{capacity:.1f} kWp · Días 1 al {cutoff_day} de {days_in_month} · Corte {now_str}</div>
        <span style="display:inline-block;margin-top:8px;padding:3px 10px;border-radius:20px;font-size:11px;font-weight:700;color:{sc};background:{sb};">{sl}</span>
      </td>
      <td style="padding:20px 24px;text-align:right;vertical-align:top;">
        <img src="{logo_src or '/logo.png'}" onerror="this.onerror=null;this.src='/logo.png';" alt="SOLGER"
             style="height:28px;width:auto;background:rgba(255,255,255,0.92);padding:4px 10px;border-radius:6px;" />
      </td>
    </tr></table>
  </div>

  <!-- Hero económico -->
  <div style="padding:16px 18px 6px;background:#FAFBFC;border-bottom:1px solid #EEF2F6;">
    <table width="100%" cellpadding="0" cellspacing="0"><tr>{hero_html}</tr></table>
  </div>

  <!-- Lectura rápida -->
  <div style="padding:18px 24px 6px;">
    <div style="{section}">Lectura rápida</div>
    <ul style="margin:0;padding-left:18px;font-size:12.5px;color:{C_DARK};">{insights_html}</ul>
  </div>

  <!-- Balance de energía -->
  <div style="padding:16px 24px 4px;">
    <div style="{section}">Balance de energía del mes</div>
    <table width="100%" cellpadding="0" cellspacing="0" style="font-size:11.5px;color:{C_MUTED};">
      <tr><td style="padding-bottom:4px;"><b style="color:{C_DARK};">¿A dónde va la energía generada?</b> · {_fmt_kwh(m_gen)}</td>
          <td style="text-align:right;padding-bottom:4px;">Autoconsumo {self_rate:.0f}% · Exportado {exp_rate:.0f}%</td></tr>
      <tr><td colspan="2" style="padding-bottom:14px;">{gen_bar}</td></tr>
      <tr><td style="padding-bottom:4px;"><b style="color:{C_DARK};">¿De dónde viene el consumo?</b> · {_fmt_kwh(m_load)}</td>
          <td style="text-align:right;padding-bottom:4px;">Solar {self_cov:.0f}% · Red {100 - self_cov if m_load > 0 else 0:.0f}%</td></tr>
      <tr><td colspan="2">{load_bar}</td></tr>
    </table>
  </div>

  <!-- Anticipo del recibo -->
  <div style="padding:18px 24px 4px;">
    <div style="{section}">Anticipo del recibo de energía (CREG 174)</div>
    <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;border:1px solid #EEF2F6;border-radius:10px;overflow:hidden;">
      <tr style="background:{C_DARK};">
        <th style="padding:9px 12px;text-align:left;font-size:10.5px;color:#FFFFFF;font-weight:700;">Concepto</th>
        <th style="padding:9px 12px;text-align:right;font-size:10.5px;color:#FFFFFF;font-weight:700;">Acumulado al día {cutoff_day}</th>
        <th style="padding:9px 12px;text-align:right;font-size:10.5px;color:#FFFFFF;font-weight:700;">Proyección cierre ({days_in_month} d)</th>
      </tr>
      {receipt_rows}
    </table>
    <div style="font-size:10px;color:{C_DIM};margin-top:6px;line-height:1.45;">
      Estimación del componente de energía; no incluye contribuciones, alumbrado, impuestos ni cargos fijos del operador.
      La proyección extrapola el promedio diario a los {days_in_month} días del mes.
    </div>
  </div>

  <!-- Día a día -->
  <div style="padding:18px 24px 4px;">
    <div style="{section}">Día a día del mes</div>
    {daily_html}
  </div>

  <!-- Desempeño -->
  <div style="padding:18px 18px 4px;">
    <div style="{section};padding-left:6px;">Desempeño técnico</div>
    <table width="100%" cellpadding="0" cellspacing="0"><tr>{perf_html}</tr></table>
  </div>

  <!-- Curva de hoy -->
  <div style="padding:16px 24px 6px;">
    <div style="{section}">Curva de potencia de hoy</div>
    <img src="{power_chart_src}" style="width:100%;border-radius:8px;border:1px solid #EEF2F6;" alt="Potencia horaria de hoy" />
    <div style="font-size:11px;color:{C_MUTED};margin-top:6px;">
      Hoy: generación <b>{_fmt_kwh(day_power)}</b> · autoconsumo <b style="color:#3D8A1F;">{_fmt_kwh(self_today)}</b> ·
      exportado <b style="color:#1A8A92;">{_fmt_kwh(exp_today)}</b> · importado <b style="color:#DC2626;">{_fmt_kwh(buy_today)}</b>
    </div>
  </div>

  <!-- Activo -->
  <div style="padding:16px 24px 18px;">
    <div style="{section}">Información del activo</div>
    <table width="100%" cellpadding="0" cellspacing="0" style="font-size:11.5px;color:{C_DARK};">
      <tr>
        <td style="padding:4px 0;color:{C_MUTED};width:30%;">Capacidad</td><td style="padding:4px 0;font-weight:600;">{capacity:.2f} kWp</td>
        <td style="padding:4px 0;color:{C_MUTED};width:22%;">Conexión</td><td style="padding:4px 0;font-weight:600;">{grid_date}</td>
      </tr>
      <tr>
        <td style="padding:4px 0;color:{C_MUTED};">Dirección</td><td style="padding:4px 0;font-weight:600;">{address}</td>
        <td style="padding:4px 0;color:{C_MUTED};">CO₂ evitado</td><td style="padding:4px 0;font-weight:600;">{co2:.1f} t</td>
      </tr>
    </table>
  </div>

  <div style="padding:14px;text-align:center;font-size:10.5px;color:{C_DIM};border-top:1px solid #EEF2F6;background:#FAFBFC;">
    SOLGER Gestión Solar · Tarifas de referencia: CU {_fmt_cop(cu)}/kWh · C {_fmt_cop(comerc)}/kWh · Bolsa {_fmt_cop(bolsa)}/kWh
  </div>
</div></body></html>"""


# ─── Telegram ─────────────────────────────────────────────────────────────────
def send_telegram_notification(
    text: str,
    chart_paths: list[str] | None = None,
    html_report_path: str | None = None,
    caption_title: str = "Reporte Ejecutivo SOLGER",
) -> tuple[bool, str]:
    load_dotenv(override=True)
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN)
    chat_id = os.getenv("TELEGRAM_CHAT_ID", TELEGRAM_CHAT_ID)
    if not bot_token or not chat_id:
        return False, "TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID no configurado en .env"
    try:
        base_tg = f"https://api.telegram.org/bot{bot_token}"
        r = requests.post(
            f"{base_tg}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=15,
        )
        if r.status_code != 200:
            return False, f"Telegram HTTP {r.status_code}: {r.text[:140]}"

        # Enviar gráficos PNG adjuntos si existen
        for cp in (chart_paths or []):
            raw_img = _safe_read_bytes(cp) if cp else None
            if raw_img:
                try:
                    requests.post(
                        f"{base_tg}/sendPhoto",
                        data={"chat_id": chat_id},
                        files={"photo": (os.path.basename(cp), raw_img, "image/png")},
                        timeout=20,
                    )
                except Exception:
                    pass

        # Enviar el archivo HTML completo del reporte adjunto para abrirlo desde Telegram
        raw_doc = _safe_read_bytes(html_report_path) if html_report_path else None
        if raw_doc:
            try:
                requests.post(
                    f"{base_tg}/sendDocument",
                    data={"chat_id": chat_id, "caption": f"📄 {caption_title} (HTML interactivo con gráficos)"},
                    files={"document": (os.path.basename(html_report_path), raw_doc, "text/html")},
                    timeout=25,
                )
            except Exception:
                pass

        return True, f"Reporte y gráficos enviados a Telegram (chat {chat_id})"
    except Exception as e:
        return False, str(e)


# ─── Email: reporte individual de planta ─────────────────────────────────────
def send_email_plant_report(html_content, plant_name, power_path, month_path, to_email: str | None = None) -> tuple[bool, str]:
    load_dotenv(override=True)
    smtp_user = os.getenv("SMTP_USER", SMTP_USER)
    smtp_pass = os.getenv("SMTP_PASS", SMTP_PASS)
    dest_email = to_email or os.getenv("EMAIL_TO", EMAIL_TO)
    if not smtp_user or not smtp_pass or not dest_email:
        msg_err = f"[Email - {plant_name}] SMTP_PASS no configurado en .env"
        print(msg_err)
        return False, msg_err
    msg = MIMEMultipart("related")
    msg["Subject"] = f"SOLGER — Reporte Operativo: {plant_name}"
    msg["From"] = smtp_user
    msg["To"] = dest_email
    alt = MIMEMultipart("alternative")
    msg.attach(alt)
    alt.attach(MIMEText(html_content, "html"))
    logo_path = get_logo_path()
    for path, cid in [(logo_path, "logo"), (power_path, "power_chart"), (month_path, "monthly_chart")]:
        if path and os.path.exists(path):
            with open(path, "rb") as f:
                img = MIMEImage(f.read())
                img.add_header("Content-ID", f"<{cid}>")
                img.add_header("Content-Disposition", "inline", filename=os.path.basename(path))
                msg.attach(img)
    try:
        srv = smtplib.SMTP(SMTP_HOST, SMTP_PORT)
        srv.starttls()
        srv.login(smtp_user, smtp_pass)
        srv.sendmail(smtp_user, [e.strip() for e in dest_email.split(",") if e.strip()], msg.as_string())
        srv.quit()
        print(f"  [OK] [Email] {plant_name} enviado correctamente a {dest_email}.")
        return True, f"Enviado a {dest_email}"
    except Exception as e:
        print(f"  [ERROR] [Email] {plant_name}: {e}")
        return False, str(e)


# ─── Email: reporte ejecutivo del portafolio ─────────────────────────────────
def send_executive_email(html_content, portfolio_chart_path=None, hsp_chart_path=None, to_email: str | None = None) -> tuple[bool, str]:
    """Envía el reporte ejecutivo al gerente con gráficos embedded (CID)."""
    load_dotenv(override=True)
    smtp_user = os.getenv("SMTP_USER", SMTP_USER)
    smtp_pass = os.getenv("SMTP_PASS", SMTP_PASS)
    dest_email = to_email or os.getenv("EMAIL_TO", EMAIL_TO)
    if not smtp_user or not smtp_pass or not dest_email:
        msg_err = "SMTP_PASS no configurado en .env (requiere Contraseña de Aplicación de Google)"
        print(f"[Email Ejecutivo] {msg_err}")
        return False, msg_err
    now_str = datetime.now().strftime('%d/%m/%Y')
    msg = MIMEMultipart("related")
    msg["Subject"] = f"SOLGER — Reporte Ejecutivo de Cierre | {now_str}"
    msg["From"] = smtp_user
    msg["To"] = dest_email
    alt = MIMEMultipart("alternative")
    msg.attach(alt)
    alt.attach(MIMEText(html_content, "html"))
    logo_path = get_logo_path()
    for path, cid in [
        (logo_path,             "logo"),
        (portfolio_chart_path,  "portfolio_chart"),
        (hsp_chart_path,        "hsp_chart"),
    ]:
        if path and os.path.exists(path):
            with open(path, "rb") as f:
                img = MIMEImage(f.read())
                img.add_header("Content-ID", f"<{cid}>")
                img.add_header("Content-Disposition", "inline", filename=os.path.basename(path))
                msg.attach(img)
    try:
        srv = smtplib.SMTP(SMTP_HOST, SMTP_PORT)
        srv.starttls()
        srv.login(smtp_user, smtp_pass)
        srv.sendmail(smtp_user, [e.strip() for e in dest_email.split(",") if e.strip()], msg.as_string())
        srv.quit()
        print(f"  [OK] [Email Ejecutivo] Reporte enviado a {dest_email} correctamente.")
        return True, f"Enviado a {dest_email}"
    except Exception as e:
        print(f"  [ERROR] [Email Ejecutivo] Error: {e}")
        return False, str(e)


# Alias para compatibilidad
def send_email_report(html_content):
    return send_executive_email(html_content)


def run_report_pipeline(
    data: dict | None = None,
    alarms_data: dict | None = None,
    series_fetcher=None,
    send_email: bool = False,
    send_telegram: bool = False,
    target_email: str | None = None,
    only_plant_code: str | None = None,
) -> dict:
    """
    Ejecuta el pipeline completo de generación de reportes (Ejecutivo + Plantas)
    y opcionalmente los envía por correo y/o Telegram.
    Puede ser invocado desde FastAPI (`backend/main.py`) o por CLI.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    processed_dir = os.path.join(base_dir, "data", "processed")
    plants_dir = os.path.join(processed_dir, "plants")
    try:
        os.makedirs(processed_dir, exist_ok=True)
        os.makedirs(plants_dir, exist_ok=True)
    except Exception:
        pass

    if data is None:
        data = fetch_data_from_proxy()
    if alarms_data is None:
        alarms_data = fetch_alerts_from_proxy()
    if series_fetcher is None:
        series_fetcher = fetch_series_from_proxy

    portfolio_chart_path = os.path.join(processed_dir, "portfolio_chart.png")
    hsp_chart_path = os.path.join(processed_dir, "hsp_chart.png")
    logo_path = get_logo_path()
    kpi_map = {}

    if data:
        kpi_map = {
            (k.get("plantCode") or k.get("stationCode")): k.get("dataItemMap", {})
            for k in data.get("kpis", [])
        }
        plants_chart_data = []
        for p in data.get("plants", []):
            dim = kpi_map.get(p.get("plantCode"), {})
            cap = float(p.get("effectiveCapacity_kWp") or p.get("capacity") or 0)
            day_p = float(dim.get("day_power") or 0)
            health = dim.get("real_health_state", 0)
            exp = cap * HSP_REF * EFF if cap > 0 else 0
            pr = (day_p / exp * 100) if (exp > 0) else None
            hsp_r = (day_p / (cap * EFF)) if (cap > 0 and day_p > 0) else None
            plants_chart_data.append({
                "name": p.get("plantName", ""),
                "day_power": day_p,
                "capacity": cap,
                "health": health,
                "pr": pr,
                "hsp_real": hsp_r,
                "expected": exp,
            })

        sorted_data = sorted(plants_chart_data, key=lambda x: -x["day_power"])
        generate_portfolio_chart(sorted_data, portfolio_chart_path)
        generate_hsp_chart(plants_chart_data, hsp_chart_path)

    logo_b64 = get_base64_image(logo_path)
    port_b64 = get_base64_image(portfolio_chart_path)
    hsp_b64 = get_base64_image(hsp_chart_path)

    html_exec_file = build_executive_html_report(
        data,
        alarms_data,
        logo_src=logo_b64 or "cid:logo",
        portfolio_chart_src=port_b64 or "cid:portfolio_chart",
        hsp_chart_src=hsp_b64 or "cid:hsp_chart",
    )
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    exec_path = os.path.join(processed_dir, f"reporte_ejecutivo_{ts}.html")
    latest_exec_path = os.path.join(processed_dir, "reporte_ejecutivo_latest.html")
    _safe_write_text(exec_path, html_exec_file)
    _safe_write_text(latest_exec_path, html_exec_file)

    html_exec_email = build_executive_html_report(
        data,
        alarms_data,
        logo_src="cid:logo",
        portfolio_chart_src="cid:portfolio_chart",
        hsp_chart_src="cid:hsp_chart",
    )

    generated_plants = []
    plant_email_results = []
    if data and data.get("plants"):
        for p in data["plants"]:
            pcode = p.get("plantCode")
            if only_plant_code and pcode != only_plant_code:
                continue
            dim = kpi_map.get(pcode, {})
            safe = get_safe_filename(p.get("plantName", pcode or "planta"))
            day_s, month_s = series_fetcher(pcode)
            pwr_p = os.path.join(plants_dir, f"{safe}_power.png")
            mon_p = os.path.join(plants_dir, f"{safe}_monthly.png")
            generate_power_chart(day_s, pwr_p, month_data=month_s)
            generate_monthly_chart(month_s, mon_p)

            pwr_b64 = get_base64_image(pwr_p)
            mon_b64 = get_base64_image(mon_p)

            p_html_file = build_plant_html_report(
                p,
                dim,
                logo_src=logo_b64 or "cid:logo",
                power_chart_src=pwr_b64 or "cid:power_chart",
                monthly_chart_src=mon_b64 or "cid:monthly_chart",
                month_data=month_s,
            )
            plant_file_path = os.path.join(plants_dir, f"{safe}.html")
            _safe_write_text(plant_file_path, p_html_file)
            generated_plants.append({
                "plantCode": pcode,
                "plantName": p.get("plantName", pcode),
                "safeName": safe,
                "filePath": plant_file_path,
            })

            if send_email and only_plant_code == pcode:
                p_html_email = build_plant_html_report(
                    p,
                    dim,
                    logo_src="cid:logo",
                    power_chart_src="cid:power_chart",
                    monthly_chart_src="cid:monthly_chart",
                )
                ok_p, msg_p = send_email_plant_report(p_html_email, p.get("plantName"), pwr_p, mon_p, to_email=target_email)
                plant_email_results.append({"plant": p.get("plantName"), "ok": ok_p, "detail": msg_p})

    email_ok, email_msg = False, "No solicitado"
    if send_email and not only_plant_code:
        email_ok, email_msg = send_executive_email(
            html_exec_email,
            portfolio_chart_path,
            hsp_chart_path,
            to_email=target_email,
        )
    elif send_email and only_plant_code and plant_email_results:
        email_ok = plant_email_results[0]["ok"]
        email_msg = plant_email_results[0]["detail"]

    tg_ok, tg_msg = False, "No solicitado"
    if send_telegram:
        smry = (data or {}).get("summary", {})
        n_tot = (alarms_data or {}).get("total", 0)
        n_rev = sum(
            1 for a in (alarms_data or {}).get("alarms", [])
            if classify_alarm(a.get("alarmName", ""), a.get("alarmCause", "")) == "REVISAR"
        )
        avg_h = sum(
            float(kpi_map.get(p.get("plantCode"), {}).get("day_power") or 0)
            / (float(p.get("effectiveCapacity_kWp") or p.get("capacity") or 1) * EFF)
            for p in (data or {}).get("plants", [])
            if float(p.get("effectiveCapacity_kWp") or p.get("capacity") or 0) > 0
            and float(kpi_map.get(p.get("plantCode"), {}).get("day_power") or 0) > 0
        )
        n_hsp = sum(
            1 for p in (data or {}).get("plants", [])
            if float(p.get("effectiveCapacity_kWp") or p.get("capacity") or 0) > 0
            and float(kpi_map.get(p.get("plantCode"), {}).get("day_power") or 0) > 0
        )
        hsp_t = f"{avg_h / n_hsp:.1f} h/día" if n_hsp > 0 else "N/D"
        if only_plant_code and generated_plants:
            gp = generated_plants[0]
            p_dim = kpi_map.get(only_plant_code, {})
            day_p = float(p_dim.get("day_power") or 0)
            mon_p = float(p_dim.get("month_power") or 0)
            telegram_text = (
                f"<b>☀️ SOLGER — Reporte Individual de Planta</b>\n\n"
                f"🏭 <b>Planta:</b> {gp['plantName']}\n"
                f"⚡ <b>Generación Hoy:</b> {day_p:.1f} kWh\n"
                f"📅 <b>Generación Mes:</b> {mon_p:.1f} kWh\n\n"
                f"<i>Adjunto curvas horarias/mensuales y reporte HTML completo.</i>"
            )
            safe_n = gp["safeName"]
            tg_ok, tg_msg = send_telegram_notification(
                telegram_text,
                chart_paths=[
                    os.path.join(plants_dir, f"{safe_n}_power.png"),
                    os.path.join(plants_dir, f"{safe_n}_monthly.png"),
                ],
                html_report_path=gp["filePath"],
                caption_title=f"Reporte Operativo — {gp['plantName']}",
            )
        else:
            telegram_text = (
                f"<b>☀️ SOLGER — Cierre Operativo Diario</b>\n\n"
                f"⚡ <b>Generación Hoy:</b> {smry.get('totalEnergyToday_kWh', 0):.1f} kWh\n"
                f"🔆 <b>HSP Real Prom.:</b> {hsp_t}\n"
                f"🏭 <b>Plantas Activas:</b> {smry.get('activePlants', 0)}/{smry.get('totalPlants', 0)}\n"
                f"🌱 <b>CO₂ Evitado:</b> {smry.get('co2Avoided_ton', 0):.2f} t acumuladas\n"
                f"🔴 <b>Alarmas:</b> {n_rev} operativas a revisar / {n_tot} total\n\n"
                f"<i>Adjunto comparativo del portafolio, HSP real y Reporte Ejecutivo HTML completo.</i>"
            )
            tg_ok, tg_msg = send_telegram_notification(
                telegram_text,
                chart_paths=[portfolio_chart_path, hsp_chart_path],
                html_report_path=exec_path,
                caption_title="Reporte Ejecutivo de Cierre — SOLGER",
            )

    return {
        "success": True,
        "generatedAt": datetime.now().isoformat(),
        "executivePath": exec_path,
        "latestExecutivePath": latest_exec_path,
        "plantsGenerated": len(generated_plants),
        "plants": generated_plants,
        "email": {"sent": email_ok, "detail": email_msg},
        "telegram": {"sent": tg_ok, "detail": tg_msg},
    }


# ══════════════════════════════════════════════════════════════════════════════
#  PUNTO DE ENTRADA
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("=" * 62)
    print("  SOLGER — Generador de Reporte Ejecutivo de Cierre (Telegram)")
    print("=" * 62)
    res = run_report_pipeline(send_email=False, send_telegram=True)
    print(f"  [OK] Ejecutivo: {res['executivePath']}")
    print(f"  [OK] Plantas generadas: {res['plantsGenerated']}")
    print(f"  [Telegram]: {res['telegram']['detail']}")
    print("=" * 62)
