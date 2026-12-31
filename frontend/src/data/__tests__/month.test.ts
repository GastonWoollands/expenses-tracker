import { expect, test } from 'vitest';
import type { Expense, FixedExpense } from '../../services/api';
import type { Budget } from '../../services/budgetApi';
import { changes, cumulative, isOver, limits, stillDue, toCsv } from '../month';

const spent = (day: number, category: string, amount: number, description = 'x') =>
  ({ id: `${day}${category}`, date: `2026-03-${String(day).padStart(2, '0')}T00:00:00+00:00`, category, amount, description, currency: 'EUR' }) as Expense;
const limit = (category_key: string, amount: number) => ({ category_key, amount }) as Budget;

test('adds up day by day', () => {
  expect(cumulative([spent(3, 'Food', 5), spent(1, 'Food', 10), spent(3, 'Food', 2)], 4)).toEqual([10, 10, 17, 17]);
});

test('limits: closest first, what has no limit stays visible, a limit of 0 is no limit', () => {
  const rows = limits([spent(1, 'Food', 50), spent(1, 'Transport', 99), spent(2, 'Shopping', 7)], [limit('food', 100), limit('transport', 90), limit('health', 0)]);
  expect(rows.map((r) => [r.key, r.spent, r.limit])).toEqual([['transport', 99, 90], ['food', 50, 100], ['shopping', 7, 0]]);
  expect(rows.map(isOver)).toEqual([true, false, false]);
});

test('over by less than half a euro does not say "0 € de más"', () => {
  expect(isOver({ key: 'a', name: 'a', spent: 100.4, limit: 100 })).toBe(false);
});

test('changes: the largest move first, in both directions, without what did not move', () => {
  const now = [spent(1, 'Food', 50), spent(1, 'Housing', 400)];
  const before = [spent(1, 'Transport', 80), spent(1, 'Food', 20), spent(1, 'Housing', 400)];
  expect(changes(now, before).map((c) => [c.before, c.now])).toEqual([[80, 0], [20, 50]]);
});

test('still due: recurring and already written down, in order; unknown with an older server', () => {
  const fixed = (due_this_month?: string[]) => ({ id: 'f', description: 'Internet', amount: 36, currency: 'EUR', due_this_month }) as FixedExpense;
  expect(stillDue([fixed(['2026-03-28', '2026-03-20'])], [spent(25, 'Food', 9)])?.map((d) => d.day)).toEqual(['2026-03-20', '2026-03-25', '2026-03-28']);
  expect(stillDue([fixed()], [])).toBeNull();
});

test('csv: opens in Spanish Excel and runs no formula', () => {
  const [header, row] = toCsv([spent(4, 'Food', 1234.5, '=1+1 "a"')]).split('\r\n');
  expect(header).toBe('\uFEFFFecha;Concepto;Categoría;Importe;Moneda');
  expect(row).toBe('2026-03-04;"\'=1+1 ""a""";"Comida";1234,50;EUR');
});
