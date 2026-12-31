import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getExpenses: vi.fn(), updateExpense: vi.fn(), deleteExpense: vi.fn(), restoreExpense: vi.fn(), getFixedExpenses: vi.fn(),
  deleteFixedExpense: vi.fn(), createExpense: vi.fn(), createFixedExpense: vi.fn(), queryChatbot: vi.fn(), updateFixedExpense: vi.fn(),
}));
const budget = vi.hoisted(() => ({ getBudgets: vi.fn(), getIncome: vi.fn(), updateBudgetByCategory: vi.fn(), updateIncome: vi.fn() }));
vi.mock('../../firebase/auth', () => ({ getSession: vi.fn() })); // No keys needed.
vi.mock('../../services/api', async (original) => ({ ...(await original<typeof import('../../services/api')>()), apiService: api }));
vi.mock('../../services/budgetApi', async (original) => ({ ...(await original<typeof import('../../services/budgetApi')>()), budgetApiService: budget }));

import { SnackbarProvider } from '../../components/Snackbar';
import { newQueryClient } from '../../data/queries';
import { currentMonth } from '../../utils/formatters';
import Analytics from '../Analytics';
import Expenses from '../Expenses';
import Movements from '../Movements';
import Plan from '../Plan';
import ExpenseChat from '../../components/ExpenseChat';

const day = `${currentMonth()}-01T00:00:00+00:00`;
const expense = (id: string, description: string, category: string, amount: number) =>
  ({ id, description, category, amount, date: day, currency: 'EUR', is_fixed: false });
const open = (page: React.ReactNode) => render(
  <MemoryRouter><QueryClientProvider client={newQueryClient()}><SnackbarProvider>{page}</SnackbarProvider></QueryClientProvider></MemoryRouter>);

beforeEach(() => {
  vi.resetAllMocks();
  // jsdom has neither: a computer, and dialogs that open.
  window.matchMedia = ((query: string) => ({ matches: query.includes('min-width'), addEventListener() {}, removeEventListener() {} })) as never;
  HTMLDialogElement.prototype.showModal = function open() { this.open = true; };
  HTMLDialogElement.prototype.close = function close() { this.open = false; };
  api.getExpenses.mockResolvedValue([expense('1', 'Café Norte', 'Bar and restaurant', 8.6), expense('2', 'Mercado', 'Food', 27.4)]);
  api.getFixedExpenses.mockResolvedValue([]);
  budget.getBudgets.mockResolvedValue([{ category_key: 'food', amount: 100 }]);
  budget.getIncome.mockResolvedValue({ income: 2100 });
});
afterEach(cleanup);

test('search ignores accents and reads the Spanish name of the category', async () => {
  open(<Movements />);
  await screen.findByText('Café Norte');
  const search = screen.getByLabelText('Buscar movimientos');
  fireEvent.change(search, { target: { value: 'cafe' } });
  expect(screen.queryByText('Mercado')).toBeNull();
  expect(screen.getByRole('status')).toHaveTextContent('1 movimiento, 8,60');
  fireEvent.change(search, { target: { value: 'comida' } });
  expect(screen.getByText('Mercado')).toBeInTheDocument();
  fireEvent.change(search, { target: { value: 'nada' } });
  expect(screen.getByText('Nada coincide. Prueba con otra palabra o categoría.')).toBeInTheDocument();
});

test('delete asks nothing and can be undone', async () => {
  open(<Movements />);
  fireEvent.click(await screen.findByText('Mercado'));
  fireEvent.click(screen.getByText('Borrar'));
  fireEvent.click(await screen.findByText('Deshacer'));
  await waitFor(() => expect(api.restoreExpense).toHaveBeenCalledWith('2'));
  expect(api.deleteExpense).toHaveBeenCalledWith('2');
});

test('a delete that fails says so, and the expense stays', async () => {
  api.deleteExpense.mockRejectedValue(new Error('network'));
  open(<Movements />);
  fireEvent.click(await screen.findByText('Mercado'));
  fireEvent.click(screen.getByText('Borrar'));
  expect(await screen.findByText('No se ha podido guardar. Vuelve a intentarlo.')).toBeInTheDocument();
  expect(screen.queryByText('Deshacer')).toBeNull();
  expect(screen.getByRole('button', { name: 'Mercado' })).toBeInTheDocument();
});

