import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from 'recharts';
import {
  Zap, Receipt, MessageCircle, LogOut, Smartphone, Leaf,
  Sun, ArrowUpRight, CheckCircle2, AlertTriangle, RefreshCw, ChevronDown,
  ArrowRight, ShoppingCart, Home, Sparkles,
} from 'lucide-react';
import { api } from '../lib/api';
import { useFetch } from '../hooks/useFetch';
import { useAuth } from '../lib/auth';
import { BRAND, fmt, fmtEnergy } from '../lib/utils';
import InvoicePage from './InvoicePage';

const CU_DEFAULT = 964;
const COMERC_DEFAULT = 95;
const BOLSA_DEFAULT = 280;

const fmtCOP = (v: number) =>
  '$' + Math.round(v).toLocaleString('es-CO');

/* ── Fondo Canvas Animado Full-Page Tech Solar (60fps, liviano) ────────────── */
export function SolarCanvasBackdrop() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let animId = 0;
    let w = (canvas.width = window.innerWidth || 1024);
    let h = (canvas.height = window.innerHeight || 768);

    const onResize = () => {
      if (!canvas) return;
      w = canvas.width = window.innerWidth || 1024;
      h = canvas.height = window.innerHeight || 768;
    };
    window.addEventListener('resize', onResize);

    const colors = ['rgba(36,165,174,0.65)', 'rgba(88,174,50,0.58)', 'rgba(245,185,20,0.52)'];
    const particles = Array.from({ length: 40 }, (_, i) => ({
      x: Math.random() * w,
      y: Math.random() * h,
      vx: (Math.random() - 0.5) * 0.5,
      vy: (Math.random() - 0.5) * 0.4,
      r: 1.8 + Math.random() * 2.4,
      color: colors[i % colors.length],
    }));

    let t = 0;
    const draw = () => {
      t += 0.015;
      ctx.clearRect(0, 0, w, h);

      // Ondas sinusoidales sutiles de energía cruzando toda la pantalla
      for (let wave = 0; wave < 3; wave++) {
        ctx.beginPath();
        ctx.strokeStyle = wave === 0 ? 'rgba(36,165,174,0.18)' : wave === 1 ? 'rgba(88,174,50,0.14)' : 'rgba(245,185,20,0.10)';
        ctx.lineWidth = 1.6;
        for (let x = 0; x <= w; x += 20) {
          const y = h * (0.22 + wave * 0.26) + Math.sin(x * 0.006 + t + wave * 1.5) * 24;
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }

      // Red de nodos luminosos
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0 || p.x > w) p.vx *= -1;
        if (p.y < 0 || p.y > h) p.vy *= -1;

        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fillStyle = p.color;
        ctx.fill();

        for (let j = i + 1; j < particles.length; j++) {
          const q = particles[j];
          const dx = p.x - q.x;
          const dy = p.y - q.y;
          const dist = Math.hypot(dx, dy);
          if (dist < 135) {
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(q.x, q.y);
            ctx.strokeStyle = `rgba(94, 234, 212, ${(1 - dist / 135) * 0.16})`;
            ctx.lineWidth = 0.85;
            ctx.stroke();
          }
        }
      }

      animId = requestAnimationFrame(draw);
    };

    draw();
    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener('resize', onResize);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      style={{
        position: 'fixed',
        inset: 0,
        width: '100vw',
        height: '100vh',
        pointerEvents: 'none',
        zIndex: 0,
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

  return (
    <div style={{
      position: 'relative',
      minHeight: '100vh',
      background: 'linear-gradient(160deg, #09111E 0%, #0F1D32 45%, #0D2D36 100%)',
      paddingBottom: 'calc(118px + env(safe-area-inset-bottom, 0px))',
      fontFamily: 'Inter, system-ui, -apple-system, sans-serif',
    }}>
      <SolarCanvasBackdrop />

      {/* ── Header Sticky con Animación al Scroll ── */}
      <header style={{
        position: 'sticky',
        top: 0,
        zIndex: 40,
        color: '#FFFFFF',
        padding: isScrolled
          ? 'calc(env(safe-area-inset-top, 0px) + 10px) 18px 10px'
          : 'calc(env(safe-area-inset-top, 0px) + 16px) 18px 10px',
        background: isScrolled ? 'rgba(9, 17, 30, 0.84)' : 'transparent',
        backdropFilter: isScrolled ? 'blur(16px)' : 'none',
        WebkitBackdropFilter: isScrolled ? 'blur(16px)' : 'none',
        borderBottom: isScrolled ? '1px solid rgba(94, 234, 212, 0.16)' : '1px solid transparent',
        boxShadow: isScrolled ? '0 10px 30px rgba(0, 0, 0, 0.35)' : 'none',
        transition: 'background 0.28s ease, padding 0.28s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.28s ease, box-shadow 0.28s ease',
      }}>
        <div style={{ maxWidth: 960, margin: '0 auto' }}>
          {/* Brand + Acciones */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div style={{
                width: isScrolled ? 32 : 36,
                height: isScrolled ? 32 : 36,
                borderRadius: 11,
                background: '#FFFFFF', padding: 4,
                boxShadow: '0 4px 14px rgba(36,165,174,0.35)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                transition: 'width 0.25s ease, height 0.25s ease',
              }}>
                <img src="/logo_solo.png" alt="SOLGER" style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
              </div>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontSize: 13.5, fontWeight: 900, letterSpacing: '0.06em' }}>SOLGER</span>
                  <span style={{
                    fontSize: 9.5, fontWeight: 700, padding: '1px 6px', borderRadius: 99,
                    background: 'rgba(36,165,174,0.22)', color: '#5EEAD4',
                    border: '1px solid rgba(94,234,212,0.3)',
                  }}>LIVE</span>
                </div>
                <div style={{ fontSize: 11, color: isScrolled ? '#5EEAD4' : '#94A3B8', fontWeight: isScrolled ? 600 : 400, transition: 'color 0.25s ease' }}>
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
                    padding: '6px 12px', borderRadius: 99, fontSize: 11.5, fontWeight: 700,
                    background: 'rgba(36,165,174,0.25)', color: '#5EEAD4',
                    border: '1px solid rgba(94,234,212,0.4)', cursor: 'pointer',
                  }}
                >
                  <Smartphone size={13} /> Instalar App
                </button>
              )}
              <button
                onClick={handleRefresh}
                title="Actualizar datos"
                style={{
                  width: 34, height: 34, borderRadius: 10,
                  background: 'rgba(255,255,255,0.08)', color: '#E2E8F0',
                  border: '1px solid rgba(255,255,255,0.14)', cursor: 'pointer',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  backdropFilter: 'blur(8px)',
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
                    background: 'rgba(255,255,255,0.08)', color: '#FCA5A5',
                    border: '1px solid rgba(255,255,255,0.14)', cursor: 'pointer',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    backdropFilter: 'blur(8px)',
                  }}
                >
                  <LogOut size={15} />
                </button>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* ── Top App Bar Tech (Selector de planta + Hero) ── */}
      <div style={{
        position: 'relative',
        zIndex: 2,
        color: '#FFFFFF',
        padding: '6px 18px 16px',
      }}>

        <div style={{ position: 'relative', zIndex: 2, maxWidth: 960, margin: '0 auto' }}>

          {showInstallHelp && !isStandalone && (
            <div style={{
              marginTop: 12, padding: '10px 14px', borderRadius: 12,
              background: 'rgba(15,23,42,0.75)', border: '1px solid rgba(94,234,212,0.35)',
              fontSize: 11.5, color: '#E2E8F0', lineHeight: 1.45,
            }}>
              <strong>Instala SOLGER en tu dispositivo:</strong> En <strong>Android / Chrome</strong> abre el menú (⋮) → <em>"Instalar aplicación"</em>. En <strong>iPhone (Safari)</strong> toca <em>Compartir (↑)</em> → <em>"Agregar a pantalla de inicio"</em>.
            </div>
          )}

          {/* Selector de planta + Estado en vivo */}
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            flexWrap: 'wrap', gap: 10, marginTop: 18,
          }}>
            {allowedPlants.length > 1 ? (
              <div style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}>
                <select
                  value={activeCode}
                  onChange={e => setSelectedCode(e.target.value)}
                  style={{
                    appearance: 'none',
                    background: 'rgba(255,255,255,0.10)',
                    color: '#FFFFFF',
                    border: '1px solid rgba(255,255,255,0.20)',
                    borderRadius: 12,
                    padding: '8px 34px 8px 14px',
                    fontSize: 14.5,
                    fontWeight: 800,
                    cursor: 'pointer',
                    backdropFilter: 'blur(10px)',
                  }}
                >
                  {allowedPlants.map((p: any) => (
                    <option key={p.plantCode} value={p.plantCode} style={{ color: '#0F172A' }}>
                      {p.plantName}
                    </option>
                  ))}
                </select>
                <ChevronDown size={15} style={{ position: 'absolute', right: 10, pointerEvents: 'none', color: '#CBD5E1' }} />
              </div>
            ) : (
              <div style={{ fontSize: 18, fontWeight: 800, letterSpacing: '-0.01em' }}>
                {activePlant?.plantName || 'Mi Planta Solar'}
              </div>
            )}

            <span style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              padding: '5px 11px', borderRadius: 99, fontSize: 11, fontWeight: 700,
              background: isHealthy ? 'rgba(88,174,50,0.20)' : 'rgba(245,185,20,0.22)',
              color: isHealthy ? '#86EFAC' : '#FDE047',
              border: `1px solid ${isHealthy ? 'rgba(134,239,172,0.35)' : 'rgba(253,224,71,0.35)'}`,
              backdropFilter: 'blur(8px)',
            }}>
              {isHealthy ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
              {isHealthy ? 'Operando óptimo · SOLGER O&M' : 'Equipo SOLGER revisando novedad'}
            </span>
          </div>

          {/* Hero Económico Glassmorphism */}
          {tab === 'energia' && (
            <div style={{
              marginTop: 18,
              padding: '18px 20px',
              borderRadius: 18,
              background: 'linear-gradient(135deg, rgba(255,255,255,0.09) 0%, rgba(36,165,174,0.16) 100%)',
              border: '1px solid rgba(255,255,255,0.16)',
              backdropFilter: 'blur(14px)',
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))',
              gap: 16,
            }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, fontWeight: 700, color: '#94A3B8', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                  <Sparkles size={12} color="#5EEAD4" />
                  Ahorro mes vigente ({metrics.todayDay} de {metrics.daysInMonth} d)
                </div>
                <div style={{ fontSize: 30, fontWeight: 900, color: '#FFFFFF', marginTop: 4, fontVariantNumeric: 'tabular-nums', letterSpacing: '-0.02em' }}>
                  {fmtCOP(metrics.savingsNow)}
                </div>
                <div style={{ fontSize: 12, color: '#5EEAD4', marginTop: 2 }}>
                  Proyección cierre: <strong>{fmtCOP(metrics.savingsProj)}</strong>
                </div>
              </div>

              <div style={{ borderLeft: '1px solid rgba(255,255,255,0.14)', paddingLeft: 16 }}>
                <div style={{ fontSize: 10.5, fontWeight: 700, color: '#94A3B8', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
                  Anticipo recibo estimado
                </div>
                <div style={{ fontSize: 23, fontWeight: 800, color: metrics.billEstProj > 0 ? '#FDE68A' : '#86EFAC', marginTop: 4, fontVariantNumeric: 'tabular-nums' }}>
                  {metrics.billEstProj > 0 ? fmtCOP(metrics.billEstProj) : `A favor ${fmtCOP(-metrics.billEstProj)}`}
                </div>
                <div style={{ fontSize: 11.5, color: '#CBD5E1', marginTop: 2 }}>
                  Sin sistema solar pagarías ~<strong>{fmtCOP(metrics.billNoSolarProj)}</strong>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Contenido Principal sobre el Canvas Animado ── */}
      <div style={{ position: 'relative', zIndex: 2, maxWidth: 960, margin: '6px auto 0', padding: '0 16px' }}>
        {tab === 'energia' ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            {/* Bloque 2: Flujo Visual CREG 174 Fácil de Entender */}
            <div className="card" style={{ padding: '18px 20px', borderRadius: 18, background: 'rgba(255,255,255,0.94)', backdropFilter: 'blur(14px)', boxShadow: '0 10px 30px rgba(0,0,0,0.22)' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 14 }}>
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 800, color: BRAND.text, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    ¿Cómo funciona tu energía este mes? (CREG 174)
                  </div>
                  <div style={{ fontSize: 11.5, color: BRAND.muted, marginTop: 2 }}>
                    Mes vigente ({metrics.monthLabel}) — del día 1 al {metrics.todayDay}
                  </div>
                </div>
                <span style={{
                  fontSize: 11.5, fontWeight: 800, padding: '4px 10px', borderRadius: 99,
                  background: BRAND.greenL, color: BRAND.greenD,
                }}>
                  {metrics.solarCovPct}% cubierto por el sol
                </span>
              </div>

              {/* Flujo de 3 pasos claro: Generado -> Reparto -> Liquidación CREG 174 */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
                {/* Paso 1: Entradas */}
                <div style={{ padding: 12, borderRadius: 12, background: '#FAFBFD', border: `1px solid ${BRAND.border}`, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ fontSize: 10.5, fontWeight: 700, color: BRAND.muted, textTransform: 'uppercase' }}>1. Fuentes de Energía</div>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 10px', borderRadius: 9, background: 'rgba(245,185,20,0.10)', border: '1px solid rgba(245,185,20,0.28)' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700, color: '#B45309' }}>
                      <Sun size={14} /> Tu Planta Solar
                    </span>
                    <strong style={{ fontSize: 14, color: BRAND.text }}>{fmtEnergy(metrics.genSum)}</strong>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 10px', borderRadius: 9, background: 'rgba(239,68,68,0.08)', border: '1px solid rgba(239,68,68,0.22)' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700, color: '#DC2626' }}>
                      <ShoppingCart size={14} /> Comprado a Red
                    </span>
                    <strong style={{ fontSize: 14, color: BRAND.text }}>{fmtEnergy(metrics.buySum)}</strong>
                  </div>
                </div>

                {/* Paso 2: Tu Consumo y Autoconsumo */}
                <div style={{ padding: 12, borderRadius: 12, background: '#FAFBFD', border: `1px solid ${BRAND.border}`, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <div style={{ fontSize: 10.5, fontWeight: 700, color: BRAND.muted, textTransform: 'uppercase' }}>2. Uso en tu Negocio</div>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 10px', borderRadius: 9, background: 'rgba(88,174,50,0.10)', border: '1px solid rgba(88,174,50,0.28)' }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12, fontWeight: 700, color: BRAND.greenD }}>
                      <Home size={14} /> Consumo Total
                    </span>
                    <strong style={{ fontSize: 14, color: BRAND.text }}>{fmtEnergy(metrics.loadSum)}</strong>
                  </div>
                  <div style={{ fontSize: 11.5, color: BRAND.muted, lineHeight: 1.45, padding: '2px 4px' }}>
                    <ArrowRight size={11} style={{ display: 'inline', verticalAlign: '-1px', color: BRAND.greenD }} />{' '}
                    <strong style={{ color: BRAND.greenD }}>{fmtEnergy(metrics.selfSum)}</strong> ({metrics.selfRatePct}% de tu sol) los consumiste directo sin pasar por el medidor de red.
                  </div>
                </div>

                {/* Paso 3: Cruce CREG 174 (Tipo 1 / Tipo 2 / Neto) */}
                <div style={{ padding: 12, borderRadius: 12, background: 'rgba(36,165,174,0.06)', border: `1px solid rgba(36,165,174,0.26)`, display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ fontSize: 10.5, fontWeight: 700, color: BRAND.teal, textTransform: 'uppercase' }}>3. Cruce en Factura (CREG 174)</div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                    <span style={{ color: BRAND.muted }}>Excedentes Tipo 1 (Permuta 1:1):</span>
                    <strong style={{ color: BRAND.greenD }}>{fmtEnergy(metrics.exc1)}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                    <span style={{ color: BRAND.muted }}>Excedentes Tipo 2 (Venta bolsa):</span>
                    <strong style={{ color: BRAND.teal }}>{fmtEnergy(metrics.exc2)}</strong>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, paddingTop: 6, borderTop: `1px solid ${BRAND.border}` }}>
                    <span style={{ fontWeight: 700, color: BRAND.text }}>Neto a pagar en kWh:</span>
                    <strong style={{ color: metrics.netBuy > 0 ? BRAND.red : BRAND.greenD }}>{fmtEnergy(metrics.netBuy)}</strong>
                  </div>
                </div>
              </div>
            </div>

            {/* Bloque 3: Curva Solar de Hoy (05:00 - 19:00) idéntica a Detalle de Planta */}
            <div className="card" style={{ padding: '18px 20px', borderRadius: 18, background: 'rgba(255,255,255,0.94)', backdropFilter: 'blur(14px)', boxShadow: '0 10px 30px rgba(0,0,0,0.22)' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  <Sun size={16} color={BRAND.gold} />
                  <div>
                    <div style={{ fontSize: 13.5, fontWeight: 800, color: BRAND.text }}>
                      Producción solar de hoy — {fmtEnergy(metrics.dayP)}
                    </div>
                    <div style={{ fontSize: 11, color: BRAND.muted }}>
                      Potencia activa horaria (05:00 a 19:00) · Generación FV, Autoconsumo y Red
                    </div>
                  </div>
                </div>
                <span style={{
                  display: 'inline-flex', alignItems: 'center', gap: 5,
                  fontSize: 11.5, fontWeight: 700, padding: '4px 10px', borderRadius: 99,
                  background: BRAND.greenL, color: BRAND.greenD,
                }}>
                  <Leaf size={12} /> {fmt(metrics.totalCo2Tons, 1)} t CO₂ evitadas
                </span>
              </div>

              <div style={{ width: '100%', height: 230 }}>
                <ResponsiveContainer>
                  <AreaChart data={daySeries} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                    <defs>
                      <linearGradient id="clientGenGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor={BRAND.gold} stopOpacity={0.38} />
                        <stop offset="95%" stopColor={BRAND.gold} stopOpacity={0.02} />
                      </linearGradient>
                      <linearGradient id="clientSelfGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor={BRAND.green} stopOpacity={0.28} />
                        <stop offset="95%" stopColor={BRAND.green} stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                    <XAxis dataKey="time" tick={{ fontSize: 10.5, fill: BRAND.muted }} interval={2} />
                    <YAxis tick={{ fontSize: 10.5, fill: BRAND.muted }} unit=" kW" />
                    <Tooltip
                      contentStyle={{ borderRadius: 10, border: `1px solid ${BRAND.border}`, fontSize: 12 }}
                    />
                    <Area type="monotone" dataKey="Generación FV" stroke={BRAND.gold} strokeWidth={2.5} fill="url(#clientGenGrad)" />
                    <Area type="monotone" dataKey="Autoconsumo" stroke={BRAND.green} strokeWidth={2} fill="url(#clientSelfGrad)" />
                    <Area type="monotone" dataKey="Exportación" stroke={BRAND.teal} strokeWidth={1.8} fill="transparent" />
                    <Area type="monotone" dataKey="Importación" stroke={BRAND.red} strokeWidth={1.6} strokeDasharray="4 4" fill="transparent" />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
              <div style={{ display: 'flex', justifyContent: 'center', flexWrap: 'wrap', gap: 16, marginTop: 8, fontSize: 11, color: BRAND.muted }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 3, background: BRAND.gold, borderRadius: 2 }} /> Generación FV</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 3, background: BRAND.green, borderRadius: 2 }} /> Autoconsumo</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 3, background: BRAND.teal, borderRadius: 2 }} /> Exportación</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><span style={{ width: 10, height: 2, borderTop: `2px dashed ${BRAND.red}` }} /> Importación Red</span>
              </div>
            </div>

            {/* Bloque 4: Soporte Directo Post-Venta SOLGER */}
            <div className="card" style={{
              padding: '15px 18px', borderRadius: 18,
              display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12,
              background: 'rgba(255,255,255,0.94)', backdropFilter: 'blur(14px)', boxShadow: '0 10px 30px rgba(0,0,0,0.22)',
            }}>
              <div>
                <div style={{ fontSize: 13.5, fontWeight: 800, color: BRAND.text }}>
                  ¿Dudas con tu planta o tu recibo de energía?
                </div>
                <div style={{ fontSize: 11.5, color: BRAND.muted }}>
                  Tu sistema cuenta con monitoreo y soporte Post-Venta de ingeniería SOLGER.
                </div>
              </div>
              <a
                href={`https://wa.me/573013555173?text=${encodeURIComponent(`Hola equipo SOLGER, escribo por mi planta ${activePlant?.plantName || ''}`)}`}
                target="_blank"
                rel="noreferrer"
                style={{
                  display: 'inline-flex', alignItems: 'center', gap: 6,
                  padding: '9px 16px', borderRadius: 10, fontSize: 12.5, fontWeight: 700,
                  background: '#172033', color: '#FFFFFF', textDecoration: 'none',
                }}
              >
                <MessageCircle size={14} /> Hablar con SOLGER <ArrowUpRight size={13} />
              </a>
            </div>
          </div>
        ) : (
          <div style={{ background: 'rgba(255,255,255,0.95)', backdropFilter: 'blur(14px)', borderRadius: 18, padding: '18px', boxShadow: '0 10px 30px rgba(0,0,0,0.22)' }}>
            <InvoicePage readOnly hideHeader clientPlantCodes={clientScopedCodes} />
          </div>
        )}
      </div>

      {/* ── Barra Inferior Tipo App Móvil (2 Tabs Limpios) ── */}
      <div style={{
        position: 'fixed',
        bottom: 0,
        left: 0,
        right: 0,
        background: 'rgba(255,255,255,0.95)',
        backdropFilter: 'blur(12px)',
        borderTop: `1px solid ${BRAND.border}`,
        padding: '8px 16px calc(env(safe-area-inset-bottom, 0px) + 8px)',
        zIndex: 50,
      }}>
        <div style={{ maxWidth: 420, margin: '0 auto', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
          <button
            onClick={() => setTab('energia')}
            style={{
              display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3,
              padding: '6px 10px', borderRadius: 12, border: 'none', cursor: 'pointer',
              background: tab === 'energia' ? `${BRAND.teal}16` : 'transparent',
              color: tab === 'energia' ? BRAND.teal : BRAND.muted,
              fontWeight: tab === 'energia' ? 800 : 600, fontSize: 11.5,
            }}
          >
            <Zap size={18} />
            Mi Energía
          </button>
          <button
            onClick={() => setTab('facturas')}
            style={{
              display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3,
              padding: '6px 10px', borderRadius: 12, border: 'none', cursor: 'pointer',
              background: tab === 'facturas' ? `${BRAND.green}16` : 'transparent',
              color: tab === 'facturas' ? BRAND.greenD : BRAND.muted,
              fontWeight: tab === 'facturas' ? 800 : 600, fontSize: 11.5,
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
