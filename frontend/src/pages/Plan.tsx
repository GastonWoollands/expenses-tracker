import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Bar } from '../components/Bar';
import { Dialog } from '../components/Dialog';
import { useNotify } from '../components/Snackbar';
import { Failed, Loading } from '../components/Status';
import { FixedExpenseForm } from '../components/FixedExpenseForm';
import { ALL_CATEGORIES, categoryName, getCategoryKeyFromName } from '../config/categories';
import { analyse } from '../data/analysis';
import { isOver, limits } from '../data/month';
import type { Limit } from '../data/month';
import { useBudgets, useFixedChanges, useFixedExpenses, useIncome, useMonthExpenses, useSaveIncome, useSaveLimit, useYearExpenses } from '../data/queries';
import { useMediaQuery } from '../hooks/useMediaQuery';
import type { FixedExpense } from '../services/api';
import { capital, currentMonth, formatCurrency, formatRound, parseAmount, shortDay } from '../utils/formatters';

const FAILED = 'No se ha podido guardar. Vuelve a intentarlo.';
const WEEK = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
const written = (amount: number) => (amount ? String(amount).replace('.', ',') : '');

function frequency(f: FixedExpense): string {
  if (f.fixed_interval === 'daily') return 'Cada día';
  if (f.fixed_interval === 'weekly') return `Cada ${WEEK[f.day_of_week ?? 0]}`;
  if (f.fixed_interval === 'yearly') return 'Cada año';
  return `Cada mes, día ${f.day_of_month}`;
}

const left = (r: Limit) => (r.limit === 0 ? 'Sin límite' : isOver(r) ? `${formatRound(r.spent - r.limit)} de más` : `Quedan ${formatRound(r.limit - r.spent)}`);

/** On a phone, a limit is changed in a sheet, next to what helps to decide it. */
const LimitDialog: React.FC<{ row: Limit; onSave: (amount: number) => void; onClose: () => void }> = ({ row, onSave, onClose }) => {
  const [text, setText] = useState(written(row.limit));
  const [error, setError] = useState('');
  const year = useYearExpenses().data;
  // Worked out like in Análisis, so that both screens say the same.
  const past = year && analyse(year, currentMonth(), 12, Infinity);
  const mean = past?.categories.filter((c) => getCategoryKeyFromName(c.key) === row.key).reduce((total, c) => total + c.mean, 0);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const amount = text.trim() === '' ? 0 : parseAmount(text);
    if (amount === null) return setError('Escribe un importe, como 200 o 85,50.');
    onSave(amount);
  };

  return (
    <Dialog title={row.name} onClose={onClose}>
      <form className="flex flex-col gap-4" onSubmit={submit}>
        <div>
          <label className="g-label" htmlFor="limit">Límite de cada mes, en euros</label>
          <input id="limit" className="g-input" inputMode="decimal" autoComplete="off" placeholder="Sin límite" value={text} aria-describedby="limit-error" aria-invalid={!!error} onChange={(e) => { setText(e.target.value); setError(''); }} />
          <p id="limit-error" role="alert" className="g-alert m-0">{error}</p>
        </div>
        <p className="g-muted m-0">Llevas {formatRound(row.spent)} este mes.{past && past.complete.length > 0 && ` Tu media es de ${formatRound(mean ?? 0)}.`}</p>
        <button type="submit" className="g-button g-primary">Guardar</button>
      </form>
    </Dialog>
  );
};

/** Saves when the person leaves the field or presses Enter. Esc brings back what there was. */
const LimitInput: React.FC<{ row: Limit; focus: boolean; onSave: (amount: number) => void }> = ({ row, focus, onSave }) => {
  const [text, setText] = useState<string | null>(null);
  const amount = text === null ? row.limit : text.trim() === '' ? 0 : parseAmount(text);

  return (
    <input
      className="g-input g-limit" inputMode="decimal" autoFocus={focus} aria-label={`Límite de ${row.name}, en euros`}
      aria-invalid={amount === null} placeholder="Sin límite" value={text ?? written(row.limit)}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => { if (amount !== null) { if (amount !== row.limit) onSave(amount); setText(null); } }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') e.currentTarget.blur();
        if (e.key === 'Escape') setText(null);
      }}
    />
  );
};

const IncomeDialog: React.FC<{ income: number; onClose: () => void }> = ({ income, onClose }) => {
  const [text, setText] = useState(written(income));
  const [error, setError] = useState('');
  const save = useSaveIncome();

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const amount = parseAmount(text);
    if (amount === null) return setError('Escribe un importe, como 2100 o 2.100,50.');
    save.mutate(amount, { onSuccess: onClose, onError: () => setError(FAILED) });
  };

  return (
    <Dialog title="Ingresos de cada mes" onClose={onClose}>
      <form className="flex flex-col gap-4" onSubmit={submit}>
        <div>
          <label className="g-label" htmlFor="income">Importe, en euros</label>
          <input id="income" className="g-input" inputMode="decimal" autoComplete="off" value={text} aria-describedby="income-error" aria-invalid={!!error} onChange={(e) => { setText(e.target.value); setError(''); }} />
          <p id="income-error" role="alert" className="g-alert m-0 pt-2">{error}</p>
        </div>
        <button type="submit" className="g-button g-primary" disabled={save.isPending}>Guardar</button>
      </form>
    </Dialog>
  );
};