test('editing sends the amount as a number and keeps the time of the expense', async () => {
  open(<Movements />);
  fireEvent.click(await screen.findByText('Mercado'));
  fireEvent.click(screen.getByText('Editar'));
  const form = within(screen.getByRole('dialog'));
  fireEvent.change(form.getByLabelText(/^Importe/), { target: { value: '0' } });
  fireEvent.click(form.getByRole('button', { name: /^(Guardar|Escribe)/ }));
  expect(form.getByRole('alert')).toHaveTextContent('mayor que cero');
  fireEvent.change(form.getByLabelText(/^Importe/), { target: { value: '1.030,50' } });
  await act(async () => { fireEvent.click(form.getByRole('button', { name: /^(Guardar|Escribe)/ })); });
  expect(api.updateExpense).toHaveBeenCalledWith('2', { date: day, amount: 1030.5, category: 'Food', description: 'Mercado' });
});

test('a limit is saved on leaving the field; what is not an amount is not', async () => {
  budget.updateBudgetByCategory.mockResolvedValue({});
  open(<Plan />);
  const field = await screen.findByLabelText('Límite de Comida, en euros');
  fireEvent.change(field, { target: { value: 'mucho' } });
  fireEvent.blur(field);
  expect(field).toHaveAttribute('aria-invalid', 'true');
  expect(budget.updateBudgetByCategory).not.toHaveBeenCalled();
  fireEvent.change(field, { target: { value: '150,5' } });
  await act(async () => { fireEvent.blur(field); });
  expect(budget.updateBudgetByCategory).toHaveBeenCalledWith('food', 150.5);
});

test('a limit that could not be saved goes back to what it was', async () => {
  budget.updateBudgetByCategory.mockRejectedValue(new Error('network'));
  open(<Plan />);
  const field = await screen.findByLabelText('Límite de Comida, en euros');
  fireEvent.change(field, { target: { value: '150' } });
  await act(async () => { fireEvent.blur(field); });
  expect(await screen.findByText('No se ha podido guardar. Vuelve a intentarlo.')).toBeInTheDocument();
  expect(field).toHaveValue('100');
});

test('a question carries the ones before, without the answers that failed', async () => {
  Element.prototype.scrollIntoView = () => {};
  api.queryChatbot.mockResolvedValueOnce({ answer: '842 €' }).mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce({ answer: '903 €' });
  open(<ExpenseChat open onClose={() => {}} />);
  const ask = (text: string) => act(async () => {
    fireEvent.change(screen.getByLabelText('Pregunta'), { target: { value: text } });
    fireEvent.submit(screen.getByLabelText('Pregunta'));
  });
  await ask('¿Cuánto llevo?');
  await ask('¿y ayer?');
  await ask('¿y en febrero?');
  expect(api.queryChatbot).toHaveBeenLastCalledWith('¿y en febrero?', [{ user: '¿Cuánto llevo?', bot: '842 €' }]);
});

test('an expense that repeats is sent once, as a recurring one that starts on its day', async () => {
  api.createFixedExpense.mockResolvedValue({});
  open(<Expenses />);
  fireEvent.change(screen.getByLabelText(/^Importe/), { target: { value: '14' } });
  fireEvent.change(screen.getByLabelText('Concepto'), { target: { value: 'Dominio' } });
  fireEvent.click(await screen.findByRole('button', { name: 'Más categorías' }));
  fireEvent.click(screen.getByRole('button', { name: 'Tecnología' }));
  fireEvent.click(screen.getByRole('button', { name: 'Otro día' }));
  fireEvent.change(screen.getByLabelText('Día'), { target: { value: `${currentMonth()}-01` } });
  fireEvent.change(screen.getByLabelText('Se repite'), { target: { value: 'yearly' } });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Guardar 14,00/ })); });
  expect(api.createFixedExpense).toHaveBeenCalledWith({
    amount: 14, description: 'Dominio', category: 'Technology', fixed_interval: 'yearly', starts_on: `${currentMonth()}-01`, currency: undefined,
  });
  expect(api.createExpense).not.toHaveBeenCalled();
});

test('an expense just added can be undone', async () => {
  api.createExpense.mockResolvedValue({ id: '9' });
  open(<Expenses />);
  fireEvent.change(screen.getByLabelText(/^Importe/), { target: { value: '3' } });
  fireEvent.change(screen.getByLabelText('Concepto'), { target: { value: 'Pan' } });
  fireEvent.click(await screen.findByRole('button', { name: 'Comida' }));
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Guardar/ })); });
  expect(screen.getByText('Guardado en Comida')).toBeInTheDocument();
  await act(async () => { fireEvent.click(screen.getByText('Deshacer')); });
  expect(api.deleteExpense).toHaveBeenCalledWith('9');
});

test('picking a category in the analysis shows only its months', async () => {
  open(<Analytics />);
  fireEvent.click(await screen.findByRole('button', { name: /^Comida/ }));
  expect(screen.getByRole('heading', { name: /^Comida: 27/ })).toBeInTheDocument();
  fireEvent.click(screen.getByText('Ver todo'));
  expect(screen.queryByRole('heading', { name: /^Comida/ })).toBeNull();
});
