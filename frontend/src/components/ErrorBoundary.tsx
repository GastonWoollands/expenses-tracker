/**
 * Error Boundary to catch React component errors and prevent blank screens
 */

import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('ErrorBoundary caught an error:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback || (
        <section role="alert" className="g-card flex flex-col items-start gap-4">
          <div>
            <h2 className="g-heading">Esta pantalla ha fallado</h2>
            <p className="g-muted m-0">Tus gastos están guardados. Vuelve a cargarla.</p>
          </div>
          <button type="button" className="g-button" onClick={() => window.location.reload()}>Volver a cargar</button>
        </section>
      );
    }

    return this.props.children;
  }
}

export default ErrorBoundary;

