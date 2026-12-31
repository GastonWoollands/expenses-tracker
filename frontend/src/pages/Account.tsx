import React from 'react';
import { ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { ScreenHead } from '../components/ScreenHead';
import { useNotify } from '../components/Snackbar';
import { useAuth } from '../contexts/AuthContext';
import { useTheme } from '../contexts/ThemeContext';

const MODES = [['light', 'Claro'], ['dark', 'Oscuro'], ['system', 'Automático']] as const;

const Row: React.FC<{ to: string; name: string; note: string }> = ({ to, name, note }) => (
  <Link className="g-line" to={to}>{name}<span className="g-muted flex items-center gap-1 font-normal">{note}<ChevronRight size={18} aria-hidden /></span></Link>
);

const Account: React.FC = () => {
  const { user, logout, profile, whatsApp } = useAuth();
  const { theme, setTheme, visualTheme, setVisualTheme } = useTheme();
  const notify = useNotify();
  const name = profile?.display_name || profile?.name;

  return (
    <div className="g-focus">
      <ScreenHead title={name || 'Cuenta'} note={user?.email} />
      <section className="g-card py-0!">
        <Row to="/analytics" name="Análisis" note="Meses y categorías" />
        <Row to="/connect" name="WhatsApp" note={whatsApp?.connected ? 'Conectado' : 'Sin conectar'} />
        {profile?.is_admin && <Row to="/people" name="Personas" note="Quién puede entrar" />}
      </section>
      <section className="g-card flex flex-col gap-3.5">
        <h2 className="g-heading">Aspecto</h2>
        <div role="group" aria-label="Tema" className="flex gap-2">
          {MODES.map(([key, label]) => (
            <button key={key} type="button" className="g-button g-segment" aria-pressed={theme === key} onClick={() => setTheme(key)}>{label}</button>
          ))}
        </div>
        <label className="flex min-h-11 items-center justify-between font-medium">
          Blanco y negro
          <input type="checkbox" className="size-[22px] accent-accent" checked={visualTheme === 'nothing'} onChange={(e) => setVisualTheme(e.target.checked ? 'nothing' : 'default')} />
        </label>
      </section>
      <button type="button" className="g-button" onClick={() => logout().catch(() => notify('No se ha podido cerrar la sesión. Vuelve a intentarlo.'))}>Cerrar sesión</button>
    </div>
  );
};

export default Account;
