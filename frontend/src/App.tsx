/**
 * Main App component with routing and authentication
 */

import React, { useMemo } from 'react';
import { QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { ThemeProvider } from './contexts/ThemeContext';
import { Account, Analytics, Login, ConnectWhatsApp, People, NoAccess, Dashboard, Expenses, Movements, Plan } from './pages';
import Layout from './components/Layout';
import LoadingSpinner from './components/LoadingSpinner';
import { SnackbarProvider } from './components/Snackbar';
import { newQueryClient } from './data/queries';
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

/** Each person starts with an empty cache: nobody sees a moment of the expenses of the previous one. */
const DataProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const uid = useAuth().user?.uid;
  const client = useMemo(newQueryClient, [uid]);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
};

const screen = (element: React.ReactNode) => <ErrorBoundary>{element}</ErrorBoundary>;

const App: React.FC = () => (
  <Router>
    <ThemeProvider>
      <AuthProvider>
        <DataProvider>
          <SnackbarProvider>
            <Routes>
              <Route path="/login" element={<PublicRoute><Login /></PublicRoute>} />
              <Route path="/connect" element={<ProtectedRoute><ConnectWhatsApp /></ProtectedRoute>} />
              <Route path="/people" element={<ProtectedRoute><People /></ProtectedRoute>} />
              <Route element={<ProtectedRoute><Layout /></ProtectedRoute>}>
                <Route path="/dashboard" element={screen(<Dashboard />)} />
                <Route path="/movements" element={screen(<Movements />)} />
                <Route path="/plan" element={screen(<Plan />)} />
                <Route path="/expenses" element={screen(<Expenses />)} />
                <Route path="/analytics" element={screen(<Analytics />)} />
                <Route path="/account" element={screen(<Account />)} />
              </Route>
              {/* Addresses of the previous web, which people may have saved. */}
              <Route path="/budget" element={<Navigate to="/plan" replace />} />
              <Route path="/fixed-expenses" element={<Navigate to="/plan" replace />} />
              <Route path="*" element={<Navigate to="/dashboard" replace />} />
            </Routes>
          </SnackbarProvider>
        </DataProvider>
      </AuthProvider>
    </ThemeProvider>
  </Router>
);

export default App;
