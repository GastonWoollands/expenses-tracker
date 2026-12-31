import { expect, test } from 'vitest';

/**
 * The colours live in one file, tokens.css. A colour written anywhere else breaks one of the four
 * themes without anybody noticing, so this fails first. See DESIGN.md.
 */
const files = import.meta.glob<string>('/src/**/*.{ts,tsx,css}', { query: '?raw', import: 'default', eager: true });
// The bar of the phone is painted by the system, which cannot read a CSS variable.
const ALLOWED = ['/src/styles/tokens.css', '/src/contexts/ThemeContext.tsx'];

const RULES: Array<[string, RegExp]> = [
  ['a colour by hand', /#[0-9a-f]{6}\b|#[0-9a-f]{3}\b/i],
  ["Tailwind's palette", /\b(?:bg|text|border|ring|divide|fill|stroke|from|to)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|pink|rose|white|black)\b/],
  ['dark: (the tokens already change)', /(?<![\w'"])dark:[a-z]/],
];

test('screens use the tokens and nothing else', () => {
  const checked = Object.entries(files).filter(([path]) => !ALLOWED.includes(path) && !path.includes('__tests__'));
  expect(checked.length).toBeGreaterThan(20);
  const broken = checked.flatMap(([path, text]) =>
    text.split('\n').flatMap((line, i) => RULES.filter(([, rule]) => rule.test(line)).map(([name]) => `${path}:${i + 1} ${name}: ${line.trim()}`)));
  expect(broken).toEqual([]);
});
