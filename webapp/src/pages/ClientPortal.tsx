import { useEffect, useMemo, useState } from 'react';
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from 'recharts';
import {
  Zap, Receipt, MessageCircle, LogOut, Smartphone, Leaf,
  Sun, ArrowUpRight, CheckCircle2, AlertTriangle, RefreshCw, ChevronDown,
} from 'lucide-react';
import { api } from '../lib/api';
import { useFetch } from '../hooks/useFetch';
import { useAuth } from '../lib/auth';
import { fmt, fmtEnergy } from '../lib/utils';
import InvoicePage from './InvoicePage';

const CU_DEFAULT = 964;
const COMERC_DEFAULT = 95;
const BOLSA_DEFAULT = 280;

const fmtCOP = (v: number) =>
  '$' + Math.round(v).toLocaleString('es-CO');

/* ── Fondo Atmosférico Arquitectónico OLED (sin partículas genéricas) ─────── */
export function SolarCanvasBackdrop() {
  return (
    <div
      aria-hidden="true"
      style={{
        position: 'fixed',
        inset: 0,
        pointerEvents: 'none',
        zIndex: 0,
        background:
          'radial-gradient(85% 50% at 85% 0%, rgba(45, 212, 191, 0.11) 0%, rgba(13, 21, 36, 0) 60%), radial-gradient(60% 45% at 10% 18%, rgba(245, 185, 20, 0.06) 0%, transparent 55%)',
      }}
    />
  );
}

