import React, { useState } from 'react';
import type { ExpenseValues } from '../data/queries';
import { ApiError } from '../services/api';
import type { Expense, Repeat } from '../services/api';
import { dayOf, formatCurrency, parseAmount, shortDay, today, yesterday } from '../utils/formatters';
import { AmountField, CategoryField, Choices, ConceptField, FormEnd } from './fields';

interface Props {
  expense?: Expense;
  /** Already chosen when coming from «Añadir gasto fijo». */
  repeat?: Repeat | null;
  onSave: (values: ExpenseValues, repeat: Repeat | null) => Promise<void>;
  onDelete?: () => void;
}

const DAYS = [{ key: 'today', name: 'Hoy' }, { key: 'yesterday', name: 'Ayer' }, { key: 'other', name: 'Otro día' }];

/** One form to add an expense and to change it. */
export const ExpenseForm: React.FC<Props> = ({ expense, repeat: asked = null, onSave, onDelete }) => {
  const [date, setDate] = useState(expense ? dayOf(expense.date) : today());
  const [day, setDay] = useState(date === today() ? 'today' : date === yesterday() ? 'yesterday' : 'other');
  const [amount, setAmount] = useState(expense ? String(expense.amount).replace('.', ',') : '');
  const [category, setCategory] = useState(expense?.category ?? '');
  const [description, setDescription] = useState(expense?.description ?? '');
  const [repeat, setRepeat] = useState(asked);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const value = parseAmount(amount);

  const pickDay = (key: string) => {
    setDay(key);
    if (key !== 'other') setDate(key === 'today' ? today() : yesterday());
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!value) return setError('Escribe un importe mayor que cero, como 12,50.');
    if (!description.trim()) return setError('Escribe en qué lo gastaste.');
    if (!category) return setError('Elige una categoría.');
    if (!date) return setError('Elige una fecha.');
    setError('');
    setBusy(true);
    try {
      // The time is kept when only something else changes, so that the order of the day stays.
      const time = expense && dayOf(expense.date) === date ? expense.date : `${date}T00:00:00`;
      await onSave({ date: time, amount: value, category, description: description.trim() }, repeat);
    } catch (e) {
      setError(repeat && e instanceof ApiError && e.status === 400
        ? 'Para que se repita, la fecha tiene que ser del último año.'
        : 'No se ha podido guardar. Vuelve a intentarlo.');
      setBusy(false);
    }
  };

  return (
    <form className="g-form" onSubmit={submit} noValidate>
      <AmountField value={amount} currency={expense?.currency} onChange={setAmount} />
      <ConceptField value={description} onChange={setDescription} />
      <CategoryField value={category} onChange={setCategory} />
      <div className="flex flex-col gap-2">
        <Choices name="Fecha" options={DAYS} value={day} onChange={pickDay} />
        {day === 'other' && <input type="date" className="g-input" aria-label="Día" value={date} onChange={(e) => setDate(e.target.value)} />}
      </div>
      {expense?.is_fixed ? <p className="g-muted m-0">Es un gasto fijo. Aquí cambias solo este; los siguientes, en Plan.</p> : (
        <div>
          <label className="g-field">
            Se repite
            <select className="g-input" aria-describedby="repeat-note" value={repeat ?? ''} onChange={(e) => setRepeat((e.target.value || null) as Repeat | null)}>
              <option value="">No</option>
              <option value="monthly">Cada mes, el mismo día</option>
              <option value="yearly">Cada año</option>
            </select>
          </label>
          <p id="repeat-note" className="g-note m-0 pt-1.5">
            {repeat && date && (date > today() ? `Se apuntará solo desde el ${shortDay(date)}.` : `Se apunta desde el ${shortDay(date)}, con los días que ya hayan pasado.`)}
          </p>
        </div>
      )}
      <FormEnd error={error} busy={busy} save={value ? `Guardar ${formatCurrency(value, expense?.currency)}` : 'Escribe el importe'} onDelete={onDelete} />
    </form>
  );
};
