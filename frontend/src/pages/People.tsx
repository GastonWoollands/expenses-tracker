import React, { useCallback, useEffect, useState } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { Brand } from '../components/Step';
import { useAuth } from '../contexts/AuthContext';
import { ApiError, apiService } from '../services/api';
import type { Person } from '../services/api';

const FAILED = 'No se ha podido guardar. Vuelve a intentarlo.';

const People: React.FC = () => {
  const { profile } = useAuth();
  const [people, setPeople] = useState<Person[] | null>(null);
  const [email, setEmail] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setPeople(await apiService.getPeople());
    } catch {
      setNotice('No se ha podido cargar la lista. Vuelve a abrir esta página.');
    }
  }, []);

  const isAdmin = profile?.is_admin ?? false;
  useEffect(() => { if (isAdmin) load(); }, [isAdmin, load]);

  if (!isAdmin) return <Navigate to="/dashboard" replace />;

  const invite = async (event: React.FormEvent) => {
    event.preventDefault();
    const address = email.trim().toLowerCase();
    setBusy(true);
    try {
      const { invited } = await apiService.invitePerson(address);
      setNotice(invited ? `${address} ya puede entrar. Mándale el enlace.` : `${address} ya tiene invitación.`);
      setEmail('');
      await load();
    } catch (e) {
      setNotice(e instanceof ApiError && e.status === 422 ? 'Escribe un correo completo, como nombre@gmail.com.' : FAILED);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (person: Person) => {
    setBusy(true);
    try {
      await apiService.removePerson(person.email);
      setNotice(`${person.email} ya no puede entrar. Sus gastos se conservan por si vuelve.`);
      await load();
    } catch {
      setNotice(FAILED);
    } finally {
      setBusy(false);
    }
  };

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.origin);
      setNotice('Enlace copiado.');
    } catch {
      setNotice(`Copia este enlace: ${window.location.origin}`);
    }
  };

  return (
    <div className="g-screen">
      <div className="g-page">
        <header>
          <Brand />
          <Link className="g-link" to="/dashboard">Volver a mis gastos</Link>
        </header>
        <main style={{ display: 'grid', gap: 24 }}>
          <div>
            <h1>Personas</h1>
            <p className="g-muted" style={{ marginTop: 8 }}>Solo entra quien tú invites. Cada persona ve únicamente sus propios gastos.</p>
          </div>

          <form className="g-card" onSubmit={invite} noValidate>
            <label className="g-label" htmlFor="invite-email">Correo de su cuenta de Google</label>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              <input
                className="g-input" style={{ flex: '1 1 260px', width: 'auto' }} id="invite-email" type="email" autoComplete="off"
                placeholder="nombre@gmail.com" value={email} onChange={(e) => setEmail(e.target.value)}
              />
              <button type="submit" className="g-button g-primary" disabled={busy}>Invitar</button>
              <button type="button" className="g-button" onClick={copyLink}>Copiar enlace</button>
            </div>
            <p role="status" style={{ minHeight: 22, paddingTop: 10 }}>{notice}</p>
          </form>

          {people && (
            <div className="g-card" style={{ padding: '8px 12px' }}>
              <table className="g-table g-stack g-people" role="table">
                <thead role="rowgroup">
                  <tr role="row">
                    <th scope="col" role="columnheader">Persona</th>
                    <th scope="col" role="columnheader">Acceso</th>
                    <th scope="col" role="columnheader">WhatsApp</th>
                    <th scope="col" role="columnheader"><span className="sr-only">Acción</span></th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  {people.map((person) => (
                    <tr key={person.email} role="row">
                      <th scope="row" role="rowheader" style={{ fontWeight: 500 }}>{person.email === profile?.email.toLowerCase() ? 'Tú' : person.email}</th>
                      <td role="cell">{person.is_admin ? 'Administra Guita' : person.has_signed_in ? 'Ha entrado' : 'Aún no ha entrado'}</td>
                      <td role="cell" className={person.whatsapp_connected ? undefined : 'g-muted'}>{person.whatsapp_connected ? 'Conectado' : 'Sin conectar'}</td>
                      <td role="cell" style={{ textAlign: 'right' }}>
                        {!person.is_admin && (
                          <button type="button" className="g-button" disabled={busy} aria-label={`Quitar acceso a ${person.email}`} onClick={() => remove(person)}>
                            Quitar
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </main>
      </div>
    </div>
  );
};

export default People;
