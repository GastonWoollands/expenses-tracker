import React, { useState } from 'react';
import type { FixedExpense, FixedExpenseUpdate, Repeat } from '../services/api';
import { capital, formatCurrency, monthName, parseAmount } from '../utils/formatters';
import { AmountField, CategoryField, ConceptField, FormEnd } from './fields';

interface Props {
  fixedExpense: FixedExpense;
  onSubmit: (data: FixedExpenseUpdate) => Promise<void>;
  onDelete: () => void;
}

const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);

/** Changes a recurring expense. It is created with the form of any expense, with «Se repite». */
export const FixedExpenseForm: React.FC<Props> = ({ fixedExpense: old, onSubmit, onDelete }) => {
  const [description, setDescription] = useState(old.description);
  const [amount, setAmount] = useState(String(old.amount).replace('.', ','));
  const [category, setCategory] = useState(old.category_name);
  // Weekly and daily ones, made by the assistant, have no day of the month: here they keep their days.
  const byMonth = ['monthly', 'yearly'].includes(old.fixed_interval ?? 'monthly');
  const [repeat, setRepeat] = useState<Repeat>(old.fixed_interval === 'yearly' ? 'yearly' : 'monthly');
  const [day, setDay] = useState(String(old.day_of_month ?? ''));
  const [month, setMonth] = useState(old.month ?? new Date().getMonth() + 1);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const value = parseAmount(amount);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!value) return setError('Escribe un importe mayor que cero, como 12,50.');
    if (!description.trim()) return setError('Escribe qué gasto es.');
    if (byMonth && !(/^\d{1,2}$/.test(day) && Number(day) >= 1 && Number(day) <= 31)) return setError('Escribe un día del 1 al 31.');
    setError('');
    setBusy(true);
    try {
      await onSubmit({
        description: description.trim(), amount: value, category,
        ...(byMonth && { fixed_interval: repeat, day_of_month: Number(day), ...(repeat === 'yearly' && { month }) }),
      });
    } catch {
      setError('No se ha podido guardar. Vuelve a intentarlo.');
      setBusy(false);
    }
  };

  return (
    <form className="g-form" onSubmit={submit} noValidate>
      <AmountField value={amount} currency={old.currency} onChange={setAmount} />
      <ConceptField value={description} onChange={setDescription} />
      <CategoryField value={category} onChange={setCategory} />
      {byMonth && (
        <>
          <label className="g-field">
            Se repite
            <select className="g-input" value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat)}>
              <option value="monthly">Cada mes</option>
              <option value="yearly">Cada año</option>
            </select>
          </label>
          <div>
            <div className="flex gap-2">
              <label className="g-field flex-[1_1_0]">
                Día
                <input className="g-input" inputMode="numeric" autoComplete="off" aria-describedby="day-note" value={day} onChange={(e) => setDay(e.target.value)} />
              </label>
              {repeat === 'yearly' && (
                <label className="g-field flex-[2_1_0]">
                  Mes
                  <select className="g-input" value={month} onChange={(e) => setMonth(Number(e.target.value))}>
                    {MONTHS.map((m) => <option key={m} value={m}>{capital(monthName(`${new Date().getFullYear()}-${String(m).padStart(2, '0')}`))}</option>)}
                  </select>
                </label>
              )}
            </div>
            <p id="day-note" className="g-note m-0 pt-1.5">En los meses más cortos, el último día.</p>
          </div>
        </>
      )}
      <FormEnd error={error} busy={busy} save={value ? `Guardar ${formatCurrency(value, old.currency)}` : 'Escribe el importe'} onDelete={onDelete} />
    </form>
  );
};
