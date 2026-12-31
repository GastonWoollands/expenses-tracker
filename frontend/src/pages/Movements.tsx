import React, { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ChevronLeft, ChevronRight, Download } from 'lucide-react';
import { Dialog } from '../components/Dialog';
import { useNotify } from '../components/Snackbar';
import { Failed, Loading } from '../components/Status';
import { CategorySelect } from '../components/CategorySelect';
import { ExpenseForm } from '../components/ExpenseForm';
import { categoryName } from '../config/categories';
import { sum, toCsv } from '../data/month';
import { useExpenseChanges, useMonthExpenses, useSaveExpense } from '../data/queries';
import { useMediaQuery } from '../hooks/useMediaQuery';
import type { Expense } from '../services/api';
import { addMonths, capital, currentMonth, dayOf, formatCurrency, longDay, monthName, shortDay } from '../utils/formatters';

const FIRST = 11;
const FAILED = 'No se ha podido guardar. Vuelve a intentarlo.';
const plain = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

const Movements: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const asked = params.get('mes') ?? '';
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(asked) ? asked : currentMonth();
  const phone = useMediaQuery('(max-width: 767px)');
  const wide = useMediaQuery('(min-width: 1024px)');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<Expense | null>(null);
  const { data, isError, refetch } = useMonthExpenses(month);
  const { update, remove, restore } = useExpenseChanges();
  const save = useSaveExpense();
  const notify = useNotify();

  const categories = useMemo(() => {
    const totals = new Map<string, number>();
    for (const e of data ?? []) totals.set(e.category, (totals.get(e.category) ?? 0) + e.amount);
    return [...totals].sort((a, b) => b[1] - a[1]).map(([stored]) => stored);
  }, [data]);

  const found = useMemo(() => {
    const words = plain(search.trim());
    return (data ?? []).filter((e) =>
      (!category || e.category === category) && (!words || plain(`${e.description} ${categoryName(e.category)}`).includes(words)));
  }, [data, search, category]);

  const go = (to: string) => {
    setParams(to === currentMonth() ? {} : { mes: to });
    setSelected(null);
    setCategory(null);
    setShowAll(false);
  };

  // An open dialog covers the notices, and with them «Deshacer»: on small screens it closes first.
  const uncover = () => { if (!wide) setSelected(null); };

  const recategorize = (expense: Expense, stored: string) => {
    uncover();
    update.mutate({ id: expense.id, changes: { category: stored } }, {
      onSuccess: () => notify(`${expense.description}: ahora en ${categoryName(stored)}`, () =>
        update.mutate({ id: expense.id, changes: { category: expense.category } }, { onError: () => notify(FAILED) })),
      onError: () => notify(FAILED),
    });
  };

  const erase = (expense: Expense) => {
    uncover();
    remove.mutate(expense.id, {
      onSuccess: () => {
        setSelected(null);
        notify(`${expense.description}, ${formatCurrency(expense.amount, expense.currency)}: borrado`, () =>
          restore.mutate(expense.id, { onError: () => notify(FAILED) }));
      },
      onError: () => notify(FAILED),
    });
  };

  const exportCsv = () => {
    const url = URL.createObjectURL(new Blob([toCsv(found)], { type: 'text/csv;charset=utf-8' }));
    Object.assign(document.createElement('a'), { href: url, download: `guita-${month}.csv` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  if (isError && !data) return <Failed what="los movimientos" retry={refetch} />;

  const expense = data?.find((e) => e.id === selected);
  const shown = showAll ? found : found.slice(0, FIRST);
  const name = monthName(month);
  const next = addMonths(month, 1);

  const detail = expense && (
    <div className="flex flex-col gap-4">
      <div>
        {wide && <h2 className="g-heading [overflow-wrap:anywhere]">{expense.description}</h2>}
        <div className="g-money text-[34px] leading-tight font-bold tracking-tight">{formatCurrency(expense.amount, expense.currency)}</div>
        <div className="g-muted">{longDay(expense.date)}{expense.is_fixed && ' · Gasto fijo'}</div>
      </div>
      <label className="flex flex-col gap-1">
        <span className="g-note">Categoría</span>
        <CategorySelect value={expense.category} disabled={update.isPending} onChange={(stored) => recategorize(expense, stored)} />
      </label>
      <div className="flex gap-2">
        <button type="button" className="g-button g-primary flex-auto" onClick={() => { setEditing(expense); uncover(); }}>Editar</button>
        <button type="button" className="g-button g-danger" disabled={remove.isPending} onClick={() => erase(expense)}>Borrar</button>
      </div>
    </div>
  );

  const byDay = new Map<string, Expense[]>();
  for (const e of shown) byDay.set(dayOf(e.date), [...(byDay.get(dayOf(e.date)) ?? []), e]);

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <h1 className="g-title">{phone ? capital(name) : `Movimientos de ${name}`}</h1>
        <div className="flex gap-2">
          <button type="button" className="g-button g-icon" aria-label={`Ver ${monthName(addMonths(month, -1))}`} onClick={() => go(addMonths(month, -1))}><ChevronLeft size={20} aria-hidden /></button>
          <button type="button" className="g-button g-icon" aria-label={`Ver ${monthName(next)}`} disabled={next > currentMonth()} onClick={() => go(next)}><ChevronRight size={20} aria-hidden /></button>
          <button type="button" className={`g-button ${phone ? 'g-icon' : ''}`} aria-label="Exportar CSV" disabled={!found.length} onClick={exportCsv}>
            {phone ? <Download size={20} aria-hidden /> : 'Exportar CSV'}
          </button>
        </div>
      </div>

      {!data ? <Loading blocks={[44, 480]} /> : (
        <div className="g-row items-start">
          <section className={phone ? 'min-w-0 flex-auto basis-full' : 'g-card g-card-table g-main'}>
            <div className="flex flex-col gap-3 pb-3">
              <input type="search" className="g-input" aria-label="Buscar movimientos" placeholder="Buscar comercio o categoría" value={search} onChange={(e) => setSearch(e.target.value)} />
              {categories.length > 1 && (
                <div className="g-chips md:flex-wrap" role="group" aria-label="Filtrar por categoría">
                  <button type="button" className="g-chip" aria-pressed={!category} onClick={() => setCategory(null)}>Todas</button>
                  {categories.map((stored) => (
                    <button key={stored} type="button" className="g-chip" aria-pressed={category === stored} onClick={() => setCategory(stored)}>{categoryName(stored)}</button>
                  ))}
                </div>
              )}
              <p className="g-muted m-0" role="status">{found.length} {found.length === 1 ? 'movimiento' : 'movimientos'}, {formatCurrency(sum(found))}</p>
            </div>

            {found.length === 0 && (
              <p className="g-muted py-4">{data.length ? 'Nada coincide. Prueba con otra palabra o categoría.' : `No hay gastos en ${name}.`}</p>
            )}

            {phone && [...byDay].map(([day, list]) => (
              <section key={day} className="g-days pt-3">
                <div className="g-muted flex justify-between pb-2 font-medium"><h2 className="m-0">{longDay(day)}</h2><span className="g-money">{formatCurrency(sum(found.filter((e) => dayOf(e.date) === day)))}</span></div>
                <ul>
                  {list.map((e) => (
                    <li key={e.id}>
                      <button type="button" className="g-item" onClick={() => setSelected(e.id)}>
                        <span className="min-w-0"><span className="block font-semibold">{e.description}</span><span className="g-note block">{categoryName(e.category)}</span></span>
                        <span className="g-money font-semibold">{formatCurrency(e.amount, e.currency)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ))}

            {!phone && found.length > 0 && (
              <table className="g-table">
                <thead><tr><th scope="col" className="w-[13%]">Fecha</th><th scope="col">Concepto</th><th scope="col" className="w-[30%]">Categoría</th><th scope="col" className="g-end w-[18%]">Importe</th></tr></thead>
                <tbody>
                  {shown.map((e) => (
                    <tr key={e.id} data-on={e.id === selected}>
                      <td className="g-muted whitespace-nowrap">{shortDay(e.date)}</td>
                      <td><button type="button" className="g-pick" aria-pressed={e.id === selected} onClick={() => setSelected(e.id)}>{e.description}</button></td>
                      <td>{categoryName(e.category)}</td>
                      <td className="g-end g-money font-semibold">{formatCurrency(e.amount, e.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {shown.length < found.length && (
              <div className="g-more max-md:px-0"><button type="button" className="g-button w-full" onClick={() => setShowAll(true)}>Mostrar los {found.length}</button></div>
            )}
          </section>

          {wide && (
            <aside className="g-card g-side sticky top-5" aria-label="Detalle del movimiento">
              {detail ?? <p className="g-muted m-0">Elige un movimiento para cambiarlo o borrarlo.</p>}
            </aside>
          )}
        </div>
      )}

      {!wide && expense && <Dialog title={expense.description} onClose={() => setSelected(null)}>{detail}</Dialog>}
      {editing && (
        <Dialog title="Editar gasto" full onClose={() => setEditing(null)}>
          <ExpenseForm
            expense={editing}
            onSave={async (values, repeat) => {
              await save(values, repeat, editing);
              setEditing(null);
              notify(repeat ? 'Guardado. Desde ahora se repite' : 'Gasto guardado');
            }}
            onDelete={() => { setEditing(null); erase(editing); }}
          />
        </Dialog>
      )}
    </>
  );
};

export default Movements;
