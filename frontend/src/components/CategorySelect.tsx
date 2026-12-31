import React from 'react';
import { ALL_CATEGORIES, categoryName } from '../config/categories';

interface Props extends Omit<React.SelectHTMLAttributes<HTMLSelectElement>, 'value' | 'onChange'> {
  /** As it is stored, in English. '' if there is none yet. */
  value: string;
  onChange: (stored: string) => void;
}

/** The phone's own list: it opens at full size, finds by typing and speaks to screen readers. */
export const CategorySelect: React.FC<Props> = ({ value, onChange, ...rest }) => {
  const known = ALL_CATEGORIES.map((c) => c.label);
  const options = (value && !known.includes(value) ? [value, ...known] : known)
    .sort((a, b) => categoryName(a).localeCompare(categoryName(b), 'es'));
  return (
    <select {...rest} className="g-input" value={value} onChange={(e) => onChange(e.target.value)}>
      {!value && <option value="" disabled>Elige una categoría</option>}
      {options.map((stored) => <option key={stored} value={stored}>{categoryName(stored)}</option>)}
    </select>
  );
};
