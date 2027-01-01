import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Bar } from '../components/Bar';
import { PaceChart } from '../components/PaceChart';
import { Failed, Loading } from '../components/Status';
import { changes, cumulative, dayNumber, isOver, limits, stillDue, sum } from '../data/month';
import type { Limit } from '../data/month';
import { useBudgets, useFixedExpenses, useMonthExpenses, useYearTotals } from '../data/queries';
import { addMonths, capital, currentMonth, daysIn, formatCurrency, formatRound, monthName, shortDay, today } from '../utils/formatters';

const LimitRow: React.FC<{ row: Limit }> = ({ row }) => (
  <div className="flex flex-col gap-1.5">
    <div className="flex justify-between gap-3">
      <span className="font-medium">{row.name}</span>
      {isOver(row)
        ? <span className="g-money g-alert font-semibold">{formatRound(row.spent - row.limit)} de más</span>
        : <span className="g-money"><strong className="font-semibold">{formatRound(row.limit - row.spent)}</strong> <span className="g-muted">libres</span></span>}
    </div>
    <Bar spent={row.spent} limit={row.limit} over={isOver(row)} />
    <div className="g-note">{formatRound(row.spent)} de {formatRound(row.limit)}</div>
  </div>
);

/** What the numbers say, in one sentence. */
function limitsTitle(rows: Limit[]): string {
  const over = rows.filter(isOver);
  if (over.length === 1) return `${over[0].name}: ${formatRound(over[0].spent - over[0].limit)} por encima del límite`;
  if (over.length > 1) return `${over.length} categorías por encima de su límite`;
  return 'Todo dentro del presupuesto';
}

