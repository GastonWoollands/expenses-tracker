import React from 'react';
import { X } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';

/** Title of the screens that take the whole phone, with the way back to where one was. */
export const ScreenHead: React.FC<{ title: string; note?: string | null }> = ({ title, note }) => {
  const navigate = useNavigate();
  const { key } = useLocation();
  return (
    <div className="g-screen-head">
      <div className="min-w-0">
        <h1 className="g-title">{title}</h1>
        {note && <p className="g-muted m-0 truncate">{note}</p>}
      </div>
      {/* 'default': opened from a saved address, with nowhere to go back to. */}
      <button type="button" className="g-button g-icon" aria-label="Cerrar" onClick={() => (key === 'default' ? navigate('/dashboard') : navigate(-1))}><X size={20} aria-hidden /></button>
    </div>
  );
};
