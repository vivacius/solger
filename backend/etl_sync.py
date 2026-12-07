"""
Sincronizador ETL Continuo + Alertas Inmediatas por Cambio de Estado en Horas Solares.
Diseñado para ejecutarse cada 2 horas vía GitHub Actions o cron de servidor:
  1. Sincroniza el catálogo de plantas y sus KPIs actuales en `solger.kpi_diario`.
  2. Consulta la irradiancia satelital real (Open-Meteo Solar Radiation API) por planta.
  3. Ejecuta el motor estadístico de anomalías (4 capas) y persiste en `solger.anomalia_estadistica`.
  4. Si detecta una planta `Offline (1)` o `En Alarma (2)` en plena ventana solar (07:00–17:00 COT),
     despacha una alerta inmediata a Telegram con el impacto económico estimado en COP/hora.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta
import requests
from dotenv import load_dotenv

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

load_dotenv(override=True)

from fusionsolar import BOGOTA_TZ, fusion_client  # noqa: E402
import supabase_store  # noqa: E402
import satellite_irradiance  # noqa: E402
import kpi as kpi_domain  # noqa: E402
import main as backend_main  # noqa: E402


def run_hourly_etl_and_alerts() -> dict:
    now_cot = datetime.now(BOGOTA_TZ)
    print(f"[ETL SOLGER] Iniciando sincronización — {now_cot.strftime('%Y-%m-%d %H:%M:%S COT')}")
    if not supabase_store.is_configured():
        raise RuntimeError(
            "Supabase no está configurado (faltan VITE_SUPABASE_URL / VITE_SUPABASE_SERVICE_ROLE_KEY)."
        )

    summary_resp = backend_main.get_portfolio_summary(force=True)
    try:
        backend_main.get_alerts(force=True)
    except Exception as exc:
        print(f"[ETL SOLGER] Aviso actualizando alertas en Supabase: {exc}")
    anom_resp = backend_main.get_portfolio_anomalies()

    plants = summary_resp.get("plants", [])
    kpis = summary_resp.get("kpis", [])
    kpi_map = {
        (k.get("plantCode") or k.get("stationCode")): k.get("dataItemMap", {})
        for k in kpis
    }

    # 1. Persistir el dato de HOY (day_power) de las 17 plantas en solger.kpi_diario en 1 sola tanda
    today_ms = int(now_cot.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    for p in plants:
        pcode = p.get("plantCode")
        dim = kpi_map.get(pcode, {})
        day_p = float(dim.get("day_power") or 0.0)
        if pcode and day_p > 0:
            try:
                supabase_store.upsert_monthly_kpi_to_supabase(pcode, [{
                    "collectTime": today_ms,
                    "dataItemMap": {
                        "inverter_power": day_p,
                        "inverterYield": day_p,
                        "PVYield": day_p,
                        "ongrid_power": float(dim.get("day_on_grid_energy") or 0.0),
                        "buyPower": float(dim.get("day_buying_energy") or 0.0),
                        "selfUsePower": float(dim.get("day_use_energy") or 0.0),
                    },
                }])
            except Exception as exc:
                print(f"[ETL SOLGER] Error guardando KPI de hoy para {pcode}: {exc}")

    # 2. Auto-curación gradual de histórico (mes actual y mes anterior): máximo 4 consultas por ciclo para evitar 407
    try:
        import calendar
        prev_dt = (now_cot.replace(day=1) - timedelta(days=1))
        curr_ym = now_cot.strftime("%Y%m")
        prev_ym = prev_dt.strftime("%Y%m")
        prev_days_expected = max(1, calendar.monthrange(prev_dt.year, prev_dt.month)[1] - 2)
        curr_days_expected = max(1, now_cot.day - 1)

        uuid_map = supabase_store._ensure_plant_uuids()
        id_to_code = {v: k for k, v in uuid_map.items()}
        since_str = prev_dt.replace(day=1).strftime("%Y-%m-%d")
        base_url = f"{supabase_store.settings.SUPABASE_URL}/rest/v1"
        r_hist = requests.get(
            f"{base_url}/kpi_diario?fecha=gte.{since_str}&select=planta_id,fecha",
            headers=supabase_store._headers(),
            timeout=12,
        )
        counts_by_ym: dict[tuple[str, str], int] = {}
        if r_hist.status_code == 200:
            for row in r_hist.json():
                pc = id_to_code.get(row.get("planta_id"))
                ym_row = str(row.get("fecha", ""))[:7].replace("-", "")
                if pc and ym_row:
                    counts_by_ym[(pc, ym_row)] = counts_by_ym.get((pc, ym_row), 0) + 1

        # Consultar en LOTE (hasta 100 plantas en 1 sola llamada a getKpiStationDay, según guía Huawei)
        missing_nov = [p["plantCode"] for p in plants if p.get("plantCode") and counts_by_ym.get((p["plantCode"], prev_ym), 0) < prev_days_expected]
        missing_dec = [p["plantCode"] for p in plants if p.get("plantCode") and counts_by_ym.get((p["plantCode"], curr_ym), 0) < curr_days_expected]

        batch_targets = []
        if missing_dec:
            batch_targets.append((curr_ym, missing_dec))
        if missing_nov:
            batch_targets.append((prev_ym, missing_nov))

        if batch_targets:
            time.sleep(6.0)
        for idx, (ym, codes) in enumerate(batch_targets):
            try:
                m_data = fusion_client.get_station_kpi_month(",".join(codes), ym)
                raw_rows = m_data.get("data") or []
                by_station: dict[str, list[dict]] = {}
                for row in raw_rows:
                    sc = row.get("stationCode")
                    if sc:
                        by_station.setdefault(sc, []).append(row)
                for sc, s_rows in by_station.items():
                    supabase_store.upsert_monthly_kpi_to_supabase(sc, s_rows)
                print(f"[ETL SOLGER] Lote histórico {ym}: {len(by_station)} plantas ({len(raw_rows)} filas)")
            except Exception as exc:
                print(f"[ETL SOLGER] Aviso lote histórico {ym}: {exc}")
                if "407" in str(exc):
                    break
            if idx < len(batch_targets) - 1:
                time.sleep(62.0)  # Guía Huawei: esperar >=1 min entre llamadas getKpiStationDay
    except Exception as exc:
        print(f"[ETL SOLGER] Aviso en auto-curación histórica: {exc}")

    # 3. Actualizar resumen de strings PV + cache por planta en Supabase
    try:
        backend_main._PORTFOLIO_STRINGS_CACHE = None
        backend_main.get_portfolio_strings_summary(force=True)
    except Exception as exc:
        print(f"[ETL SOLGER] Aviso actualizando resumen de strings PV: {exc}")

    # Verificar si estamos en ventana solar (07:00 a 17:00 COT) para alertas críticas inmediatas
    is_solar_window = 7 <= now_cot.hour <= 17
    critical_plants = []
    tariff_cop_kwh = 964.13

    for p in plants:
        code = p.get("plantCode")
        name = p.get("plantName", code)
        cap = float(p.get("effectiveCapacity_kWp") or p.get("capacity") or 0.0)
        dim = kpi_map.get(code, {})
        health = int(dim.get("real_health_state") or 3)
        sat = satellite_irradiance.get_satellite_irradiance(p.get("latitude"), p.get("longitude"))
        ghi_w_m2 = float(sat.get("ghi_current_w_m2") or 450.0)

        if health in (1, 2):
            # Pérdida horaria estimada (kW perdidos = kWp * (W/m² / 1000) * PR_base)
            kw_expected_now = cap * (max(ghi_w_m2, 350.0) / 1000.0) * kpi_domain.PR_DESIGN
            loss_cop_per_hour = round(kw_expected_now * tariff_cop_kwh, 0)
            state_label = "OFFLINE (Sin comunicación)" if health == 1 else "ALARMA DE INVERSOR"
            critical_plants.append({
                "name": name,
                "code": code,
                "state": state_label,
                "cap_kwp": cap,
                "loss_cop_h": loss_cop_per_hour,
            })

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    alert_sent = False

    if is_solar_window and critical_plants and bot_token and chat_id:
        total_loss_h = sum(c["loss_cop_h"] for c in critical_plants)
        lines = [
            f"🚨 <b>ALERTA OPERATIVA EN VENTANA SOLAR ({now_cot.strftime('%H:%M COT')})</b>\n",
            f"Se detectaron <b>{len(critical_plants)} planta(s)</b> con novedad técnica durante horas de sol:\n",
        ]
        for cp in critical_plants:
            lines.append(
                f"• <b>{cp['name']}</b> ({cp['cap_kwp']:.1f} kWp) → <code>{cp['state']}</code> "
                f"(~${cp['loss_cop_h']:,.0f} COP/h en riesgo)"
            )
        lines.append(
            f"\n💰 <b>Impacto estimado total:</b> ~${total_loss_h:,.0f} COP/hora mientras dure la indisponibilidad."
        )
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={"chat_id": chat_id, "text": "\n".join(lines), "parse_mode": "HTML"},
                timeout=12,
            )
            alert_sent = r.status_code == 200
        except Exception as exc:
            print(f"[ETL SOLGER] Error enviando alerta a Telegram: {exc}")

    res = {
        "timestamp": now_cot.isoformat(),
        "plantsSynced": len(plants),
        "anomaliesCount": anom_resp.get("anomaliesCount", 0),
        "criticalInSolarWindow": len(critical_plants),
        "telegramAlertSent": alert_sent,
    }
    print(f"[ETL SOLGER] Completado: {res}")
    return res


if __name__ == "__main__":
    run_hourly_etl_and_alerts()

