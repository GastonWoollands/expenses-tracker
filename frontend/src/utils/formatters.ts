/** How amounts, days and months are written and read. Spanish of Spain, like the bot. */

/** Currency used when a record does not carry its own (matches the backend default). */
export const DEFAULT_CURRENCY = 'EUR';

const formats = new Map<string, Intl.NumberFormat>();

function currencyFormat(currency: string, decimals: number): Intl.NumberFormat {
  const key = `${currency}${decimals}`;
  let format = formats.get(key);
  if (!format) {
    format = new Intl.NumberFormat('es-ES', {
      style: 'currency', currency, minimumFractionDigits: decimals, maximumFractionDigits: decimals,
      // Spanish leaves 1500 without its dot unless asked. Not in the types of ES2022.
      useGrouping: 'always' as unknown as boolean,
    });
    formats.set(key, format);
  }
  return format;
}

/** 1234.5 -> "1.234,50 €", for one expense. */
export const formatCurrency = (amount: number, currency = DEFAULT_CURRENCY): string => currencyFormat(currency, 2).format(amount);

/** 1234.5 -> "1.235 €", for totals and limits. Never "-0 €". */
export const formatRound = (amount: number, currency = DEFAULT_CURRENCY): string =>
  currencyFormat(currency, 0).format(Math.round(amount) || 0);

/** "1.234,56", "1234.56" or "12" -> number. null if it is not an amount. */
export function parseAmount(text: string): number | null {
  let clean = text.replace(/[\s€]/g, '');
  if (clean.includes(',')) clean = clean.replace(/\./g, '').replace(',', '.');
  else if (/^\d{1,3}(\.\d{3})+$/.test(clean)) clean = clean.replace(/\./g, '');
  return /^\d+(\.\d*)?$|^\.\d+$/.test(clean) ? Number(clean) : null;
}

/** 'YYYY-MM' */
export type Month = string;

const at = (day: string): Date => new Date(Number(day.slice(0, 4)), Number(day.slice(5, 7)) - 1, Number(day.slice(8, 10)) || 1);
const two = (n: number): string => String(n).padStart(2, '0');

/** Day of a stored date. Read from its text: a time zone must not move an expense to another day. */
export const dayOf = (date: string): string => date.slice(0, 10);

export const isoDay = (date: Date): string => `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
export const today = (): string => isoDay(new Date());
export function yesterday(): string {
  const day = new Date();
  day.setDate(day.getDate() - 1);
  return isoDay(day);
}
export const currentMonth = (): Month => today().slice(0, 7);

export function addMonths(month: Month, change: number): Month {
  const [year, number] = month.split('-').map(Number);
  return isoDay(new Date(year, number - 1 + change, 1)).slice(0, 7);
}

export const daysIn = (month: Month): number => new Date(Number(month.slice(0, 4)), Number(month.slice(5, 7)), 0).getDate();

/** "marzo", with the year when it is not this one. */
export function monthName(month: Month): string {
  const name = at(month).toLocaleDateString('es-ES', { month: 'long' });
  return month.slice(0, 4) === currentMonth().slice(0, 4) ? name : `${name} de ${month.slice(0, 4)}`;
}

/** "mar" */
export const shortMonth = (month: Month): string => at(month).toLocaleDateString('es-ES', { month: 'short' }).replace('.', '');

export const capital = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

/** "18 mar" */
export const shortDay = (date: string): string => `${Number(date.slice(8, 10))} ${shortMonth(date)}`;

/** "Hoy", "Ayer" or "16 de marzo" */
export function longDay(date: string): string {
  const day = dayOf(date);
  if (day === today()) return 'Hoy';
  if (day === yesterday()) return 'Ayer';
  return `${Number(day.slice(8, 10))} de ${monthName(day.slice(0, 7))}`;
}
