import React from 'react';

export const Brand: React.FC = () => (
  <div className="g-brand">
    <svg width="28" height="28" viewBox="0 0 32 32" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="16" cy="4" r="1.6" />
      <path d="M16 6v3" />
      <rect x="9" y="9" width="14" height="8.5" rx="3" />
      <rect x="12" y="12" width="8" height="2.6" rx="1.3" />
      <rect x="9" y="17.5" width="14" height="11.5" rx="3" />
      <path d="M9 19H7.5A1.5 1.5 0 0 0 6 20.5V25M23 19h1.5a1.5 1.5 0 0 1 1.5 1.5V25" />
    </svg>
    <span>Guita</span>
  </div>
);

/** A full screen with one thing to do. */
export const Step: React.FC<{ title: string; children?: React.ReactNode; actions: React.ReactNode }> = ({
  title, children, actions,
}) => (
  <div className="guita" lang="es">
    <div className="g-step">
      <Brand />
      <main>
        <h1>{title}</h1>
        {children}
      </main>
      <div className="g-actions">{actions}</div>
    </div>
  </div>
);