export default function ClientPortal({ adminPreview = false }: { adminPreview?: boolean }) {
  const { user, logout } = useAuth();
  const [tab, setTab] = useState<'energia' | 'facturas'>('energia');
  const [installPrompt, setInstallPrompt] = useState<any>(null);
  const [isStandalone, setIsStandalone] = useState(false);
  const [showInstallHelp, setShowInstallHelp] = useState(false);
  const [isScrolled, setIsScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setIsScrolled(window.scrollY > 18);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const { data: summaryData, loading: sumLoading, refresh: refetchSummary } = useFetch(api.getSummary, []);
  const allPlants = summaryData?.plants ?? [];
  const allKpis = summaryData?.kpis ?? [];

  const allowedPlants = useMemo(() => {
    const codes = user?.plantCodes;
    if (codes && codes.length > 0) {
      const filtered = allPlants.filter((p: any) => codes.includes(p.plantCode));
      return filtered.length > 0 ? filtered : allPlants;
    }
    return allPlants;
  }, [allPlants, user?.plantCodes]);

  const [selectedCode, setSelectedCode] = useState<string>('');
  useEffect(() => {
    if (!selectedCode && allowedPlants.length > 0) {
      setSelectedCode(allowedPlants[0].plantCode);
    }
  }, [allowedPlants, selectedCode]);

  const activePlant = useMemo(
    () => allowedPlants.find((p: any) => p.plantCode === selectedCode) || allowedPlants[0],
    [allowedPlants, selectedCode]
  );
  const activeCode = activePlant?.plantCode || '';

  const { data: dayData, loading: dayLoading, refresh: refetchDay } = useFetch(
    () => (activeCode ? api.getPlantKpiDay(activeCode) : Promise.resolve({ success: true, data: [] })),
    [activeCode]
  );
  const { data: monthData, loading: monthLoading, refresh: refetchMonth } = useFetch(
    () => (activeCode ? api.getPlantKpiMonth(activeCode) : Promise.resolve({ success: true, data: [] })),
    [activeCode]
  );

  useEffect(() => {
    const standalone = window.matchMedia?.('(display-mode: standalone)')?.matches
      || (window.navigator as any)?.standalone === true;
    setIsStandalone(Boolean(standalone));
    const handler = (e: Event) => {
      e.preventDefault();
      setInstallPrompt(e);
    };
    window.addEventListener('beforeinstallprompt', handler);
    return () => window.removeEventListener('beforeinstallprompt', handler);
  }, []);

  const handleInstallPWA = async () => {
    if (installPrompt) {
      installPrompt.prompt();
      await installPrompt.userChoice;
      setInstallPrompt(null);
      setShowInstallHelp(false);
    } else {
      setShowInstallHelp(prev => !prev);
    }
  };

  const kpiDim = useMemo(() => {
    const found = allKpis.find((k: any) => (k.plantCode || k.stationCode) === activeCode);
    return (found?.dataItemMap || {}) as Record<string, number>;
  }, [allKpis, activeCode]);

  // Cálculo estricto del mes vigente (días 1 hasta hoy)
  const metrics = useMemo(() => {
    const now = new Date();
    const curYear = now.getFullYear();
    const curMonth = now.getMonth();
    const todayDay = now.getDate();
    const daysInMonth = new Date(curYear, curMonth + 1, 0).getDate();

    const rawMonth = (monthData?.data ?? []) as Array<Record<string, any>>;
    let genSum = 0;
    let expSum = 0;
    let selfSum = 0;
    let buySum = 0;
    let validDays = 0;

    for (const item of rawMonth) {
      const ts = Number(item.collectTime || 0);
      if (!ts) continue;
      const dt = new Date(ts);
      if (dt.getFullYear() !== curYear || dt.getMonth() !== curMonth || dt.getDate() > todayDay) {
        continue;
      }
      const d = (item.dataItemMap ?? {}) as Record<string, number>;
      const g = Math.max(0, Number(d.inverter_power ?? d.inverterYield ?? d.PVYield ?? 0));
      const e = Math.min(Math.max(0, Number(d.ongrid_power ?? 0)), g);
      const su = Math.max(0, g - e);
      const b = Math.max(0, Number(d.buyPower ?? d.buy_power ?? 0));
      if (g > 0 || b > 0) {
        validDays++;
        genSum += g;
        expSum += e;
        selfSum += su;
        buySum += b;
      }
    }

    const dayP = Number(kpiDim.day_power || 0);
    const expToday = Math.min(Number(kpiDim.day_on_grid_energy || 0), dayP);
    const selfToday = Math.max(0, dayP - expToday);
    const loadTodayRaw = Number(kpiDim.day_use_energy || 0);
    const loadToday = loadTodayRaw > 0 ? loadTodayRaw : selfToday;
    const buyToday = Math.max(0, loadToday - selfToday);

    if (validDays === 0) {
      genSum = Number(kpiDim.month_power || dayP || 0);
      const ratio = dayP > 0 ? expToday / dayP : 0.35;
      expSum = genSum * ratio;
      selfSum = Math.max(0, genSum - expSum);
      buySum = buyToday * todayDay;
    }

    const nDays = Math.max(1, todayDay);
    const loadSum = selfSum + buySum;
    const exc1 = Math.min(expSum, buySum);
    const exc2 = Math.max(0, expSum - buySum);
    const netBuy = Math.max(0, buySum - exc1);

    const vExc1 = CU_DEFAULT - COMERC_DEFAULT;
    const savingsNow = selfSum * CU_DEFAULT + exc1 * vExc1 + exc2 * BOLSA_DEFAULT;
    const billNoSolarNow = loadSum * CU_DEFAULT;
    const billEstNow = buySum * CU_DEFAULT - exc1 * vExc1 - exc2 * BOLSA_DEFAULT;

    const factor = daysInMonth / nDays;
    const savingsProj = savingsNow * factor;
    const billEstProj = billEstNow * factor;
    const billNoSolarProj = billNoSolarNow * factor;

    const solarCovPct = loadSum > 0 ? Math.min(100, Math.round((selfSum / loadSum) * 100)) : 0;
    const selfRatePct = genSum > 0 ? Math.min(100, Math.round((selfSum / genSum) * 100)) : 0;
    const totalCo2Tons = Number(kpiDim.total_power || 0) * 0.00022;

    return {
      todayDay,
      daysInMonth,
      monthLabel: now.toLocaleDateString('es-CO', { month: 'long', year: 'numeric' }),
      genSum,
      selfSum,
      expSum,
      buySum,
      loadSum,
      exc1,
      exc2,
      netBuy,
      savingsNow,
      savingsProj,
      billEstProj,
      billNoSolarProj,
      solarCovPct,
      selfRatePct,
      totalCo2Tons,
      dayP,
      expToday,
      buyToday,
      loadToday,
    };
  }, [monthData, kpiDim]);

  // Curva solar de hoy idéntica a PlantDetail.tsx (05:00 - 19:00, con respaldo si dayData viene vacío)
  const daySeries = useMemo(() => {
    const HOURS = Array.from({ length: 15 }, (_, i) => i + 5); // 05:00..19:00
    const filtered = ((dayData?.data ?? []) as Array<Record<string, any>>).filter(item => {
      const h = new Date(Number(item.collectTime || 0)).getHours();
      return h >= 5 && h <= 19;
    });

    const hasRealPoints = filtered.some(item => {
      const d = (item.dataItemMap ?? {}) as Record<string, number>;
      return Number(d.inverter_power ?? 0) > 0.01;
    });
    const currentHour = new Date().getHours();

    if (filtered.length > 0 && hasRealPoints) {
      const hasDirectBuy = filtered.some(item => {
        const d = (item.dataItemMap ?? {}) as Record<string, number>;
        return Number(d.buy_power ?? d.buyPower ?? 0) > 0.01;
      });
      const avgLoadKw = filtered.length > 0 && metrics.loadToday > 0 ? metrics.loadToday / filtered.length : 0;
      const byHour = new Map<number, { gen: number; exp: number; self: number; buy: number }>();

      for (const item of filtered) {
        const ts = Number(item.collectTime || 0);
        const h = new Date(ts).getHours();
        const d = (item.dataItemMap ?? {}) as Record<string, number>;
        const gen = Math.max(0, Number(d.inverter_power ?? 0));
        const exp = Math.min(Math.max(0, Number(d.ongrid_power ?? 0)), gen);
        const self = Math.min(Number(d.selfProvide ?? Math.max(0, gen - exp)), gen);
        let buy = Math.max(0, Number(d.buy_power ?? d.buyPower ?? 0));
        if (!hasDirectBuy && metrics.buyToday > 0) {
          buy = Math.max(0, avgLoadKw - self);
        }
        byHour.set(h, { gen, exp, self, buy });
      }

      return HOURS.map(h => {
        const entry = byHour.get(h);
        const label = `${String(h).padStart(2, '0')}:00`;
        if (entry) {
          return {
            time: label,
            'Generación FV': +entry.gen.toFixed(2),
            'Autoconsumo': +entry.self.toFixed(2),
            'Exportación': +entry.exp.toFixed(2),
            'Importación': +entry.buy.toFixed(2),
          };
        }
        const emptyVal = h > currentHour ? null : 0;
        return {
          time: label,
          'Generación FV': emptyVal,
          'Autoconsumo': emptyVal,
          'Exportación': emptyVal,
          'Importación': emptyVal,
        };
      });
    }

    if (metrics.dayP > 0) {
      const rawWeights = HOURS.map(h =>
        h === 5 || h === 19 ? 0 : Math.exp(-0.5 * Math.pow((h - 12.2) / 2.35, 2))
      );
      rawWeights[1] *= 0.25;
      rawWeights[rawWeights.length - 2] *= 0.2;
      const wSum = rawWeights.reduce((a, b) => a + b, 0) || 1;
      const expRatio = metrics.dayP > 0 ? Math.min(0.95, Math.max(0, metrics.expToday / metrics.dayP)) : 0;
      const avgLoadKw = metrics.loadToday > 0 ? metrics.loadToday / 13 : 0;

      return HOURS.map((h, i) => {
        const w = rawWeights[i] / wSum;
        const gen = +(metrics.dayP * w).toFixed(2);
        const exp = +(gen * expRatio).toFixed(2);
        const self = +Math.max(0, gen - exp).toFixed(2);
        const buy = (h === 5 || h === 19) ? 0 : +Math.max(0, avgLoadKw - self).toFixed(2);
        return {
          time: `${String(h).padStart(2, '0')}:00`,
          'Generación FV': gen,
          'Autoconsumo': self,
          'Exportación': exp,
          'Importación': buy,
        };
      });
    }

    return HOURS.map(h => ({
      time: `${String(h).padStart(2, '0')}:00`,
      'Generación FV': 0,
      'Autoconsumo': 0,
      'Exportación': 0,
      'Importación': 0,
    }));
  }, [dayData, metrics.dayP, metrics.expToday, metrics.loadToday]);

  const healthState = Number(kpiDim.real_health_state || 3);
  const isHealthy = healthState === 3 || healthState === 0;
  const clientScopedCodes = useMemo(
    () => (user?.role === 'client' && user.plantCodes?.length ? user.plantCodes : activeCode ? [activeCode] : undefined),
    [user, activeCode]
  );

  const handleRefresh = () => {
    refetchSummary();
    refetchDay();
    refetchMonth();
  };

  const totalGenDest = Math.max(metrics.selfSum + metrics.exc1 + metrics.exc2, 0.01);
  const genSelfW = Math.round((metrics.selfSum / totalGenDest) * 100);
  const genExc1W = Math.round((metrics.exc1 / totalGenDest) * 100);
  const genExc2W = Math.max(0, 100 - genSelfW - genExc1W);

  const glassCardStyle: React.CSSProperties = {
    background: 'rgba(13, 21, 36, 0.78)',
    backdropFilter: 'blur(20px) saturate(140%)',
    WebkitBackdropFilter: 'blur(20px) saturate(140%)',
    border: '1px solid rgba(255, 255, 255, 0.09)',
    boxShadow: 'inset 0 1px 0 rgba(255, 255, 255, 0.07), 0 16px 36px rgba(0, 0, 0, 0.36)',
    borderRadius: 18,
  };

  return (
    <div style={{
      position: 'relative',
      minHeight: '100vh',
      background: '#070B12',
      paddingBottom: 'calc(114px + env(safe-area-inset-bottom, 0px))',
      fontFamily: 'Inter, system-ui, -apple-system, sans-serif',
      WebkitTapHighlightColor: 'transparent',
    }}>
      <SolarCanvasBackdrop />

      {/* ── Header Sticky Minimalista ── */}
      <header style={{
        position: 'sticky',
        top: 0,
        zIndex: 40,
        color: '#FFFFFF',
        padding: isScrolled
          ? 'calc(env(safe-area-inset-top, 0px) + 10px) 18px 10px'
          : 'calc(env(safe-area-inset-top, 0px) + 16px) 18px 10px',
        background: isScrolled ? 'rgba(7, 11, 18, 0.84)' : 'transparent',
        backdropFilter: isScrolled ? 'blur(20px) saturate(160%)' : 'none',
        WebkitBackdropFilter: isScrolled ? 'blur(20px) saturate(160%)' : 'none',
        borderBottom: isScrolled ? '1px solid rgba(255, 255, 255, 0.08)' : '1px solid transparent',
        boxShadow: isScrolled ? '0 8px 28px rgba(0, 0, 0, 0.35)' : 'none',
        transition: 'background 0.25s ease, padding 0.25s ease, border-color 0.25s ease, box-shadow 0.25s ease',
      }}>
        <div style={{ maxWidth: 960, margin: '0 auto' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div style={{
                width: isScrolled ? 32 : 36,
                height: isScrolled ? 32 : 36,
                borderRadius: 10,
                background: 'rgba(255, 255, 255, 0.06)',
                border: '1px solid rgba(255, 255, 255, 0.12)',
                padding: 5,
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                transition: 'width 0.22s ease, height 0.22s ease',
              }}>
                <img src="/logo_solo.png" alt="SOLGER" style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
              </div>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  <span style={{ fontSize: 13.5, fontWeight: 800, letterSpacing: '0.05em', color: '#F8FAFC' }}>SOLGER</span>
                  <span
                    aria-hidden="true"
                    style={{
                      width: 6, height: 6, borderRadius: '50%',
                      background: isHealthy ? '#34D399' : '#FBBF24',
                      boxShadow: isHealthy ? '0 0 8px #34D399' : '0 0 8px #FBBF24',
                    }}
                  />
                </div>
                <div style={{ fontSize: 11.5, color: isScrolled ? '#5EEAD4' : '#94A3B8', fontWeight: isScrolled ? 600 : 400, transition: 'color 0.22s ease' }}>
                  {isScrolled && activePlant?.plantName
                    ? activePlant.plantName
                    : (adminPreview ? 'Vista Previa Cliente' : `Hola, ${user?.nombre || 'Cliente'}`)}
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {!isStandalone && (
                <button
                  onClick={handleInstallPWA}
                  style={{
                    display: 'inline-flex', alignItems: 'center', gap: 5,
                    padding: '6px 12px', borderRadius: 99, fontSize: 11.5, fontWeight: 600,
                    background: 'rgba(255,255,255,0.06)', color: '#E2E8F0',
                    border: '1px solid rgba(255,255,255,0.12)', cursor: 'pointer',
                  }}
                >
                  <Smartphone size={13} /> Instalar
                </button>
              )}
              <button
                onClick={handleRefresh}
                title="Actualizar datos"
                style={{
                  width: 34, height: 34, borderRadius: 10,
                  background: 'rgba(255,255,255,0.05)', color: '#CBD5E1',
                  border: '1px solid rgba(255,255,255,0.10)', cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                }}
              >
                <RefreshCw size={15} style={{ animation: (sumLoading || dayLoading || monthLoading) ? 'spin-slow 1s linear infinite' : 'none' }} />
              </button>
              {!adminPreview && (
                <button
                  onClick={logout}
                  title="Cerrar sesión"
                  style={{
                    width: 34, height: 34, borderRadius: 10,
                    background: 'rgba(255,255,255,0.05)', color: '#FCA5A5',
                    border: '1px solid rgba(255,255,255,0.10)', cursor: 'pointer',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                  }}
                >
                  <LogOut size={15} />
                </button>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* ── Selector de Planta + Hero Financiero ── */}
      <div style={{ position: 'relative', zIndex: 2, color: '#FFFFFF', padding: '6px 18px 14px' }}>
        <div style={{ maxWidth: 960, margin: '0 auto' }}>
          {showInstallHelp && !isStandalone && (
            <div style={{
              marginBottom: 12, padding: '10px 14px', borderRadius: 12,
              background: 'rgba(13, 21, 36, 0.90)', border: '1px solid rgba(45, 212, 191, 0.30)',
              fontSize: 11.5, color: '#E2E8F0', lineHeight: 1.45,
            }}>
              <strong>Instala SOLGER en tu dispositivo:</strong> En <strong>Android / Chrome</strong> abre el menú (⋮) → <em>"Instalar aplicación"</em>. En <strong>iPhone (Safari)</strong> toca <em>Compartir (↑)</em> → <em>"Agregar a pantalla de inicio"</em>.
            </div>
          )}

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10, marginTop: 8 }}>
            {allowedPlants.length > 1 ? (
              <div style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}>
                <select
                  value={activeCode}
                  onChange={e => setSelectedCode(e.target.value)}
                  style={{
                    appearance: 'none',
                    background: 'rgba(255,255,255,0.06)',
                    color: '#FFFFFF',
                    border: '1px solid rgba(255,255,255,0.14)',
                    borderRadius: 12,
                    padding: '8px 34px 8px 14px',
                    fontSize: 15,
                    fontWeight: 700,
                    cursor: 'pointer',
                  }}
                >
                  {allowedPlants.map((p: any) => (
                    <option key={p.plantCode} value={p.plantCode} style={{ color: '#0F172A' }}>
                      {p.plantName}
                    </option>
                  ))}
                </select>
                <ChevronDown size={15} style={{ position: 'absolute', right: 10, pointerEvents: 'none', color: '#94A3B8' }} />
              </div>
            ) : (
              <h1 style={{ fontSize: 21, fontWeight: 800, letterSpacing: '-0.02em', margin: 0, color: '#F8FAFC' }}>
                {activePlant?.plantName || 'Mi Planta Solar'}
              </h1>
            )}

            <span style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              padding: '5px 11px', borderRadius: 99, fontSize: 11.5, fontWeight: 600,
              background: isHealthy ? 'rgba(52, 211, 153, 0.10)' : 'rgba(251, 191, 36, 0.12)',
              color: isHealthy ? '#6EE7B7' : '#FDE68A',
              border: `1px solid ${isHealthy ? 'rgba(52, 211, 153, 0.24)' : 'rgba(251, 191, 36, 0.28)'}`,
            }}>
              {isHealthy ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
              {isHealthy ? 'Operando óptimo · SOLGER O&M' : 'Revisión O&M en curso'}
            </span>
          </div>

          {/* Hero Financiero + Barra de Cobertura Solar */}
          {tab === 'energia' && (
            <div style={{
              ...glassCardStyle,
              marginTop: 16,
              padding: '20px 22px',
              background: 'linear-gradient(145deg, rgba(14, 24, 42, 0.88) 0%, rgba(11, 28, 38, 0.82) 100%)',
            }}>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 20, alignItems: 'center' }}>
                <div>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#94A3B8', textTransform: 'uppercase', letterSpacing: '0.07em' }}>
                    Ahorro mes vigente · Día {metrics.todayDay} de {metrics.daysInMonth}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'baseline', flexWrap: 'wrap', gap: 10, marginTop: 6 }}>
                    <span style={{ fontSize: 33, fontWeight: 800, color: '#FFFFFF', fontVariantNumeric: 'tabular-nums', letterSpacing: '-0.03em' }}>
                      {fmtCOP(metrics.savingsNow)}
                    </span>
                    <span style={{
                      fontSize: 11.5, fontWeight: 600, color: '#5EEAD4',
                      padding: '2px 8px', borderRadius: 6,
                      background: 'rgba(45, 212, 191, 0.10)', border: '1px solid rgba(45, 212, 191, 0.22)',
                      fontVariantNumeric: 'tabular-nums',
                    }}>
                      Cierre est. {fmtCOP(metrics.savingsProj)}
                    </span>
                  </div>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#94A3B8', textTransform: 'uppercase', letterSpacing: '0.07em' }}>
                    Anticipo recibo estimado
                  </div>
                  <div style={{ fontSize: 25, fontWeight: 800, color: metrics.billEstProj > 0 ? '#FDE68A' : '#6EE7B7', fontVariantNumeric: 'tabular-nums', letterSpacing: '-0.02em' }}>
                    {metrics.billEstProj > 0 ? fmtCOP(metrics.billEstProj) : `A favor ${fmtCOP(-metrics.billEstProj)}`}
                  </div>
                  <div style={{ fontSize: 12, color: '#94A3B8' }}>
                    Sin sistema solar pagarías <strong style={{ color: '#E2E8F0', fontVariantNumeric: 'tabular-nums' }}>{fmtCOP(metrics.billNoSolarProj)}</strong>
                  </div>
                </div>
              </div>

              {/* Barra de Cobertura Solar */}
              <div style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid rgba(255,255,255,0.08)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 7 }}>
                  <span style={{ color: '#CBD5E1', fontWeight: 600 }}>Cobertura solar de tu consumo ({metrics.monthLabel})</span>
                  <strong style={{ color: '#6EE7B7', fontVariantNumeric: 'tabular-nums' }}>{metrics.solarCovPct}% cubierto por el sol</strong>
                </div>
                <div style={{ height: 6, borderRadius: 99, background: 'rgba(255,255,255,0.08)', overflow: 'hidden' }}>
                  <div style={{
                    width: `${Math.min(100, Math.max(0, metrics.solarCovPct))}%`,
                    height: '100%',
                    borderRadius: 99,
                    background: 'linear-gradient(90deg, #34D399 0%, #2DD4BF 100%)',
                    transition: 'width 0.5s ease',
                  }} />
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Contenido Principal Dark-Glass ── */}
      <div style={{ position: 'relative', zIndex: 2, maxWidth: 960, margin: '0 auto', padding: '0 18px' }}>
        {tab === 'energia' ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            {/* Bento 4 KPIs (2x2 móvil, 4x1 desktop) */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(158px, 1fr))', gap: 10 }}>
              {[
                { label: 'Generado Mes', val: fmtEnergy(metrics.genSum), sub: `${metrics.selfRatePct}% autoconsumo`, accent: '#FBBF24' },
                { label: 'Comprado a Red', val: fmtEnergy(metrics.buySum), sub: `Consumo ${fmtEnergy(metrics.loadSum)}`, accent: '#94A3B8' },
                { label: 'Generación Hoy', val: fmtEnergy(metrics.dayP), sub: `Exportado ${fmtEnergy(metrics.expToday)}`, accent: '#2DD4BF' },
                { label: 'CO₂ Evitado', val: `${fmt(metrics.totalCo2Tons, 1)} t`, sub: 'Acumulado UPME', accent: '#34D399' },
              ].map((k) => (
                <div key={k.label} style={{ ...glassCardStyle, padding: '14px 16px', borderRadius: 15 }}>
                  <div style={{ fontSize: 11, fontWeight: 600, color: '#94A3B8', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    {k.label}
                  </div>
                  <div style={{ fontSize: 20, fontWeight: 800, color: '#F8FAFC', marginTop: 4, fontVariantNumeric: 'tabular-nums' }}>
                    {k.val}
                  </div>
                  <div style={{ fontSize: 11.5, color: k.accent, marginTop: 2, fontWeight: 500, fontVariantNumeric: 'tabular-nums' }}>
                    {k.sub}
                  </div>
                </div>
              ))}
            </div>

            {/* Bloque 2: Balance CREG 174 (Barras de Proporción + Ledger Contable) */}
            <div style={{ ...glassCardStyle, padding: '18px 20px' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 16 }}>
                <div>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#F8FAFC', letterSpacing: '-0.01em' }}>
                    Balance de Energía y Cruce CREG 174
                  </div>
                  <div style={{ fontSize: 11.5, color: '#94A3B8', marginTop: 2 }}>
                    Mes vigente ({metrics.monthLabel}) — del día 1 al {metrics.todayDay}
                  </div>
                </div>
                <span style={{ fontSize: 11.5, color: '#5EEAD4', fontWeight: 600 }}>
                  Autoconsumo directo: {fmtEnergy(metrics.selfSum)}
                </span>
              </div>

              {/* Barra apilada de destino solar */}
              <div style={{ marginBottom: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, color: '#CBD5E1', marginBottom: 6 }}>
                  <span>Destino de tu generación solar</span>
                  <strong style={{ fontVariantNumeric: 'tabular-nums' }}>{fmtEnergy(metrics.genSum)}</strong>
                </div>
                <div style={{ height: 10, borderRadius: 99, overflow: 'hidden', display: 'flex', background: 'rgba(255,255,255,0.06)' }}>
                  <div style={{ width: `${genSelfW}%`, background: '#34D399' }} title="Autoconsumo directo" />
                  <div style={{ width: `${genExc1W}%`, background: '#2DD4BF' }} title="Excedentes Tipo 1" />
                  <div style={{ width: `${genExc2W}%`, background: '#FBBF24' }} title="Excedentes Tipo 2" />
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, marginTop: 8, fontSize: 11, color: '#94A3B8' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <span style={{ width: 8, height: 8, borderRadius: 2, background: '#34D399' }} /> Autoconsumo ({genSelfW}%)
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <span style={{ width: 8, height: 8, borderRadius: 2, background: '#2DD4BF' }} /> Exc. Tipo 1 ({genExc1W}%)
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <span style={{ width: 8, height: 8, borderRadius: 2, background: '#FBBF24' }} /> Exc. Tipo 2 ({genExc2W}%)
                  </span>
                </div>
              </div>

              {/* Ledger Contable CREG 174 */}
              <div style={{
                borderRadius: 12,
                background: 'rgba(255, 255, 255, 0.03)',
                border: '1px solid rgba(255, 255, 255, 0.07)',
                padding: '12px 14px',
                display: 'grid',
                gap: 8,
                fontSize: 12.5,
                fontVariantNumeric: 'tabular-nums',
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', color: '#CBD5E1' }}>
                  <span>Energía importada de red</span>
                  <strong>{fmtEnergy(metrics.buySum)}</strong>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', color: '#CBD5E1' }}>
                  <span>(−) Excedentes Tipo 1 (Permuta 1:1)</span>
                  <strong style={{ color: '#2DD4BF' }}>−{fmtEnergy(metrics.exc1)}</strong>
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', color: '#CBD5E1' }}>
                  <span>Excedentes Tipo 2 (Venta a bolsa XM)</span>
                  <strong style={{ color: '#FBBF24' }}>{fmtEnergy(metrics.exc2)}</strong>
                </div>
                <div style={{
                  display: 'flex', justifyContent: 'space-between',
                  paddingTop: 8, borderTop: '1px solid rgba(255,255,255,0.08)',
                  fontSize: 13.5, fontWeight: 700,
                }}>
                  <span style={{ color: '#F8FAFC' }}>Neto facturable en kWh</span>
                  <span style={{ color: metrics.netBuy > 0 ? '#FCA5A5' : '#6EE7B7' }}>{fmtEnergy(metrics.netBuy)}</span>
                </div>
              </div>
            </div>

            {/* Bloque 3: Curva Solar de Hoy (Dark-Glass) */}
            <div style={{ ...glassCardStyle, padding: '18px 20px' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Sun size={16} color="#FBBF24" />
                  <div>
                    <div style={{ fontSize: 13.5, fontWeight: 700, color: '#F8FAFC' }}>
                      Producción solar de hoy — {fmtEnergy(metrics.dayP)}
                    </div>
                    <div style={{ fontSize: 11, color: '#94A3B8' }}>
                      Potencia activa horaria (05:00 a 19:00) · Generación FV, Autoconsumo y Red
                    </div>
                  </div>
                </div>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5, fontWeight: 600, color: '#6EE7B7' }}>
                  <Leaf size={12} /> {fmt(metrics.totalCo2Tons, 1)} t CO₂
                </span>
              </div>

              <div style={{ width: '100%', height: 220 }}>
                <ResponsiveContainer>
                  <AreaChart data={daySeries} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                    <defs>
                      <linearGradient id="clientGenGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#FBBF24" stopOpacity={0.34} />
                        <stop offset="95%" stopColor="#FBBF24" stopOpacity={0.01} />
                      </linearGradient>
                      <linearGradient id="clientSelfGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#34D399" stopOpacity={0.28} />
                        <stop offset="95%" stopColor="#34D399" stopOpacity={0.01} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" vertical={false} />
                    <XAxis dataKey="time" tick={{ fontSize: 10.5, fill: '#64748B' }} axisLine={false} tickLine={false} interval={2} />
                    <YAxis tick={{ fontSize: 10.5, fill: '#64748B' }} axisLine={false} tickLine={false} unit=" kW" />
                    <Tooltip
                      contentStyle={{
                        borderRadius: 12,
                        background: 'rgba(11, 18, 32, 0.94)',
                        border: '1px solid rgba(255,255,255,0.14)',
                        color: '#F8FAFC',
                        fontSize: 12,
                      }}
                    />
                    <Area type="monotone" dataKey="Generación FV" stroke="#FBBF24" strokeWidth={2.2} fill="url(#clientGenGrad)" />
                    <Area type="monotone" dataKey="Autoconsumo" stroke="#34D399" strokeWidth={2} fill="url(#clientSelfGrad)" />
                    <Area type="monotone" dataKey="Exportación" stroke="#2DD4BF" strokeWidth={1.7} fill="transparent" />
                    <Area type="monotone" dataKey="Importación" stroke="#F87171" strokeWidth={1.5} strokeDasharray="4 4" fill="transparent" />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
              <div style={{ display: 'flex', justifyContent: 'center', flexWrap: 'wrap', gap: 16, marginTop: 8, fontSize: 11, color: '#94A3B8' }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 3, background: '#FBBF24', borderRadius: 2 }} /> Generación FV</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 3, background: '#34D399', borderRadius: 2 }} /> Autoconsumo</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 3, background: '#2DD4BF', borderRadius: 2 }} /> Exportación</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 2, borderTop: '2px dashed #F87171' }} /> Importación Red</span>
              </div>
            </div>

            {/* Bloque 4: Soporte Directo Post-Venta SOLGER */}
            <div style={{
              ...glassCardStyle,
              padding: '15px 18px',
              display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12,
              borderColor: 'rgba(45, 212, 191, 0.22)',
            }}>
              <div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: '#F8FAFC' }}>
                  ¿Dudas con tu planta o tu recibo de energía?
                </div>
                <div style={{ fontSize: 11.5, color: '#94A3B8', marginTop: 2 }}>
                  Soporte directo de ingeniería Post-Venta SOLGER.
                </div>
              </div>
              <a
                href={`https://wa.me/573013555173?text=${encodeURIComponent(`Hola equipo SOLGER, escribo por mi planta ${activePlant?.plantName || ''}`)}`}
                target="_blank"
                rel="noreferrer"
                style={{
                  display: 'inline-flex', alignItems: 'center', gap: 6,
                  padding: '9px 16px', borderRadius: 10, fontSize: 12.5, fontWeight: 700,
                  background: '#2DD4BF', color: '#05131A', textDecoration: 'none',
                }}
              >
                <MessageCircle size={14} /> Hablar con SOLGER <ArrowUpRight size={13} />
              </a>
            </div>
          </div>
        ) : (
          <div style={{ background: '#FFFFFF', borderRadius: 18, padding: '18px', boxShadow: '0 14px 36px rgba(0,0,0,0.35)' }}>
            <InvoicePage readOnly hideHeader clientPlantCodes={clientScopedCodes} />
          </div>
        )}
      </div>

      {/* ── Dock Inferior Oscuro Translúcido (2 Tabs Nativos) ── */}
      <div style={{
        position: 'fixed',
        bottom: 0,
        left: 0,
        right: 0,
        background: 'rgba(7, 11, 18, 0.86)',
        backdropFilter: 'blur(20px) saturate(160%)',
        WebkitBackdropFilter: 'blur(20px) saturate(160%)',
        borderTop: '1px solid rgba(255, 255, 255, 0.08)',
        padding: '8px 16px calc(env(safe-area-inset-bottom, 0px) + 8px)',
        zIndex: 50,
      }}>
        <div style={{ maxWidth: 420, margin: '0 auto', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
          <button
            onClick={() => setTab('energia')}
            style={{
              display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3,
              padding: '7px 10px', borderRadius: 12, border: 'none', cursor: 'pointer',
              background: tab === 'energia' ? 'rgba(45, 212, 191, 0.14)' : 'transparent',
              color: tab === 'energia' ? '#2DD4BF' : '#94A3B8',
              fontWeight: tab === 'energia' ? 700 : 500, fontSize: 11.5,
              transition: 'all 0.18s ease',
            }}
          >
            <Zap size={18} />
            Mi Energía
          </button>
          <button
            onClick={() => setTab('facturas')}
            style={{
              display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3,
              padding: '7px 10px', borderRadius: 12, border: 'none', cursor: 'pointer',
              background: tab === 'facturas' ? 'rgba(45, 212, 191, 0.14)' : 'transparent',
              color: tab === 'facturas' ? '#2DD4BF' : '#94A3B8',
              fontWeight: tab === 'facturas' ? 700 : 500, fontSize: 11.5,
              transition: 'all 0.18s ease',
            }}
          >
            <Receipt size={18} />
            Mis Facturas
          </button>
        </div>
      </div>
    </div>
  );
}
