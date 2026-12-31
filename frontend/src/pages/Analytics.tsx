import React, { useState } from 'react';
import { ChevronLeft } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Failed, Loading } from '../components/Status';
import { analyse } from '../data/analysis';
import { useYearExpenses } from '../data/queries';
import { capital, currentMonth, formatRound, monthName, shortMonth } from '../utils/formatters';

const Analytics: React.FC = () => {
  const { data, isError, refetch } = useYearExpenses();
  const [count, setCount] = useState(12);
  const [category, setCategory] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);

  if (isError && !data) return <Failed what="el análisis" retry={refetch} />;
  if (!data) return <Loading blocks={[60, 420, 200]} />;

  const month = currentMonth();
  const { months, complete, all, categories, fixed, places } = analyse(data, month, count);
  const chosen = categories.find((c) => c.key === category);
  const series = chosen ?? all;
  const highest = complete.reduce((best, i) => (series.totals[i] > series.totals[best] ? i : best), complete[0] ?? count - 1);
  const same = complete.every((i) => Math.round(series.totals[i]) === Math.round(series.totals[highest]));
  const selected = picked && months.includes(picked) ? months.indexOf(picked) : highest;
  const top = Math.max(...series.totals, 1);
  const variable = all.mean - fixed.mean;
  const perMonth = complete.length ? 'al mes' : 'este mes';

  const pickCategory = (key: string | null) => { setCategory(key === category ? null : key); setPicked(null); };

  return (
    <>
      <Link to="/account" className="g-back"><ChevronLeft size={18} aria-hidden />Cuenta</Link>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <h1 className="g-title">{complete.length ? `Gastas unos ${formatRound(all.mean)} al mes` : `Llevas ${formatRound(all.mean)} este mes`}</h1>
          <p className="g-muted m-0 pt-1">{complete.length ? `Sin contar ${monthName(month)}, que no ha terminado` : 'La media saldrá cuando termine tu primer mes'}</p>
        </div>
        <div role="group" aria-label="Periodo" className="flex gap-2">
          {[6, 12].map((n) => <button key={n} type="button" className="g-chip" aria-pressed={count === n} onClick={() => { setCount(n); setPicked(null); }}>{n} meses</button>)}
        </div>
      </div>

      <div className="g-row">
        <section className="g-card g-main">
          <div className="flex min-h-12 items-center justify-between gap-3">
            <div>
              <h2 className="g-heading">
                {chosen ? `${chosen.name}: ${formatRound(chosen.mean)} ${perMonth}` : complete.length > 1 ? `El mes más caro fue ${monthName(months[highest])}` : 'Mes a mes'}
              </h2>
              <p className="g-muted m-0">
                {complete.length < 2 ? 'Con más meses podrás comparar'
                  : same ? 'Igual todos los meses'
                    : chosen ? `El más alto, ${monthName(months[highest])}` : `${formatRound(series.totals[highest] - series.mean)} por encima de la media`}
              </p>
            </div>
            {chosen && <button type="button" className="g-button shrink-0" onClick={() => pickCategory(null)}>Ver todo</button>}
          </div>
          <div className="g-bars">
            {complete.length > 1 && <div className="g-mean" style={{ bottom: `calc(var(--names) + (100% - var(--names)) * ${series.mean / top})` }} />}
            {months.map((m, i) => (
              <button
                key={m} type="button" aria-pressed={i === selected} title={`${capital(monthName(m))}: ${formatRound(series.totals[i])}`} onClick={() => setPicked(m)}
              >
                <span className="sr-only">{capital(monthName(m))}: {formatRound(series.totals[i])}</span>
                <span aria-hidden="true" className="g-column">
                  <i data-now={m === month} style={{ height: `${(series.totals[i] / top) * 100}%` }}>{i === selected && <b>{formatRound(series.totals[i])}</b>}</i>
                </span>
                <span aria-hidden="true">{count > 6 ? capital(shortMonth(m)).charAt(0) : shortMonth(m)}</span>
              </button>
            ))}
          </div>
          <div className="g-key pt-3">
            <span>Toca un mes para ver su importe</span>
            {complete.length > 1 && <span><i className="h-0! rounded-none! border-0 border-t-[1.5px] border-dashed border-muted bg-transparent!" />Media</span>}
            <span><i className="size-2.5! rounded-[3px]!" />{capital(monthName(month))}, hasta hoy</span>
          </div>
        </section>

        <section className="g-card g-side">
          <h2 className="g-heading">En qué se va{complete.length > 0 && ', de media al mes'}</h2>
          <p className="g-muted m-0 pb-2">{categories.length ? 'Toca una categoría para ver sus meses' : 'Aún no hay gastos en estos meses.'}</p>
          <div className="-mx-2.5">
            {categories.map((c) => (
              <button key={c.key} type="button" className="g-share" aria-pressed={c.key === category} onClick={() => pickCategory(c.key)}>
                <span className="flex justify-between gap-3">
                  <span className="font-medium">{c.name}</span>
                  <span className="g-money"><strong className="font-semibold">{formatRound(c.mean)}</strong> <span className="g-muted">{Math.round((c.mean / all.mean) * 100)} %</span></span>
                </span>
                <i aria-hidden="true" style={{ width: `${(c.mean / Math.max(...categories.map((x) => x.mean))) * 100}%` }} />
              </button>
            ))}
          </div>
        </section>
      </div>

      {categories.length > 0 && (
        <div className="g-row items-start">
          <section className="g-card flex-[1_1_min(420px,100%)]">
            <h2 className="g-heading">{fixed.mean > 0 ? `${formatRound(fixed.mean)} ${perMonth} ya están comprometidos` : 'Todo lo decides tú'}</h2>
            <p className="g-muted m-0 pb-3.5">Gastos fijos frente a lo que decides cada mes</p>
            <div aria-hidden="true" className="flex h-7 gap-0.5">
              {fixed.mean > 0 && <div className="rounded-[4px] bg-bar" style={{ flex: `${fixed.mean} 1 0` }} />}
              {variable > 0 && <div className="rounded-[4px] bg-bar-track" style={{ flex: `${variable} 1 0` }} />}
            </div>
            <div className="g-key pt-2.5">
              <span><i className="size-2.5! rounded-[3px]!" />Fijo: {formatRound(fixed.mean)}</span>
              <span><i className="size-2.5! rounded-[3px]! bg-bar-track!" />Variable: {formatRound(variable)}</span>
            </div>
          </section>
          {places.length > 0 && (
            <section className="g-card flex-[1_1_min(420px,100%)]">
              <h2 className="g-heading">Donde más gastas</h2>
              <p className="g-muted m-0 pb-1.5">Sin gastos fijos, en {count} meses</p>
              <ul className="m-0 list-none p-0">
                {places.map((p) => (
                  <li key={p.name} className="g-line">
                    <span className="min-w-0 [overflow-wrap:anywhere]"><span className="font-semibold">{capital(p.name)}</span> <span className="g-muted">{p.times} {p.times === 1 ? 'vez' : 'veces'}</span></span>
                    <span className="g-money font-semibold">{formatRound(p.total)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </>
  );
};

export default Analytics;
