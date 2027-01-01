/**
 * Everything the screens read from the API and change in it. One cache: a change made in one
 * screen reaches the others, because saving an expense refreshes all that is counted from it.
 */
import { QueryClient, keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, apiService } from '../services/api';
import type { Expense, ExpenseCreate, ExpenseUpdate, FixedExpense, FixedExpenseCreate, FixedExpenseUpdate, Repeat } from '../services/api';
import { budgetApiService } from '../services/budgetApi';
import type { Budget } from '../services/budgetApi';
import { addMonths, currentMonth, dayOf, daysIn } from '../utils/formatters';
import type { Month } from '../utils/formatters';

const PAGE = 500;

export const newQueryClient = () => new QueryClient({
  defaultOptions: {
    queries: {
      // WhatsApp adds expenses while the web is open: coming back to the tab looks again.
      staleTime: 30_000,
      retry: (failures, error) => failures < 2 && !(error instanceof ApiError && error.status < 500),
    },
  },
});

const lastMoment = (month: Month) => `${month}-${daysIn(month)}T23:59:59`;

async function load(start: string, end: string): Promise<Expense[]> {
  const all: Expense[] = [];
  for (;;) {
    const page = await apiService.getExpenses(PAGE, all.length, start, end);
    all.push(...page);
    if (page.length < PAGE) return all;
  }
}

export const useMonthExpenses = (month: Month) =>
  useQuery({ queryKey: ['expenses', month], queryFn: () => load(`${month}-01T00:00:00`, lastMoment(month)) });

/** This month and the eleven before. */
export const useYearExpenses = () => {
  const month = currentMonth();
  return useQuery({ queryKey: ['expenses', 'year', month], queryFn: () => load(`${addMonths(month, -11)}-01T00:00:00`, lastMoment(month)) });
};

/** Totals of the twelve months that end in this one, oldest first. Months without expenses are 0. */
export const useYearTotals = (month: Month) =>
  useQuery({
    queryKey: ['totals', month],
    queryFn: async () => {
      const months = Array.from({ length: 12 }, (_, i) => addMonths(month, i - 11));
      const rows = await apiService.getExpenseTrends(`${months[0]}-01T00:00:00`, lastMoment(month));
      const totals = new Map(rows.map((row) => [row.month, row.total_amount]));
      return months.map((m) => ({ month: m, total: totals.get(m) ?? 0 }));
    },
  });

export const useBudgets = () => useQuery({ queryKey: ['budgets'], queryFn: () => budgetApiService.getBudgets() });
export const useIncome = () => useQuery({ queryKey: ['income'], queryFn: () => budgetApiService.getIncome(), placeholderData: keepPreviousData });

/** Deleted ones stay in the API as inactive. */
export const useFixedExpenses = () =>
  useQuery({
    queryKey: ['fixed'],
    queryFn: () => apiService.getFixedExpenses(),
    select: (rows: FixedExpense[]) => rows.filter((row) => row.is_active),
  });

function useRefresh(...keys: string[]) {
  const client = useQueryClient();
  return () => Promise.all(keys.map((key) => client.invalidateQueries({ queryKey: [key] })));
}

export function useExpenseChanges() {
  const onSettled = useRefresh('expenses', 'totals');
  return {
    create: useMutation({ mutationFn: (expense: ExpenseCreate) => apiService.createExpense(expense), onSettled }),
    update: useMutation({ mutationFn: ({ id, changes }: { id: string; changes: ExpenseUpdate }) => apiService.updateExpense(id, changes), onSettled }),
    remove: useMutation({ mutationFn: (id: string) => apiService.deleteExpense(id), onSettled }),
    restore: useMutation({ mutationFn: (id: string) => apiService.restoreExpense(id), onSettled }),
  };
}

/** Recording a recurring expense whose day has passed also creates its expense. */
export function useFixedChanges() {
  const onSettled = useRefresh('fixed', 'expenses', 'totals');
  return {
    create: useMutation({ mutationFn: (data: FixedExpenseCreate) => apiService.createFixedExpense(data), onSettled }),
    update: useMutation({ mutationFn: ({ id, data }: { id: string; data: FixedExpenseUpdate }) => apiService.updateFixedExpense(id, data), onSettled }),
    remove: useMutation({ mutationFn: (id: string) => apiService.deleteFixedExpense(id), onSettled }),
    restore: useMutation({ mutationFn: (id: string) => apiService.updateFixedExpense(id, { is_active: true }), onSettled }),
  };
}

export interface ExpenseValues { date: string; amount: number; category: string; description: string }

/** Saves what the form says. Returns the new expense, or null if there was none to create here. */
export function useSaveExpense() {
  const { create, update } = useExpenseChanges();
  const fixed = useFixedChanges();
  return async (values: ExpenseValues, repeat: Repeat | null, old?: Expense): Promise<Expense | null> => {
    if (old) await update.mutateAsync({ id: old.id, changes: values });
    if (repeat) {
      // The server writes the expense of each day. One that is already written becomes the first of them.
      const { date, ...rest } = values;
      await fixed.create.mutateAsync({ ...rest, fixed_interval: repeat, starts_on: dayOf(date), currency: old?.currency });
      return null;
    }
    return old ? null : create.mutateAsync(values);
  };
}

export function useSaveLimit() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ key, amount }: { key: string; amount: number }) => budgetApiService.updateBudgetByCategory(key, amount),
    onMutate: async ({ key, amount }) => {
      await client.cancelQueries({ queryKey: ['budgets'] });
      const before = client.getQueryData<Budget[]>(['budgets']);
      client.setQueryData<Budget[]>(['budgets'], (rows = []) =>
        rows.some((row) => row.category_key === key)
          ? rows.map((row) => (row.category_key === key ? { ...row, amount } : row))
          : [...rows, { id: key, user_id: '', category_key: key, amount, created_at: '', updated_at: '' }]);
      return { before };
    },
    onError: (_error, _change, context) => client.setQueryData(['budgets'], context?.before),
    onSettled: () => client.invalidateQueries({ queryKey: ['budgets'] }),
  });
}

export function useSaveIncome() {
  const onSettled = useRefresh('income');
  return useMutation({ mutationFn: (income: number) => budgetApiService.updateIncome(income), onSettled });
}
