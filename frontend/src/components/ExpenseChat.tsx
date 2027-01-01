import React, { useEffect, useRef, useState } from 'react';
import { apiService } from '../services/api';
import { Dialog } from './Dialog';

interface Message { id: number; mine: boolean; text: string; failed?: boolean }

const IDEAS = ['¿Cuánto me queda este mes?', '¿En qué gasto más?', '¿Y frente al mes pasado?'];
const FAILED = 'No he podido responder. Vuelve a intentarlo.';

/** The last five questions with their answers, so that "¿y en febrero?" is understood. */
function history(messages: Message[]) {
  return messages
    .flatMap((m, i) => (!m.mine && !m.failed && messages[i - 1]?.mine ? [{ user: messages[i - 1].text, bot: m.text }] : []))
    .slice(-5);
}

/** Questions about the expenses. It stays mounted, so closing it does not lose the conversation. */
const ExpenseChat: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);

  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [messages, busy, open]);
  // After the effect of the dialog, which gives the focus to its first button.
  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => field.current?.focus());
    return () => clearTimeout(timer);
  }, [open]);

  const say = (mine: boolean, said: string, failed = false) => setMessages((list) => [...list, { id: list.length, mine, text: said, failed }]);

  const ask = async (question: string) => {
    if (!question.trim() || busy) return;
    say(true, question.trim());
    setText('');
    setBusy(true);
    try {
      const { answer } = await apiService.queryChatbot(question.trim(), history(messages));
      say(false, answer || FAILED, !answer);
    } catch {
      say(false, FAILED, true);
    } finally {
      setBusy(false);
    }
  };

  if (!open) return null;
  return (
    <Dialog title="Pregunta por tus gastos" full onClose={onClose}>
      <div role="log" aria-label="Conversación" tabIndex={0} className="g-log">
        {messages.length === 0 && <p className="g-muted m-0">Escribe como hablas, o empieza por una de estas.</p>}
        {messages.map((m) => (
          <p key={m.id} className={`m-0 max-w-[85%] rounded-[14px] px-3.5 py-2.5 whitespace-pre-wrap [overflow-wrap:anywhere] ${m.mine ? 'self-end bg-ink text-page' : 'self-start bg-page'}`}>
            <span className="sr-only">{m.mine ? 'Tú: ' : 'Guita: '}</span>{m.text}
          </p>
        ))}
        {busy && <p className="g-muted m-0">Mirando tus gastos…</p>}
        <div ref={end} />
      </div>
      <div role="group" aria-label="Preguntas frecuentes" className="flex flex-wrap gap-2 pt-4">
        {IDEAS.map((idea) => <button key={idea} type="button" className="g-chip" disabled={busy} onClick={() => ask(idea)}>{idea}</button>)}
      </div>
      <form className="flex gap-2 pt-3" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <input ref={field} className="g-input" aria-label="Pregunta" placeholder="Escribe una pregunta" maxLength={500} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
        <button type="submit" className="g-button g-primary" disabled={busy || !text.trim()}>Enviar</button>
      </form>
    </Dialog>
  );
};

export default ExpenseChat;
