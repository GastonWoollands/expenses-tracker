/** What the screens say about a month, worked out from its expenses. No React here: see month.test.ts. */
import type { Expense, FixedExpense } from '../services/api';
import type { Budget } from '../services/budgetApi';
import { ALL_CATEGORIES, categoryName, getCategoryKeyFromName } from '../config/categories';
import { dayOf } from '../utils/formatters';

export const sum = (expenses: Expense[]): number => expenses.reduce((total, e) => total + e.amount, 0);

export const dayNumber = (expense: Expense): number => Number(dayOf(expense.date).slice(8, 10));

/** Spent up to each day: [day 1, day 1 and 2, ...]. */
export function cumulative(expenses: Expense[], days: number): number[] {
  const byDay = Array<number>(days).fill(0);
  for (const e of expenses) if (dayNumber(e) <= days) byDay[dayNumber(e) - 1] += e.amount;
  let total = 0;
  return byDay.map((amount) => (total += amount));
}

export interface Limit { key: string; name: string; spent: number; limit: number }

/** Categories with a limit or with expenses, the closest to its limit first. */
export function limits(expenses: Expense[], budgets: Budget[]): Limit[] {
  const rows = new Map<string, Limit>();
  const row = (key: string, stored: string) => {
    if (!rows.has(key)) rows.set(key, { key, name: categoryName(stored), spent: 0, limit: 0 });
    return rows.get(key)!;
  };
  for (const b of budgets) {
    if (b.amount > 0) row(b.category_key, ALL_CATEGORIES.find((c) => c.key === b.category_key)?.label ?? b.category_key).limit = b.amount;
  }
  for (const e of expenses) row(getCategoryKeyFromName(e.category), e.category).spent += e.amount;
  const used = (r: Limit) => (r.limit ? r.spent / r.limit : 0);
  return [...rows.values()].sort((a, b) => used(b) - used(a) || b.limit - a.limit || a.name.localeCompare(b.name, 'es'));
}

export const isOver = (row: Limit): boolean => row.limit > 0 && Math.round(row.spent - row.limit) > 0;

export interface Change { name: string; before: number; now: number }

/** The categories that moved the most between two groups of expenses. */
export function changes(now: Expense[], before: Expense[], count = 3): Change[] {
  const rows = new Map<string, Change>();
  const add = (list: Expense[], field: 'now' | 'before') => {
    for (const e of list) {
      const row = rows.get(e.category) ?? { name: categoryName(e.category), before: 0, now: 0 };
      row[field] += e.amount;
      rows.set(e.category, row);
    }
  };
  add(now, 'now');
  add(before, 'before');
  const size = (c: Change) => Math.abs(c.now - c.before);
  return [...rows.values()].filter((c) => Math.round(size(c)) > 0).sort((a, b) => size(b) - size(a)).slice(0, count);
}

export interface Due { id: string; name: string; day: string; amount: number; currency: string }

/**
 * What this month still has to charge: recurring expenses, and expenses already written down for a later day.
 * null if the server does not say yet which recurring ones are left.
 */
export function stillDue(fixed: FixedExpense[], later: Expense[]): Due[] | null {
  if (fixed.some((f) => f.due_this_month === undefined)) return null;
  return [
    ...fixed.flatMap((f) => f.due_this_month!.map((day) => ({ id: f.id + day, name: f.description, day, amount: f.amount, currency: f.currency }))),
    ...later.map((e) => ({ id: e.id, name: e.description, day: dayOf(e.date), amount: e.amount, currency: e.currency })),
  ].sort((a, b) => a.day.localeCompare(b.day));
}

/** Ready for Excel in Spanish: semicolons and decimal commas. */
export function toCsv(expenses: Expense[]): string {
  // A cell that starts like a formula would run when the file is opened.
  const cell = (text: string) => `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replace(/"/g, '""')}"`;
  const rows = expenses.map((e) =>
    [dayOf(e.date), cell(e.description), cell(categoryName(e.category)), e.amount.toFixed(2).replace('.', ','), e.currency].join(';'));
  return `\uFEFF${['Fecha;Concepto;Categoría;Importe;Moneda', ...rows].join('\r\n')}\r\n`;
}