const Plan: React.FC = () => {
  const expensesQuery = useMonthExpenses(currentMonth());
  const budgetsQuery = useBudgets();
  const incomeQuery = useIncome();
  const fixedQuery = useFixedExpenses();
  const saveLimit = useSaveLimit();
  const fixedChanges = useFixedChanges();
  const notify = useNotify();
  const [added, setAdded] = useState<string[]>([]);
  const [changingIncome, setChangingIncome] = useState(false);
  const [form, setForm] = useState<FixedExpense | null>(null);
  const [changing, setChanging] = useState<string | null>(null);
  const phone = useMediaQuery('(max-width: 767px)');
  const [params, setParams] = useSearchParams();
  const onlyFixed = params.get('ver') === 'fijos';

  const queries = [expensesQuery, budgetsQuery, incomeQuery, fixedQuery];
  if (queries.some((q) => q.isError && !q.data)) {
    return <Failed what="tu plan" retry={() => queries.filter((q) => q.isError).forEach((q) => q.refetch())} />;
  }
  if (!expensesQuery.data || !budgetsQuery.data || !incomeQuery.data || !fixedQuery.data) return <Loading blocks={[40, 130, 420]} />;

  // In a fixed order, so that a row does not jump away while its limit is being changed.
  const rows = limits(expensesQuery.data, budgetsQuery.data);
  for (const key of added) {
    if (!rows.some((r) => r.key === key)) rows.push({ key, name: categoryName(ALL_CATEGORIES.find((c) => c.key === key)!.label), spent: 0, limit: 0 });
  }
  rows.sort((a, b) => a.name.localeCompare(b.name, 'es'));
  const others = ALL_CATEGORIES.filter((c) => !rows.some((r) => r.key === c.key)).sort((a, b) => categoryName(a.label).localeCompare(categoryName(b.label), 'es'));

  const budget = rows.reduce((total, r) => total + r.limit, 0);
  const { income } = incomeQuery.data;
  const saved = income - budget;
  const fixed = fixedQuery.data;

  const erase = (f: FixedExpense) => {
    setForm(null); // An open dialog covers the notices.
    fixedChanges.remove.mutate(f.id, {
      onSuccess: () => {
        notify(`${f.description}: ya no se apunta solo`, () => fixedChanges.restore.mutate(f.id, { onError: () => notify(FAILED) }));
      },
      onError: () => notify(FAILED),
    });
  };

  const change = (key: string, amount: number) => saveLimit.mutate({ key, amount }, { onError: () => notify(FAILED) });
  const add = (key: string) => { setAdded([...added, key]); setChanging(key); };
  const row = phone && rows.find((r) => r.key === changing);

  const addCategory = (
    <select className="g-input" aria-label="Añadir una categoría al presupuesto" value="" onChange={(e) => add(e.target.value)}>
      <option value="" disabled>Añadir categoría</option>
      {others.map((c) => <option key={c.key} value={c.key}>{categoryName(c.label)}</option>)}
    </select>
  );
  const addFixed = <Link className="g-button w-full" to="/expenses?repite=mes">Añadir gasto fijo</Link>;

  return (
    <>
      <h1 className="g-title">Plan de cada mes</h1>

      <section className="g-card">
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 pb-4">
          <h2 className="g-heading">
            {income <= 0 ? 'Di cuánto ingresas y verás cuánto puedes ahorrar'
              : saved >= 0 ? `De ${formatRound(income)} de ingresos, ${formatRound(saved)} quedan para ahorrar`
                : `El presupuesto supera tus ingresos en ${formatRound(-saved)}`}
          </h2>
          <button type="button" className="g-button" onClick={() => setChangingIncome(true)}>{income > 0 ? 'Cambiar ingresos' : 'Poner ingresos'}</button>
        </div>
        {income > 0 && (
          <>
            <div role="img" aria-label={`Ingresos de ${formatRound(income)}: ${formatRound(budget)} para gastar y ${formatRound(Math.max(0, saved))} para ahorrar`} className="flex h-7 gap-0.5">
              {budget > 0 && <div className="rounded-[4px] bg-bar" style={{ flex: `${budget} 1 0` }} />}
              {saved > 0 && <div className="rounded-[4px] bg-bar-track" style={{ flex: `${saved} 1 0` }} />}
            </div>
            <div className="g-key pt-2.5">
              <span><i className="size-2.5! rounded-[3px]!" />Presupuesto de gastos: {formatRound(budget)}</span>
              <span><i className="size-2.5! rounded-[3px]! bg-bar-track!" />Para ahorrar: {formatRound(Math.max(0, saved))}</span>
            </div>
          </>
        )}
      </section>

      {phone ? (
        <>
          <div role="group" aria-label="Qué ver" className="flex gap-2">
            <button type="button" className="g-chip" aria-pressed={!onlyFixed} onClick={() => setParams({}, { replace: true })}>Presupuesto</button>
            <button type="button" className="g-chip" aria-pressed={onlyFixed} onClick={() => setParams({ ver: 'fijos' }, { replace: true })}>Gastos fijos</button>
          </div>
          {onlyFixed ? (
            <section aria-label="Gastos fijos">
              <p className="g-muted m-0 pb-2.5">Se apuntan solos el día que toca</p>
              <ul className="m-0 list-none p-0">
                {fixed.map((f) => (
                  <li key={f.id}>
                    <button type="button" className="g-item" onClick={() => setForm(f)}>
                      <span className="min-w-0"><span className="block font-semibold">{capital(f.description || categoryName(f.category_name))}</span><span className="g-note block">{frequency(f)}{f.next_due && `. Próximo: ${shortDay(f.next_due)}`}</span></span>
                      <span className="g-money font-semibold">{formatCurrency(f.amount, f.currency)}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <div className="pt-3">{addFixed}</div>
            </section>
          ) : (
            <section aria-label="Presupuesto por categoría">
              <ul className="m-0 list-none p-0">
                {rows.map((r) => (
                  <li key={r.key}>
                    <button type="button" className="g-item g-item-limit" onClick={() => setChanging(r.key)}>
                      <span className="flex justify-between gap-3 font-semibold"><span>{r.name}</span><span className={`g-money ${isOver(r) ? 'g-alert' : ''}`}>{left(r)}</span></span>
                      <Bar spent={r.spent} limit={r.limit} over={isOver(r)} />
                      <span className="g-note">{r.limit ? `${formatRound(r.spent)} de ${formatRound(r.limit)}` : `${formatRound(r.spent)} gastados`}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <div className="pt-3">{addCategory}</div>
            </section>
          )}
        </>
      ) : (
        <div className="g-row items-start">
          <section className="g-card g-card-table g-main">
            <h2 className="g-heading pb-2">Presupuesto por categoría</h2>
            {rows.length > 0 && (
              <table className="g-table">
                <thead>
                  <tr>
                    <th scope="col">Categoría</th>
                    <th scope="col" className="w-[24%]">Usado</th>
                    <th scope="col" className="g-end">Gastado</th>
                    <th scope="col" className="g-end">Límite, €</th>
                    <th scope="col" className="g-end">Queda</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.key}>
                      <th scope="row" className="font-medium!">{r.name}</th>
                      <td><Bar spent={r.spent} limit={r.limit} over={isOver(r)} /></td>
                      <td className="g-end g-money">{formatRound(r.spent)}</td>
                      <td className="g-end">
                        <LimitInput row={r} focus={added.at(-1) === r.key} onSave={(amount) => change(r.key, amount)} />
                      </td>
                      <td className={`g-end g-money font-semibold! ${isOver(r) ? 'g-alert' : ''}`}>
                        {r.limit === 0 ? '–' : isOver(r) ? `${formatRound(r.spent - r.limit)} de más` : formatRound(r.limit - r.spent)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="g-more">{addCategory}</div>
          </section>

          <section className="g-card g-card-table g-side">
            <div className="pb-2">
              <h2 className="g-heading">Gastos fijos</h2>
              <p className="g-muted m-0">Se apuntan solos el día que toca</p>
            </div>
            {fixed.length > 0 && (
              <table className="g-table">
                <thead><tr><th scope="col">Gasto</th><th scope="col" className="w-px">Próximo</th><th scope="col" className="g-end w-px">Importe</th></tr></thead>
                <tbody>
                  {fixed.map((f) => (
                    <tr key={f.id}>
                      <th scope="row">
                        <button type="button" className="g-pick" onClick={() => setForm(f)}>{capital(f.description || categoryName(f.category_name))}</button>
                        <div className="g-note">{frequency(f)}</div>
                      </th>
                      <td className="g-muted whitespace-nowrap">{f.next_due ? shortDay(f.next_due) : '–'}</td>
                      <td className="g-end g-money font-semibold!">{formatCurrency(f.amount, f.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="g-more">{addFixed}</div>
          </section>
        </div>
      )}

      {changingIncome && <IncomeDialog income={income} onClose={() => setChangingIncome(false)} />}
      {row && <LimitDialog key={row.key} row={row} onClose={() => setChanging(null)} onSave={(amount) => { change(row.key, amount); setChanging(null); }} />}
      {form && (
        <Dialog title="Editar gasto fijo" full onClose={() => setForm(null)}>
          <FixedExpenseForm
            fixedExpense={form}
            onDelete={() => erase(form)}
            onSubmit={async (data) => {
              await fixedChanges.update.mutateAsync({ id: form.id, data });
              setForm(null);
              notify('Gasto fijo guardado');
            }}
          />
        </Dialog>
      )}
    </>
  );
};

export default Plan;
