import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { addMonths, dayOf, daysIn, formatCurrency, formatRound, longDay, monthName, parseAmount, shortDay } from '../formatters';

// The space before the symbol does not break the line.
const plain = (text: string) => text.replace(/\s/g, ' ');

describe('amounts', () => {
  it('defaults to euros, the currency expenses are stored in', () => {
    expect(plain(formatCurrency(1108))).toBe('1.108,00 €');
  });

  it('honours the currency stored on the record', () => {
    expect(plain(formatCurrency(12.7, 'USD'))).toBe('12,70 US$');
  });

  it('never says minus zero', () => {
    expect(plain(formatRound(-0.3))).toBe('0 €');
  });

  it.each([
    ['12', 12], ['12,5', 12.5], ['12.5', 12.5], ['1.234,56', 1234.56], ['1.234', 1234], ['1234.56', 1234.56], [' 20 € ', 20], ['0', 0],
    ['', null], ['-5', null], ['doce', null], ['1,2,3', null], ['.', null],
  ])('reads %j', (text, amount) => expect(parseAmount(text)).toBe(amount));
});

describe('days', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date(2026, 2, 18, 12)); });
  afterEach(() => { vi.useRealTimers(); });

  it('keeps the day as it was written, in any time zone', () => {
    expect(dayOf('2026-03-01T00:00:00+00:00')).toBe('2026-03-01');
    expect(dayOf('2026-03-31T23:59:59+00:00')).toBe('2026-03-31');
  });

  it('names them', () => {
    expect(longDay('2026-03-18T00:00:00Z')).toBe('Hoy');
    expect(longDay('2026-03-17')).toBe('Ayer');
    expect(longDay('2026-03-16')).toBe('16 de marzo');
    expect(shortDay('2026-04-01')).toBe('1 abr');
    expect(monthName('2025-12')).toBe('diciembre de 2025');
  });

  it('counts months across the year', () => {
    expect(addMonths('2026-01', -1)).toBe('2025-12');
    expect(addMonths('2026-12', 1)).toBe('2027-01');
    expect(daysIn('2028-02')).toBe(29);
  });
});
