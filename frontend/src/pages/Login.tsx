import React, { useState } from 'react';
import { Step } from '../components/Step';
import { useAuth } from '../contexts/AuthContext';
import { signInWithGoogle } from '../firebase/auth';

const CLOSED_BY_USER = ['auth/popup-closed-by-user', 'auth/cancelled-popup-request', 'auth/user-cancelled'];

function explain(code: string | undefined, withPassword: boolean): string {
  if (code && CLOSED_BY_USER.includes(code)) return '';
  if (code === 'auth/popup-blocked') return 'El navegador ha bloqueado la ventana de Google. Permítela y vuelve a intentarlo.';
  if (code === 'auth/network-request-failed') return 'No hay conexión. Compruébala y vuelve a intentarlo.';
  if (code === 'auth/too-many-requests') return 'Demasiados intentos. Espera unos minutos y vuelve a probar.';
  if (code === 'auth/user-disabled') return 'Esta cuenta está desactivada.';
  return withPassword ? 'El correo o la contraseña no son correctos.' : 'No hemos podido entrar con Google. Vuelve a intentarlo.';
}

const Login: React.FC = () => {
  const { signIn } = useAuth();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [withPassword, setWithPassword] = useState(false);

  // The route changes by itself once the account is known.
  // The Google button is never disabled: an installed iPhone app is not told when its window closes.
  const withGoogle = () => {
    setError('');
    signInWithGoogle().catch((e) => setError(explain(e?.code, false)));
  };

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError('');
    setBusy(true);
    try {
      await signIn(String(form.get('email')), String(form.get('password')));
    } catch (e) {
      setError(explain((e as { code?: string }).code, true));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Step
      title="Apunta tus gastos desde WhatsApp"
      actions={
        <>
          {error && <p role="alert" className="g-alert g-small">{error}</p>}
          {withPassword ? (
            <form className="g-actions" onSubmit={submit}>
              <div>
                <label className="g-label" htmlFor="email">Correo</label>
                <input className="g-input" id="email" name="email" type="email" autoComplete="email" required />
              </div>
              <div>
                <label className="g-label" htmlFor="password">Contraseña</label>
                <input className="g-input" id="password" name="password" type="password" autoComplete="current-password" required />
              </div>
              <button type="submit" className="g-button g-primary g-large" disabled={busy}>Entrar</button>
              <button type="button" className="g-link" onClick={() => setWithPassword(false)}>Entrar con Google</button>
            </form>
          ) : (
            <>
              <button type="button" className="g-button g-primary g-large" onClick={withGoogle}>
                Entrar con Google
              </button>
              <button type="button" className="g-link" onClick={() => setWithPassword(true)}>Tengo contraseña</button>
              <p className="g-muted g-small" style={{ textAlign: 'center' }}>Necesitas una invitación para entrar.</p>
            </>
          )}
        </>
      }
    >
      <p className="g-muted">Escribe «12,50 supermercado» y Guita lo guarda. Aquí ves en qué se va el mes.</p>
    </Step>
  );
};

export default Login;
