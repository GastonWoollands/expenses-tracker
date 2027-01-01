import React, { useState } from 'react';
import { ALL_CATEGORIES, categoryName } from '../config/categories';
import { addMonths, currentMonth } from '../utils/formatters';
import { useMonthExpenses } from '../data/queries';

/** The fields that the form of an expense and the one of a recurring expense share. */

export const AmountField: React.FC<{ value: string; currency?: string; onChange: (text: string) => void }> = ({ value, currency = 'EUR', onChange }) => (
  <label className="g-field">
    Importe
    <span className="g-amount">
      <input inputMode="decimal" autoComplete="off" placeholder="0" value={value} onChange={(e) => onChange(e.target.value)} />
      <span aria-hidden="true">{currency === 'EUR' ? '€' : currency}</span>
    </span>
  </label>
);

export const ConceptField: React.FC<{ value: string; onChange: (text: string) => void }> = ({ value, onChange }) => (
  <label className="g-field">
    Concepto
    <input className="g-input" maxLength={500} autoComplete="off" placeholder="Dónde o en qué" value={value} onChange={(e) => onChange(e.target.value)} />
  </label>
);

export const Choices: React.FC<{ name: string; options: { key: string; name: string }[]; value: string | null; onChange: (key: string) => void; children?: React.ReactNode }> = ({ name, options, value, onChange, children }) => (
  <div role="group" aria-label={name} className="g-field">
    <span aria-hidden="true">{name}</span>
    <div className="flex flex-wrap gap-2">
      {options.map((o) => <button key={o.key} type="button" className="g-chip" aria-pressed={value === o.key} onClick={() => onChange(o.key)}>{o.name}</button>)}
      {children}
    </div>
  </div>
);

const USUAL = ['Food', 'Bar and restaurant', 'Transport', 'Shopping', 'Subscription'];
const byName = (a: string, b: string) => categoryName(a).localeCompare(categoryName(b), 'es');

/** First the five the person uses most, the rest behind «Más». Categories are stored in English. */
export const CategoryField: React.FC<{ value: string; onChange: (stored: string) => void }> = ({ value, onChange }) => {
  const [all, setAll] = useState(false);
  const now = useMonthExpenses(currentMonth()).data;
  const before = useMonthExpenses(addMonths(currentMonth(), -1)).data;

  const times = new Map<string, number>();
  for (const e of [...(now ?? []), ...(before ?? [])]) if (!e.is_fixed) times.set(e.category, (times.get(e.category) ?? 0) + 1);
  const often = [...new Set([...[...times].sort((a, b) => b[1] - a[1]).map(([stored]) => stored), ...USUAL])].slice(0, 5);
  const known = ALL_CATEGORIES.map((c) => c.label);
  const rest = known.filter((stored) => !often.includes(stored)).sort(byName);
  const shown = [...often, ...(all ? rest : [])];
  if (value && !shown.includes(value)) shown.push(value);

  return (
    <Choices name="Categoría" options={shown.map((stored) => ({ key: stored, name: categoryName(stored) }))} value={value} onChange={onChange}>
      {!all && <button type="button" className="g-chip" aria-label="Más categorías" onClick={() => setAll(true)}>Más</button>}
    </Choices>
  );
};

/** What went wrong, over the buttons, which stay within reach of the thumb. */
export const FormEnd: React.FC<{ error: string; busy: boolean; save: string; onDelete?: () => void }> = ({ error, busy, save, onDelete }) => (
  <div className="g-form-end">
    {error && <p role="alert" className="g-alert m-0">{error}</p>}
    <div className="flex gap-2">
      {onDelete && <button type="button" className="g-button g-danger" onClick={onDelete}>Borrar</button>}
      <button type="submit" className="g-button g-primary flex-auto" disabled={busy}>{busy ? 'Guardando…' : save}</button>
    </div>
  </div>
);
