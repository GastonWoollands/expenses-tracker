import React from 'react';
import { Step } from '../components/Step';
import { useAuth } from '../contexts/AuthContext';

/** Signed in, but Guita did not let them in or did not answer. */
const NoAccess: React.FC = () => {
  const { access, user, logout, retry } = useAuth();
  const otherAccount = <button type="button" className="g-button g-primary g-large" onClick={logout}>Usar otra cuenta</button>;

  if (access === 'not_invited') {
    return (
      <Step title="Esta cuenta no tiene invitación" actions={otherAccount}>
        <p>Has entrado como <strong>{user?.email}</strong>.</p>
        <p className="g-muted">
          Si te invitaron con otro correo, entra con esa cuenta. Si no, pide la invitación a quien te habló de Guita.
        </p>
      </Step>
    );
  }
  return (
    <Step
      title="Guita no responde"
      actions={
        <>
          <button type="button" className="g-button g-primary g-large" onClick={retry}>Reintentar</button>
          <button type="button" className="g-link" onClick={logout}>Salir</button>
        </>
      }
    >
      <p className="g-muted">Tus gastos siguen guardados. Comprueba tu conexión y vuelve a intentarlo.</p>
    </Step>
  );
};

export default NoAccess;
