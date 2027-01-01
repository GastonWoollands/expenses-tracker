import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import type { Expense } from '../../services/api';
import { analyse } from '../analysis';

const e = (date: string, amount: number, category = 'Food', description = 'Pan', is_fixed = false) =>
  ({ id: date + amount, date: `${date}T00:00:00+00:00`, amount, category, description, is_fixed, currency: 'EUR' }) as Expense;

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-03-18T12:00:00')); });
afterEach(() => { vi.useRealTimers(); });

test('the average leaves out this month and the ones before the first expense', () => {
  const a = analyse([e('2026-01-05', 100), e('2026-02-05', 300), e('2026-03-02', 999)], '2026-03', 6);
  expect(a.months).toEqual(['2025-10', '2025-11', '2025-12', '2026-01', '2026-02', '2026-03']);
  expect(a.all.totals).toEqual([0, 0, 0, 100, 300, 999]);
  expect(a.all.mean).toBe(200);
});

test('an empty month in the middle does count, and so does one before the months shown', () => {
  expect(analyse([e('2025-01-05', 1), e('2026-02-05', 500)], '2026-03', 6).all.mean).toBe(100);
});

test('in the first month of use it counts what there is; what is dated later does not', () => {
  const a = analyse([e('2026-03-02', 40), e('2026-03-30', 500)], '2026-03', 12);
  expect(a.complete).toEqual([]);
  expect(a.all.mean).toBe(40);
});

test('the rarest categories go together and nothing is lost', () => {
  const names = ['Food', 'Housing', 'Transport', 'Shopping', 'Health', 'Travel', 'Hobby', 'Education', 'Other'];
  const a = analyse(names.map((c, i) => e('2026-02-05', 100 - i, c)), '2026-03', 6);
  expect(a.categories).toHaveLength(8);
  expect(a.categories[7]).toMatchObject({ key: 'rest', name: 'Otras 2', mean: 93 + 92 });
  expect(a.categories.reduce((total, c) => total + c.mean, 0)).toBe(a.all.mean);
});

test('places join however they were written, without the recurring ones', () => {
  const a = analyse([e('2026-02-05', 10, 'Food', 'Bar Luna'), e('2026-02-06', 5, 'Food', 'bar luna '), e('2026-02-01', 420, 'Housing', 'Alquiler', true)], '2026-03', 6);
  expect(a.places).toEqual([{ name: 'Bar Luna', times: 2, total: 15 }]);
  expect(a.fixed.mean).toBe(420);
});
