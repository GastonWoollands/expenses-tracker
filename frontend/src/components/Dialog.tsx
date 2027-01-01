import React, { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';

/** The browser's own modal: it keeps the focus inside, closes with Esc and gives the focus back. Shown while mounted. `full`: it takes the whole phone. */
export const Dialog: React.FC<{ title: string; full?: boolean; onClose: () => void; children: React.ReactNode }> = ({ title, full, onClose, children }) => {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  const closeFromOutside = (event: React.MouseEvent<HTMLDialogElement>) => {
    if (event.target !== event.currentTarget) return;
    const box = event.currentTarget.getBoundingClientRect();
    const inside = event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
    if (!inside) onClose();
  };

  return (
    <dialog
      ref={dialog} className={`g-dialog ${full ? 'g-full' : ''}`} aria-labelledby={titleId} onMouseDown={closeFromOutside}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
    >
      <div className="flex items-center justify-between gap-3 pb-4">
        <h2 id={titleId} className="g-heading">{title}</h2>
        <button type="button" className="g-button g-icon" aria-label="Cerrar" onClick={onClose}><X size={20} aria-hidden /></button>
      </div>
      {children}
    </dialog>
  );
};