const Dashboard: React.FC = () => {
  const month = currentMonth();
  const previous = addMonths(month, -1);
  const day = Number(today().slice(8));
  const days = daysIn(month);
  const [asTable, setAsTable] = useState(false);

  const expensesQuery = useMonthExpenses(month);
  const previousQuery = useMonthExpenses(previous);
  const budgetsQuery = useBudgets();
  const fixedQuery = useFixedExpenses();
  const yearQuery = useYearTotals(month);
  const queries = [expensesQuery, previousQuery, budgetsQuery, fixedQuery, yearQuery];

  if (queries.some((q) => q.isError && !q.data)) {
    return <Failed what="tu mes" retry={() => queries.filter((q) => q.isError).forEach((q) => q.refetch())} />;
  }
  if (!expensesQuery.data || !previousQuery.data || !budgetsQuery.data || !fixedQuery.data || !yearQuery.data) return <Loading />;

  const expenses = expensesQuery.data.filter((e) => dayNumber(e) <= day);
  const spent = sum(expenses);
  const rows = limits(expenses, budgetsQuery.data);
  const budget = rows.reduce((total, row) => total + row.limit, 0);
  const due = stillDue(fixedQuery.data, expensesQuery.data.filter((e) => dayNumber(e) > day));
  const dueTotal = (due ?? []).reduce((total, d) => total + d.amount, 0);
  const left = budget - spent - dueTotal;
  const daysLeft = days - day;

  const names = { now: capital(monthName(month)), before: capital(monthName(previous)) };
  const pace = cumulative(expenses, day);
  const paceBefore = cumulative(previousQuery.data, daysIn(previous));
  const sameDay = previousQuery.data.filter((e) => dayNumber(e) <= day);
  const difference = Math.round(spent - sum(sameDay));
  const moved = changes(expenses, sameDay);
  const tableDays = [...new Set([1, 5, 10, 15, 20, 25, days, day])].filter((d) => d <= Math.max(day, daysIn(previous))).sort((a, b) => a - b);

  const year = yearQuery.data;
  const highest = year.reduce((best, m) => (m.total > best.total ? m : best), year[0]);
  const monthWord = monthName(previous).split(' ')[0];

  return (
    <>
      <section className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4 pb-2">
        <div className="flex-[1_1_460px]">
          <p className="g-muted m-0 font-medium">{names.now}, día {day} de {days}</p>
          {budget > 0 ? (
            <>
              <h1 className="g-hero mt-1!">
                {left >= 0 ? <>Te quedan <span className="g-money">{formatRound(left)}</span></> : <>Te has pasado <span className="g-money">{formatRound(-left)}</span></>}
                <span className="max-md:hidden"> {left >= 0 ? 'hasta fin de mes' : 'este mes'}</span>
              </h1>
              <p className="g-muted mt-3 mb-0 max-w-[56ch] md:text-[17px]">
                {left > 0 && daysLeft > 0 && `Unos ${formatRound(left / daysLeft)} al día. `}
                {dueTotal > 0 && `Ya he descontado ${formatRound(dueTotal)} de gastos fijos que faltan por cobrar.`}
              </p>
            </>
          ) : (
            <>
              <h1 className="g-hero mt-1!">Llevas <span className="g-money">{formatRound(spent)}</span></h1>
              <p className="g-muted mt-3 mb-0 max-w-[56ch] md:text-[17px]"><Link to="/plan" className="font-semibold text-accent">Pon un límite por categoría</Link> y te diré cuánto te queda.</p>
            </>
          )}
        </div>
        {budget > 0 && (
          <dl className="m-0 flex gap-8">
            <div><dt className="g-muted">Llevas</dt><dd className="g-money m-0 text-[26px] font-semibold tracking-tight">{formatRound(spent)}</dd></div>
            <div><dt className="g-muted">Presupuesto</dt><dd className="g-money m-0 text-[26px] font-semibold tracking-tight">{formatRound(budget)}</dd></div>
          </dl>
        )}
      </section>

      <div className="g-row">
        <section className="g-card g-main">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 pb-3">
            <div>
              <h2 className="g-heading">
                {difference === 0 ? `Vas igual que en ${monthWord}` : `Vas ${formatRound(Math.abs(difference))} por ${difference < 0 ? 'debajo' : 'encima'} de ${monthWord}`}
              </h2>
              <p className="g-muted m-0">Gasto acumulado, día a día</p>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <div className="g-key"><span><i />{names.now}</span><span><i style={{ background: 'var(--previous)' }} />{names.before}</span></div>
              <button type="button" className="g-button" onClick={() => setAsTable(!asTable)}>{asTable ? 'Ver gráfico' : 'Ver tabla'}</button>
            </div>
          </div>
          {asTable ? (
            <table className="g-table">
              <thead><tr><th scope="col">Día</th><th scope="col" className="g-end">{names.now}</th><th scope="col" className="g-end">{names.before}</th></tr></thead>
              <tbody>
                {tableDays.map((d) => (
                  <tr key={d}>
                    <th scope="row">{d}</th>
                    <td className="g-end g-money">{d <= day ? formatRound(pace[d - 1]) : '–'}</td>
                    <td className="g-end g-money">{d <= paceBefore.length ? formatRound(paceBefore[d - 1]) : '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <PaceChart now={pace} before={paceBefore} days={Math.max(days, paceBefore.length)} budget={budget} names={names} />}
        </section>

        <section className="g-card g-side flex flex-col gap-[18px]">
          <div>
            <h2 className="g-heading">Qué ha cambiado</h2>
            <p className="g-muted m-0">Frente al {Math.min(day, daysIn(previous))} de {monthWord}</p>
          </div>
          {moved.length === 0 && <p className="g-muted m-0">Nada que destacar todavía.</p>}
          {moved.map((c) => (
            <div key={c.name} className="flex items-center gap-3">
              <div className="min-w-0 flex-auto">
                <div className="font-medium">{c.name}</div>
                <div className="g-note">{formatRound(c.before)} → {formatRound(c.now)}</div>
              </div>
              <strong className={`g-money font-semibold ${c.now > c.before ? 'g-alert' : ''}`}>
                {c.now > c.before ? '↑' : '↓'} {formatRound(Math.abs(c.now - c.before))} {c.now > c.before ? 'más' : 'menos'}
              </strong>
            </div>
          ))}
          {due && due.length > 0 && (
            <div className="flex flex-col gap-2.5 border-0 border-t border-solid border-line pt-4">
              <h2 className="g-heading">Por cobrar</h2>
              {due.map((d) => (
                <div key={d.id} className="flex justify-between gap-3">
                  <span>{d.name} <span className="g-muted">· {shortDay(d.day)}</span></span>
                  <span className="g-money">{formatCurrency(d.amount, d.currency)}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      <div className="g-row">
        {budget > 0 && (
          <section className="g-card g-main">
            <div className="flex items-baseline justify-between gap-4 pb-4">
              <h2 className="g-heading">{limitsTitle(rows)}</h2>
              <Link to="/plan" className="shrink-0 font-semibold text-accent">Ver plan</Link>
            </div>
            <div className="grid grid-cols-[repeat(auto-fit,minmax(min(250px,100%),1fr))] gap-x-8 gap-y-5">
              {rows.filter((r) => r.limit > 0 && r.spent > 0).slice(0, 4).map((row) => <LimitRow key={row.key} row={row} />)}
            </div>
          </section>
        )}
        <section className="g-card g-side flex flex-col justify-between gap-4">
          <div>
            <h2 className="g-heading">Últimos 12 meses</h2>
            <p className="g-muted m-0">{names.now} lleva {formatRound(spent)}. El más caro fue {monthName(highest.month)}</p>
          </div>
          <div className="g-months" role="img" aria-label={year.map((m) => `${monthName(m.month)}: ${formatRound(m.total)}`).join('. ')}>
            {year.map((m) => (
              <div key={m.month} title={`${capital(monthName(m.month))}: ${formatRound(m.total)}`}>
                <i data-on={m.month === month} style={{ height: highest.total ? (m.total / highest.total) * 104 : 0 }}>
                  {m === highest && m.total > 0 && <b>{formatRound(m.total)}</b>}
                </i>
                <span>{monthName(m.month).charAt(0).toUpperCase()}</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </>
  );
};

export default Dashboard;
