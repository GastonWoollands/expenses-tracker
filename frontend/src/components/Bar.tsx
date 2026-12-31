import React from 'react';

/** How much of a limit is used. The numbers are always written next to it, so it is only drawn. */
export const Bar: React.FC<{ spent: number; limit: number; over: boolean }> = ({ spent, limit, over }) => (
  <span className="g-bar" data-over={over} aria-hidden="true">
    <i style={{ width: `${limit > 0 ? Math.min(100, (spent / limit) * 100) : 0}%` }} />
  </span>
);
