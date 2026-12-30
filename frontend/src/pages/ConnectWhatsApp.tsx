import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { QRCodeSVG } from 'qrcode.react';
import { Step } from '../components/Step';
import { useAuth } from '../contexts/AuthContext';
import { apiService } from '../services/api';
import type { WhatsAppLink } from '../services/api';

const CHECK_EVERY_MS = 3000;

type Stage = 'connected' | 'loading' | 'ready' | 'waiting' | 'expired' | 'error';

const ConnectWhatsApp: React.FC = () => {
  const { profile, whatsApp, setWhatsApp } = useAuth();
  const [stage, setStage] = useState<Stage>(whatsApp?.connected ? 'connected' : 'loading');
  const [link, setLink] = useState<WhatsAppLink | null>(null);
  const asked = useRef(false);

  const newCode = useCallback(async () => {
    setStage('loading');
    try {
      setLink(await apiService.linkWhatsApp());
      setStage('ready');
    } catch {
      setStage('error');
    }
  }, []);

  useEffect(() => {
    // Each request replaces the previous code, so ask only once even if the effect runs twice.
    if (stage !== 'loading' || asked.current) return;
    asked.current = true;
    newCode();
  }, [stage, newCode]);

  const watching = stage === 'ready' || stage === 'waiting';
  useEffect(() => {
    if (!watching || !link) return;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      const expired = Date.now() >= new Date(link.expires_at).getTime();
      try {
        const status = await apiService.getWhatsAppStatus();
        // The code is used up when its message arrives. Once expired that proves nothing, but
        // a number that was not there before does: the message came at the last moment.
        const newNumber = status.phone_ending !== (whatsApp?.phone_ending ?? null);
        if (status.connected && (newNumber || (!status.waiting_for_code && !expired))) {
          setWhatsApp(status);
          setStage('connected');
          return;
        }
      } catch {
        // A failed check is not a failed connection: try again on the next one.
      }
      if (expired) setStage('expired');
    }, CHECK_EVERY_MS);
    return () => clearInterval(timer);
  }, [watching, link, whatsApp, setWhatsApp]);

  const later = <Link className="g-link" to="/dashboard">Ahora no</Link>;

  if (stage === 'connected') {
    return (
      <Step
        title="WhatsApp conectado"
        actions={
          <>
            <Link className="g-button g-primary g-large" to="/dashboard">Ver mi mes</Link>
            <button type="button" className="g-link" onClick={newCode}>Conectar otro número</button>
          </>
        }
      >
        <p>Guita reconoce los mensajes que envíes desde el número que acaba en <strong>{whatsApp?.phone_ending}</strong>.</p>
        <p className="g-muted">Prueba a escribirle tu último gasto.</p>
      </Step>
    );
  }

  if (stage === 'expired' || stage === 'error') {
    return (
      <Step
        title={stage === 'expired' ? 'El código ha caducado' : 'No hemos podido crear el código'}
        actions={<><button type="button" className="g-button g-primary g-large" onClick={newCode}>Pedir otro código</button>{later}</>}
      >
        <p className="g-muted">
          {stage === 'expired' ? 'Han pasado más de 10 minutos. Pide otro y envía el mensaje nuevo.' : 'Comprueba tu conexión y vuelve a intentarlo.'}
        </p>
      </Step>
    );
  }

  const name = profile?.name || profile?.display_name?.split(' ')[0];
  const waiting = stage === 'waiting';
  return (
    <Step
      title={waiting ? 'Esperando tu mensaje' : `${name ? `Hola, ${name}. ` : ''}Conecta tu WhatsApp`}
      actions={
        <>
          {link && stage !== 'loading' ? (
            <a className={`g-button g-large${waiting ? '' : ' g-primary'}`} href={link.url} target="_blank" rel="noreferrer" onClick={() => setStage('waiting')}>
              {waiting ? 'Volver a abrir WhatsApp' : 'Abrir WhatsApp'}
            </a>
          ) : (
            <button type="button" className="g-button g-primary g-large" disabled>Preparando el código…</button>
          )}
          {later}
        </>
      }
    >
      <p className="g-muted">
        {waiting
          ? 'En cuanto lo envíes, esta pantalla cambia sola. El código vale 10 minutos.'
          : 'Se abrirá el chat con este mensaje ya escrito. Envíalo sin cambiarlo y sabremos que el número es tuyo.'}
      </p>
      {link && stage !== 'loading' && (
        <div className="g-card" style={{ display: 'grid', gap: 20 }}>
          <div className="g-qr">
            <QRCodeSVG value={link.url} size={176} marginSize={2} title="Código QR para abrir WhatsApp en el móvil" />
          </div>
          <div>
            <div className="g-muted g-small">Mensaje que vas a enviar</div>
            <div className="g-code">{link.message}</div>
          </div>
        </div>
      )}
    </Step>
  );
};

export default ConnectWhatsApp;
