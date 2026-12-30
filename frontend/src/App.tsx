/**
 * Main App component with routing and authentication
 */

import React from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { ThemeProvider } from './contexts/ThemeContext';
import { Login, ConnectWhatsApp, People, NoAccess, Dashboard, Expenses, Budget, Analytics, FixedExpenses } from './pages';
import { Layout, LoadingSpinner } from './components';
import ErrorBoundary from './components/ErrorBoundary';

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { access } = useAuth();

  if (access === 'loading') return <LoadingSpinner />;
  if (access === 'signed_out') return <Navigate to="/login" replace />;
  if (access !== 'granted') return <NoAccess />;
  return <>{children}</>;
};

const PublicRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { access, whatsApp } = useAuth();

  if (access === 'loading') return <LoadingSpinner />;
  if (access === 'signed_out') return <>{children}</>;
  if (access !== 'granted') return <NoAccess />;
  return <Navigate to={whatsApp?.connected ? '/dashboard' : '/connect'} replace />;
};

const AppRoutes: React.FC = () => {
  try {
    return (
      <Router>
        <ThemeProvider>
          <AuthProvider>
            <Routes>
            {/* Public routes */}
            <Route
              path="/login"
              element={
                <PublicRoute>
                  <Login />
                </PublicRoute>
              }
            />
            <Route path="/connect" element={<ProtectedRoute><ConnectWhatsApp /></ProtectedRoute>} />
            <Route path="/people" element={<ProtectedRoute><People /></ProtectedRoute>} />

            {/* Protected routes */}
            <Route
              path="/"
              element={
                <ProtectedRoute>
                  <Layout />
                </ProtectedRoute>
              }
            >
              <Route index element={<Navigate to="/dashboard" replace />} />
              <Route path="dashboard" element={<ErrorBoundary><Dashboard /></ErrorBoundary>} />
              <Route path="expenses" element={<ErrorBoundary><Expenses /></ErrorBoundary>} />
              <Route path="fixed-expenses" element={<ErrorBoundary><FixedExpenses /></ErrorBoundary>} />
              <Route path="budget" element={<ErrorBoundary><Budget /></ErrorBoundary>} />
              <Route path="analytics" element={<ErrorBoundary><Analytics /></ErrorBoundary>} />
            </Route>

            {/* Catch all route */}
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
          </AuthProvider>
        </ThemeProvider>
      </Router>
    );
  } catch (error) {
    console.error('Error in AppRoutes:', error);
    return <div style={{ padding: '20px', color: 'red' }}>Error: {String(error)}</div>;
  }
};

const App: React.FC = () => {
  return <AppRoutes />;
};

export default App;