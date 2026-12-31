import React from 'react';

/** While the first data arrives: the shape of what is coming, so that nothing jumps. */
export const Loading: React.FC<{ blocks?: number[] }> = ({ blocks = [90, 320, 200] }) => (
  <div role="status" className="flex flex-col gap-5">
    <span className="sr-only">Cargando</span>
    {blocks.map((height, i) => <div key={i} className="g-skeleton" style={{ height }} />)}
  </div>
);

export const Failed: React.FC<{ what: string; retry: () => void }> = ({ what, retry }) => (
  <section role="alert" className="g-card flex flex-col items-start gap-4">
    <div>
      <h2 className="g-heading">No se ha podido cargar {what}</h2>
      <p className="g-muted">Comprueba la conexión y vuelve a intentarlo.</p>
    </div>
    <button type="button" className="g-button" onClick={retry}>Reintentar</button>
  </section>
);
