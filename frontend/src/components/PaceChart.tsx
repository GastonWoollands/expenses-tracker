import React, { useState } from 'react';
import { formatRound } from '../utils/formatters';

interface Props {
  /** Spent up to each day, from day 1 to today (or to the end of the month). */
  now: number[];
  before: number[];
  days: number;
  budget: number;
  names: { now: string; before: string };
}

/** Round step that leaves about three lines. */
function step(top: number): number {
  const size = 10 ** Math.floor(Math.log10(top / 3));
  return [1, 2, 5, 10].map((n) => n * size).find((n) => top / n <= 4) ?? 10 * size;
}

/** Spending of the month, added up day by day, over the previous one and the budget. */
export const PaceChart: React.FC<Props> = ({ now, before, days, budget, names }) => {
  const [day, setDay] = useState<number | null>(null);
  const top = Math.max(budget, now.at(-1) ?? 0, before.at(-1) ?? 0, 10) * 1.07;
  const x = (d: number) => ((d - 0.5) / days) * 100;
  const y = (value: number) => 100 - (value / top) * 100;
  const line = (values: number[]) => values.map((v, i) => `${i ? 'L' : 'M'}${x(i + 1).toFixed(2)} ${y(v).toFixed(2)}`).join(' ');
  const gap = step(top);
  const ticks = Array.from({ length: Math.floor(top / gap) + 1 }, (_, i) => i * gap);
  const today = now.length;
  const spent = now.at(-1) ?? 0;

  const point = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setDay(Math.min(days, Math.max(1, Math.ceil(((event.clientX - box.left) / box.width) * days))));
  };

  return (
    <div className="g-plot" onPointerMove={point} onPointerDown={point} onPointerLeave={(e) => { if (e.pointerType === 'mouse') setDay(null); }}>
      {ticks.map((t) => (
        <React.Fragment key={t}>
          <div className="g-grid" style={{ top: `${y(t)}%` }} />
          <span className="g-tick" style={{ right: 'calc(100% + 8px)', top: `${y(t)}%`, transform: 'translateY(-50%)' }}>{t.toLocaleString('es-ES', { useGrouping: 'always' as unknown as boolean })}</span>
        </React.Fragment>
      ))}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`Gasto acumulado: ${formatRound(spent)} el día ${today} en ${names.now}, frente a ${formatRound(before[Math.min(today, before.length) - 1] ?? 0)} en ${names.before}`}>
        <path d={`${line(now)} L${x(today)} 100 L${x(1)} 100 Z`} style={{ fill: 'var(--bar)', opacity: 0.1 }} />
        <path d={line(before)} fill="none" vectorEffect="non-scaling-stroke" style={{ stroke: 'var(--previous)', strokeWidth: 2, strokeLinejoin: 'round' }} />
        <path d={line(now)} fill="none" vectorEffect="non-scaling-stroke" style={{ stroke: 'var(--bar)', strokeWidth: 2.5, strokeLinejoin: 'round', strokeLinecap: 'round' }} />
      </svg>
      {budget > 0 && (
        <>
          <div style={{ left: 0, right: 0, top: `${y(budget)}%`, borderTop: '1.5px dashed var(--muted)' }} />
          <span className="g-tick" style={{ left: 0, top: `${y(budget)}%`, transform: 'translateY(-100%)', paddingBottom: 3 }}>Presupuesto {formatRound(budget)}</span>
        </>
      )}
      <div style={{ left: `${x(today)}%`, top: `${y(spent)}%`, width: 11, height: 11, borderRadius: '50%', background: 'var(--bar)', border: '2px solid var(--surface)', transform: 'translate(-50%, -50%)' }} />
      {[1, 8, 15, 22, 29].filter((d) => d <= days).map((d) => (
        <span key={d} className="g-tick" style={{ left: `${x(d)}%`, top: '100%', paddingTop: 6, transform: 'translateX(-50%)' }}>{d}</span>
      ))}
      {day && (
        <>
          <div style={{ top: 0, bottom: 0, left: `${x(day)}%`, borderLeft: '1px solid var(--muted)', pointerEvents: 'none' }} />
          <div className="g-tip" style={{ bottom: 12, left: `${x(day)}%`, transform: day > days / 2 ? 'translateX(calc(-100% - 10px))' : 'translateX(10px)' }}>
            <strong>Día {day}</strong>
            <div>{names.now}: {day <= today ? formatRound(now[day - 1]) : 'aún no'}</div>
            <div>{names.before}: {day <= before.length ? formatRound(before[day - 1]) : 'sin día'}</div>
          </div>
        </>
      )}
    </div>
  );
};
