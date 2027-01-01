import React, { useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { CircleUserRound, Home, List, PieChart } from 'lucide-react';
import { Brand } from './Step';
import ExpenseChat from './ExpenseChat';

const SCREENS = [
  { to: '/dashboard', name: 'Inicio', Icon: Home },
  { to: '/movements', name: 'Movimientos', Icon: List },
  { to: '/plan', name: 'Plan', Icon: PieChart },
];

/** Screens with their own main action, or with none. */
const NO_ADD = ['/expenses', '/plan', '/analytics', '/account'];

const Layout: React.FC = () => {
  const [asking, setAsking] = useState(false);
  const { pathname } = useLocation();

  return (
    <div className="g-shell">
      <header className="g-top">
        <Link to="/dashboard" aria-label="Guita, inicio" className="text-ink no-underline"><Brand /></Link>
        <nav aria-label="Principal">
          {SCREENS.map(({ to, name }) => <NavLink key={to} to={to}>{name}</NavLink>)}
        </nav>
        <div className="g-top-actions">
          <button type="button" className="g-button" onClick={() => setAsking(true)}>Preguntar</button>
          {pathname !== '/expenses' && <Link className="g-button g-primary" to="/expenses">Añadir gasto</Link>}
          <Link className="g-button g-icon" to="/account" aria-label="Cuenta"><CircleUserRound size={22} aria-hidden /></Link>
        </div>
      </header>
      <main><Outlet /></main>
      {!NO_ADD.includes(pathname) && (
        <section aria-label="Acción principal" className="g-add-bar"><Link className="g-button g-primary" to="/expenses">Añadir gasto</Link></section>
      )}
      <nav aria-label="Principal, móvil" className="g-tabs">
        {SCREENS.map(({ to, name, Icon }) => <NavLink key={to} to={to}><Icon size={22} aria-hidden />{name}</NavLink>)}
      </nav>
      <ExpenseChat open={asking} onClose={() => setAsking(false)} />
    </div>
  );
};

export default Layout;
