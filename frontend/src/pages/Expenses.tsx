import React from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ExpenseForm } from '../components/ExpenseForm';
import { ScreenHead } from '../components/ScreenHead';
import { useNotify } from '../components/Snackbar';
import { categoryName } from '../config/categories';
import { useExpenseChanges, useSaveExpense } from '../data/queries';
import { currentMonth } from '../utils/formatters';

const Expenses: React.FC = () => {
  const fixed = useSearchParams()[0].get('repite') === 'mes';
  const save = useSaveExpense();
  const { remove } = useExpenseChanges();
  const navigate = useNavigate();
  const notify = useNotify();

  return (
    <div className="g-focus">
      <ScreenHead title={fixed ? 'Añadir gasto fijo' : 'Añadir gasto'} />
      <section className="g-card">
        <ExpenseForm
          repeat={fixed ? 'monthly' : null}
          onSave={async (values, repeat) => {
            const created = await save(values, repeat);
            if (!created) {
              notify('Gasto fijo guardado');
              return navigate('/plan?ver=fijos', { replace: true });
            }
            notify(`Guardado en ${categoryName(values.category)}`, () => remove.mutate(created.id, { onError: () => notify('No se ha podido deshacer. Bórralo en Movimientos.') }));
            const month = values.date.slice(0, 7);
            navigate(month === currentMonth() ? '/movements' : `/movements?mes=${month}`, { replace: true });
          }}
        />
      </section>
    </div>
  );
};

export default Expenses;
