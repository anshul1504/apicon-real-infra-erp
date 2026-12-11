/** Lightweight SVG charts in the BridgeLink palette (no chart dependency). Every chart is responsive (viewBox),
 *  shows exact values on hover (<title>), and renders a clear empty state instead of a blank box. */
import type { ReactNode } from 'react';
import { Empty } from 'antd';

export const PALETTE = ['#465AA3', '#FFB539', '#367A3F', '#DC3545', '#7C8BC4', '#0E121D', '#E08E0B', '#9AA5C9'];
const STATUS: Record<string, string> = { approved: '#367A3F', passed: '#367A3F', active: '#367A3F', closed: '#367A3F', completed: '#367A3F', resolved: '#367A3F', present: '#367A3F', available: '#367A3F', released: '#367A3F', posted: '#367A3F',
  in_review: '#FFB539', pending: '#FFB539', submitted: '#FFB539', open: '#FFB539', returned: '#E08E0B', 'due ≤ 24 h': '#FFB539', in_progress: '#7C8BC4', assigned: '#7C8BC4',
  rejected: '#DC3545', failed: '#DC3545', cancelled: '#9AA5C9', draft: '#9AA5C9', absent: '#DC3545', breakdown: '#DC3545', critical: '#DC3545', high: '#E08E0B', medium: '#FFB539', low: '#7C8BC4',
  'overdue 1–3 days': '#E08E0B', 'overdue > 3 days': '#DC3545', 'due later': '#367A3F', 'not due': '#367A3F', '> 90 days': '#DC3545', '61–90 days': '#E08E0B' };
export const human = (s: string) => s && s !== '—' ? s.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase()) : '—';
const colorOf = (label: string, i: number) => STATUS[label.toLowerCase()] ?? STATUS[label.toLowerCase().replace(/ /g, '_')] ?? PALETTE[i % PALETTE.length];

/** ₹ in Indian units: 12.4 L, 3.2 Cr. */
export function money(v: number) {
  const a = Math.abs(v), s = v < 0 ? '−' : '';
  if (a >= 1e7) return `${s}₹${(a / 1e7).toFixed(a >= 1e8 ? 0 : 1)} Cr`;
  if (a >= 1e5) return `${s}₹${(a / 1e5).toFixed(a >= 1e6 ? 0 : 1)} L`;
  if (a >= 1e3) return `${s}₹${(a / 1e3).toFixed(0)}k`;
  return `${s}₹${a.toFixed(0)}`;
}
export const num = (v: number, isMoney?: boolean, unit?: string) => isMoney ? money(v) : `${Number.isInteger(v) ? v.toLocaleString('en-IN') : v.toLocaleString('en-IN', { maximumFractionDigits: 1 })}${unit ?? ''}`;
const niceMax = (m: number) => { if (m <= 0) return 1; const p = 10 ** Math.floor(Math.log10(m)), f = m / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; };

type Series = { key: string; label: string; values: number[]; money?: boolean };
const NoData = ({ text = 'No data in this period' }: { text?: string }) => <div className="chart-empty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={text} /></div>;
const Legend = ({ items }: { items: { label: string; color: string; value?: ReactNode }[] }) =>
  <div className="chart-legend">{items.map(x => <span key={x.label}><i style={{ background: x.color }} />{x.label}{x.value !== undefined && <b>{x.value}</b>}</span>)}</div>;

/** Vertical grouped bars over months / days. */
export function ColumnChart({ labels, series, money: isMoney, unit }: { labels: string[]; series: Series[]; money?: boolean; unit?: string }) {
  const all = series.flatMap(s => s.values), max = niceMax(Math.max(0, ...all));
  if (!all.some(Boolean)) return <NoData />;
  const W = 560, H = 220, L = 52, B = 26, T = 10, cw = (W - L - 8) / labels.length, bw = Math.min(26, (cw - 10) / series.length);
  const m = isMoney ?? series.some(s => s.money);
  return <div className="chart"><svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={series.map(s => s.label).join(', ')}>
    {[0, .25, .5, .75, 1].map(f => { const y = T + (H - T - B) * (1 - f); return <g key={f}><line x1={L} x2={W - 4} y1={y} y2={y} className="chart-grid" /><text x={L - 6} y={y + 3} className="chart-axis" textAnchor="end">{num(max * f, m, unit)}</text></g>; })}
    {labels.map((lb, i) => <g key={lb + i}>
      {series.map((s, j) => { const v = s.values[i] ?? 0, h = (H - T - B) * v / max, x = L + i * cw + (cw - bw * series.length) / 2 + j * bw;
        return <rect key={s.key} x={x} y={H - B - h} width={Math.max(bw - 3, 2)} height={h} rx={3} fill={PALETTE[j % PALETTE.length]}><title>{`${s.label} · ${lb}: ${num(v, m, unit)}`}</title></rect>; })}
      {(labels.length <= 8 || i % Math.ceil(labels.length / 7) === 0) && <text x={L + i * cw + cw / 2} y={H - 8} className="chart-axis" textAnchor="middle">{lb}</text>}
    </g>)}
  </svg>{series.length > 1 && <Legend items={series.map((s, j) => ({ label: s.label, color: PALETTE[j % PALETTE.length], value: num(s.values.reduce((a, b) => a + b, 0), m, unit) }))} />}</div>;
}

