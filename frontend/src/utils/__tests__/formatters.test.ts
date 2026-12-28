import { describe, it, expect } from 'vitest';
import { formatCurrency } from '../formatters';

describe('formatCurrency', () => {
  it('defaults to euros, the currency expenses are stored in', () => {
    expect(formatCurrency(1108)).toBe('€1,108.00');
  });

  it('honours the currency stored on the record', () => {
    expect(formatCurrency(12.7, 'USD')).toBe('$12.70');
  });
});
