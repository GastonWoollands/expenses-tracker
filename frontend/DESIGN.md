# Cómo se diseña Guita

La referencia es el prototipo aprobado. Este archivo dice cómo se traduce a código, para que una pantalla nueva salga igual que las demás.

## Dónde está cada cosa

| Qué | Dónde |
|---|---|
| Colores, radios y letra, en los cuatro temas | `src/styles/tokens.css` |
| Piezas: botón, tarjeta, campo, tabla, barra, diálogo | `src/styles/guita.css` (clases `g-…`) |
| Cabecera, pestañas y menú de cuenta | `src/components/Layout.tsx` |
| Lo que se lee y se cambia en la API | `src/data/queries.ts` |
| Las cuentas de un mes, y las de varios | `src/data/month.ts`, `src/data/analysis.ts` |
| Campos de los formularios | `src/components/fields.tsx` |
| Importes, días y meses | `src/utils/formatters.ts` |

Tailwind se usa para colocar (espacios, columnas), no para inventar piezas. Su paleta está apagada.

## Reglas

1. **Solo tokens.** Ni `#hex`, ni `bg-slate-500`, ni `dark:`. Los tokens cambian solos con el tema. `src/styles/__tests__/tokens.test.ts` falla si aparece otro color.
2. **El burdeos es solo para pasarse, borrar y errores** (`--alert`) y siempre va con palabras: «8 € de más». Los datos tienen sus propios colores (`--bar`, `--bar-track`, `--bar-over`, `--previous`), aparte de los de enlaces y avisos (`--accent`, `--alert`).
3. **Un botón principal por zona** (`g-primary`). Borrar es `g-danger`.
4. **El título dice la conclusión**: «Vas 61 € por debajo de febrero», no «Evolución».
5. **El importe siempre se ve**, también en el móvil.
6. **Borrar no pregunta: se deshace.** `useNotify('…: borrado', deshacer)`.
7. **Un error dice qué hacer** y deja en pantalla lo que ya había.
8. **Tamaños:** botones y campos de 44 px; letra de 13 px o más; 16 px o más en los campos, para que el iPhone no amplíe la página.
9. **Primero lo del navegador:** `<dialog>`, `popover`, `<select>`, `<input type="date">`.
10. **Los días se leen del texto** (`dayOf`), nunca con `new Date(fecha)`: la zona horaria los mueve de día.

## Anchos

- Hasta 767 px: una columna, pestañas abajo, listas por día.
- Desde 768 px: navegación arriba y tablas.
- Desde 1024 px: el detalle de un movimiento va al lado; por debajo se abre en un diálogo.

Las columnas se parten solas con `g-row`, `g-main` y `g-side`.

## Textos

Español de España, de tú, frases cortas. Las categorías se guardan en inglés y se enseñan con `categoryName()`. Los importes, con `formatCurrency` (un gasto) o `formatRound` (totales).

## Añadir una pantalla

1. Prototipo, y aprobarlo.
2. Lectura en `queries.ts`; cuentas en `month.ts`, con su test.
3. Pantalla con `g-title`, `g-card` y los estados `Loading` y `Failed` de `Status.tsx`.
4. Ruta en `App.tsx`.
5. `npm run lint`, `npx vitest run` y `npm run build`. Mirarla a 320, 390, 768 y 1280 px, en claro, oscuro y blanco y negro.

## En el móvil, a pantalla completa

Añadir, Cuenta (`g-focus` con `ScreenHead`) y los diálogos con `full` ocupan todo el móvil. Los botones de un formulario van en `FormEnd`, siempre a la vista. Lo pequeño, como cambiar un límite, es un `Dialog` normal, que sale desde abajo.

## Cambiar un color

Se cambia en `tokens.css`. Del fondo (`--page`) hay copia en `ThemeContext.tsx`, `index.html` y `manifest.json`.
