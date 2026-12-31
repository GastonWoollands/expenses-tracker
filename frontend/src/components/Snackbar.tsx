import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';

interface Notice { text: string; undo?: () => void }
type Notify = (text: string, undo?: () => void) => void;

const NotifyContext = createContext<Notify>(() => {});

/** Says what just happened, once, at the bottom. With `undo`, it offers the way back instead of asking before. */
// eslint-disable-next-line react-refresh/only-export-components -- hook paired with its provider
export const useNotify = () => useContext(NotifyContext);

export const SnackbarProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [notice, setNotice] = useState<(Notice & { id: number }) | null>(null);
  const [held, setHeld] = useState(false);
  const notify = useCallback<Notify>((text, undo) => setNotice({ text, undo, id: Date.now() }), []);
  const close = useCallback(() => { setNotice(null); setHeld(false); }, []);

  // Undoing needs time to read and decide, and more if the pointer or the focus is already on it.
  React.useEffect(() => {
    if (!notice || held) return;
    const timer = setTimeout(close, notice.undo ? 10_000 : 5_000);
    return () => clearTimeout(timer);
  }, [notice, held, close]);

  const hold = useMemo(() => ({
    onMouseEnter: () => setHeld(true), onMouseLeave: () => setHeld(false),
    onFocus: () => setHeld(true), onBlur: () => setHeld(false),
  }), []);

  return (
    <NotifyContext.Provider value={notify}>
      {children}
      <div aria-live="polite" aria-atomic>
        {notice && (
          <div className="g-snackbar" key={notice.id} {...hold}>
            <span>{notice.text}</span>
            {notice.undo
              ? <button type="button" onClick={() => { notice.undo?.(); close(); }}>Deshacer</button>
              : <button type="button" onClick={close}>Cerrar</button>}
          </div>
        )}
      </div>
    </NotifyContext.Provider>
  );
};
