/** What Análisis says about several months. No React here: see analysis.test.ts. */
import type { Expense } from '../services/api';
import { categoryName } from '../config/categories';
import { addMonths, dayOf, today } from '../utils/formatters';
import type { Month } from '../utils/formatters';

/** Totals follow the order of the months. */
export interface Series { key: string; name: string; totals: number[]; mean: number }
export interface Place { name: string; times: number; total: number }
export interface Analysis {
  months: Month[];
  /** Months the averages are made of: finished, and not from before the first expense. Empty in the first month of use. */
  complete: number[];
  all: Series;
  categories: Series[];
  fixed: Series;
  places: Place[];
}

const monthOf = (e: Expense): Month => dayOf(e.date).slice(0, 7);

/** The last `count` months, up to today. `expenses` may reach further back. The rarest categories go together. */
export function analyse(expenses: Expense[], month: Month, count: number, shown = 7): Analysis {
  const months = Array.from({ length: count }, (_, i) => addMonths(month, i - count + 1));
  const past = expenses.filter((e) => dayOf(e.date) <= today());
  const first = past.reduce((oldest, e) => (monthOf(e) < oldest ? monthOf(e) : oldest), month);
  const complete = months.flatMap((m, i) => (m >= first && m < month ? [i] : []));
  const counted = complete.length ? complete : [count - 1];
  const inside = past.filter((e) => monthOf(e) >= months[0]);

  const series = (key: string, name: string, list: Expense[]): Series => {
    const totals = months.map(() => 0);
    for (const e of list) totals[months.indexOf(monthOf(e))] += e.amount;
    return { key, name, totals, mean: counted.reduce((total, i) => total + totals[i], 0) / counted.length };
  };

  const groups = new Map<string, Expense[]>();
  for (const e of inside) groups.set(e.category, [...(groups.get(e.category) ?? []), e]);
  const sorted = [...groups].map(([stored, list]) => series(stored, categoryName(stored), list)).filter((c) => c.mean > 0).sort((a, b) => b.mean - a.mean);
  const few = sorted.length <= shown + 1;
  const rest = few ? [] : sorted.slice(shown).flatMap((c) => groups.get(c.key)!);

  const places = new Map<string, Place>();
  for (const e of inside) {
    const key = e.description.trim().toLowerCase();
    if (e.is_fixed || !key) continue;
    const place = places.get(key) ?? { name: e.description.trim(), times: 0, total: 0 };
    places.set(key, { ...place, times: place.times + 1, total: place.total + e.amount });
  }

  return {
    months,
    complete,
    all: series('all', '', inside),
    categories: few ? sorted : [...sorted.slice(0, shown), series('rest', `Otras ${sorted.length - shown}`, rest)],
    fixed: series('fixed', 'Fijo', inside.filter((e) => e.is_fixed)),
    places: [...places.values()].sort((a, b) => b.total - a.total).slice(0, 4),
  };
}