/** Area/line trend over days. */
export function TrendChart({ labels, series, unit }: { labels: string[]; series: Series[]; unit?: string }) {
  const all = series.flatMap(s => s.values), max = niceMax(Math.max(0, ...all));
  if (!all.some(Boolean)) return <NoData />;
  const W = 560, H = 220, L = 44, B = 26, T = 10, step = (W - L - 12) / Math.max(1, labels.length - 1);
  const pt = (v: number, i: number) => [L + i * step, T + (H - T - B) * (1 - v / max)];
  return <div className="chart"><svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={series.map(s => s.label).join(', ')}>
    {[0, .5, 1].map(f => { const y = T + (H - T - B) * (1 - f); return <g key={f}><line x1={L} x2={W - 4} y1={y} y2={y} className="chart-grid" /><text x={L - 6} y={y + 3} className="chart-axis" textAnchor="end">{num(max * f, false, unit)}</text></g>; })}
    {series.map((s, j) => { const c = PALETTE[j % PALETTE.length], pts = s.values.map((v, i) => pt(v, i)), line = pts.map(p => p.join(',')).join(' ');
      return <g key={s.key}>{j === 0 && <polygon points={`${L},${H - B} ${line} ${L + (labels.length - 1) * step},${H - B}`} fill={c} opacity={.1} />}
        <polyline points={line} fill="none" stroke={c} strokeWidth={2.2} strokeLinejoin="round" />
        {pts.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={3} fill="#fff" stroke={c} strokeWidth={1.6}><title>{`${s.label} · ${labels[i]}: ${num(s.values[i], false, unit)}`}</title></circle>)}</g>; })}
    {labels.map((lb, i) => i % Math.ceil(labels.length / 7) === 0 && <text key={lb} x={L + i * step} y={H - 8} className="chart-axis" textAnchor="middle">{lb}</text>)}
  </svg><Legend items={series.map((s, j) => ({ label: s.label, color: PALETTE[j % PALETTE.length], value: num(s.values.reduce((a, b) => a + b, 0), false, unit) }))} /></div>;
}

/** Donut with centre total and a value legend. */
export function DonutChart({ data, unit, money: isMoney }: { data: { label: string; value: number }[]; unit?: string; money?: boolean }) {
  const rows = data.filter(d => d.value > 0), total = rows.reduce((a, b) => a + b.value, 0);
  if (!total) return <NoData />;
  const R = 62, r = 40, C = 80; let a0 = -Math.PI / 2;
  const arc = (v: number) => { const a1 = a0 + 2 * Math.PI * v / total, large = a1 - a0 > Math.PI ? 1 : 0;
    const p = (rad: number, a: number) => `${C + rad * Math.cos(a)},${C + rad * Math.sin(a)}`;
    const d = v === total ? `M ${C} ${C - R} A ${R} ${R} 0 1 1 ${C - .01} ${C - R} L ${C - .01} ${C - r} A ${r} ${r} 0 1 0 ${C} ${C - r} Z`
      : `M ${p(R, a0)} A ${R} ${R} 0 ${large} 1 ${p(R, a1)} L ${p(r, a1)} A ${r} ${r} 0 ${large} 0 ${p(r, a0)} Z`;
    a0 = a1; return d; };
  return <div className="chart chart-donut"><svg viewBox="0 0 160 160" role="img" aria-label={rows.map(d => `${human(d.label)} ${d.value}`).join(', ')}>
    {rows.map((d, i) => <path key={d.label} d={arc(d.value)} fill={colorOf(d.label, i)}><title>{`${human(d.label)}: ${num(d.value, isMoney, unit)} (${Math.round(100 * d.value / total)}%)`}</title></path>)}
    <text x={C} y={C - 2} textAnchor="middle" className="donut-total">{num(total, isMoney, unit)}</text><text x={C} y={C + 14} textAnchor="middle" className="chart-axis">total</text>
  </svg><Legend items={rows.map((d, i) => ({ label: human(d.label), color: colorOf(d.label, i), value: `${num(d.value, isMoney, unit)} · ${Math.round(100 * d.value / total)}%` }))} /></div>;
}

/** Horizontal bars for categories (departments, severities, ageing buckets). */
export function BarList({ data, money: isMoney, unit }: { data: { label: string; value: number }[]; money?: boolean; unit?: string }) {
  const max = Math.max(0, ...data.map(d => d.value));
  if (!max) return <NoData />;
  return <div className="chart-bars">{data.map((d, i) => <div key={d.label} className="chart-bar-row" title={`${human(d.label)}: ${num(d.value, isMoney, unit)}`}>
    <span className="chart-bar-label">{human(d.label)}</span>
    <span className="chart-bar-track"><span style={{ width: `${d.value > 0 ? Math.max(2, 100 * d.value / max) : 0}%`, background: colorOf(d.label, i) }} /></span>
    <b>{num(d.value, isMoney, unit)}</b></div>)}</div>;
}

/** Renders one chart spec from /dashboard/role. */
export function ChartSpec({ spec }: { spec: any }) {
  if (spec.type === 'donut') return <DonutChart data={spec.data ?? []} unit={spec.unit} money={spec.money} />;
  if (spec.type === 'line') return <TrendChart labels={spec.days ?? spec.months ?? []} series={spec.series ?? []} unit={spec.unit} />;
  if (spec.series) return <ColumnChart labels={spec.months ?? spec.days ?? []} series={spec.series} money={spec.money} unit={spec.unit} />;
  return <BarList data={spec.data ?? []} money={spec.money} unit={spec.unit} />;
}
