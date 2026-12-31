import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const fake = vi.hoisted(() => ({
  user: null as null | { uid: string; email: string },
  google: vi.fn(),
  password: vi.fn(),
  api: {
    getProfile: vi.fn(), getWhatsAppStatus: vi.fn(), linkWhatsApp: vi.fn(),
    getPeople: vi.fn(), invitePerson: vi.fn(), removePerson: vi.fn(),
  },
}));

vi.mock('../../firebase/auth', () => ({
  onAuthStateChange: (callback: (user: unknown) => void) => { callback(fake.user); return () => {}; },
  formatAuthUser: (user: unknown) => user,
  signInWithGoogle: fake.google,
  signIn: fake.password,
  logout: vi.fn(async () => ({ error: null })),
}));
vi.mock('../../services/api', async (original) => ({
  ...(await original<typeof import('../../services/api')>()),
  apiService: fake.api,
}));
vi.mock('../Dashboard', () => ({ default: () => <p>El mes</p> }));

import App from '../../App';
import { ApiError } from '../../services/api';

const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const open = async (path: string) => {
  window.history.pushState({}, '', path);
  render(<App />);
  await settle();
};
const status = (connected: boolean, waiting_for_code = false) =>
  ({ connected, waiting_for_code, phone_ending: connected ? '12' : null });

beforeEach(() => {
  vi.useFakeTimers();
  vi.resetAllMocks();
  fake.user = { uid: 'u', email: 'ana@example.com' };
  fake.api.getProfile.mockResolvedValue({ uid: 'u', email: 'ana@example.com', name: 'Ana', display_name: null, is_admin: true });
  fake.api.getWhatsAppStatus.mockResolvedValue(status(false, true));
  fake.api.linkWhatsApp.mockImplementation(async () => ({
    message: 'Conectar Guita K7M4-Q2XR', url: 'https://wa.me/1?text=x', expires_at: new Date(Date.now() + 600_000).toISOString(),
  }));
  fake.api.getPeople.mockResolvedValue([
    { email: 'ana@example.com', is_admin: true, has_signed_in: true, whatsapp_connected: true },
    { email: 'leo@example.com', is_admin: false, has_signed_in: false, whatsapp_connected: false },
  ]);
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

test('signed out: only the way in', async () => {
  fake.user = null;
  await open('/dashboard');
  expect(screen.getByText('Necesitas una invitación para entrar.')).toBeInTheDocument();
  expect(fake.api.getProfile).not.toHaveBeenCalled();
});

test('closing the Google window is not an error; a blocked one is explained', async () => {
  fake.user = null;
  await open('/login');
  fake.google.mockRejectedValueOnce({ code: 'auth/popup-closed-by-user' });
  fireEvent.click(screen.getByText('Entrar con Google'));
  await settle();
  expect(screen.queryByRole('alert')).toBeNull();
  fake.google.mockRejectedValueOnce({ code: 'auth/popup-blocked' });
  fireEvent.click(screen.getByText('Entrar con Google'));
  await settle();
  expect(screen.getByRole('alert')).toHaveTextContent('bloqueado');
});

test('not invited is told apart from a server that does not answer', async () => {
  fake.api.getProfile.mockRejectedValue(new ApiError(403, 'not_invited'));
  await open('/dashboard');
  expect(screen.getByText('Esta cuenta no tiene invitación')).toBeInTheDocument();
  expect(screen.queryByText('El mes')).toBeNull();
  cleanup();

  fake.api.getProfile.mockRejectedValueOnce(new Error('network'));
  await open('/dashboard');
  expect(screen.getByText('Guita no responde')).toBeInTheDocument();
  fake.api.getProfile.mockResolvedValue({ uid: 'u', email: 'ana@example.com', is_admin: false });
  fireEvent.click(screen.getByText('Reintentar'));
  await settle();
  expect(screen.getByText('El mes')).toBeInTheDocument();
});

test('first visit goes to connect WhatsApp, and the screen changes when the message arrives', async () => {
  await open('/login');
  expect(screen.getByText('Hola, Ana. Conecta tu WhatsApp')).toBeInTheDocument();
  expect(screen.getByText('Conectar Guita K7M4-Q2XR')).toBeInTheDocument();
  expect(fake.api.linkWhatsApp).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText('Abrir WhatsApp'));
  expect(screen.getByText('Esperando tu mensaje')).toBeInTheDocument();
  await wait(3000);
  expect(screen.getByText('Esperando tu mensaje')).toBeInTheDocument();
  fake.api.getWhatsAppStatus.mockResolvedValue(status(true));
  await wait(3000);
  expect(screen.getByText('WhatsApp conectado')).toBeInTheDocument();
});

test('changing number waits for the new message instead of showing the old number as done', async () => {
  fake.api.getWhatsAppStatus.mockResolvedValue(status(true, true));
  await open('/connect');
  fireEvent.click(screen.getByText('Conectar otro número'));
  await settle();
  expect(fake.api.linkWhatsApp).toHaveBeenCalledTimes(1);
  await wait(3000);
  expect(screen.queryByText('WhatsApp conectado')).toBeNull();
  fake.api.getWhatsAppStatus.mockResolvedValue(status(true));
  await wait(3000);
  expect(screen.getByText('WhatsApp conectado')).toBeInTheDocument();
});

test('an expired code offers another one', async () => {
  await open('/connect');
  await wait(603_000);
  expect(screen.getByText('El código ha caducado')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Pedir otro código'));
  await settle();
  expect(screen.getByText('Conectar Guita K7M4-Q2XR')).toBeInTheDocument();
});

test('a message that arrives in the last seconds counts as connected', async () => {
  await open('/connect');
  await wait(597_000);
  fake.api.getWhatsAppStatus.mockResolvedValue(status(true));
  await wait(3000);
  expect(screen.getByText('WhatsApp conectado')).toBeInTheDocument();
});

test('changing number: an unused code that expires is not a new connection', async () => {
  fake.api.getWhatsAppStatus.mockResolvedValue(status(true, true));
  await open('/connect');
  fireEvent.click(screen.getByText('Conectar otro número'));
  await settle();
  await wait(603_000);
  expect(screen.getByText('El código ha caducado')).toBeInTheDocument();
});

test('a check that answers late never undoes what is on screen', async () => {
  await open('/connect');
  const answers: Array<(value: unknown) => void> = [];
  fake.api.getWhatsAppStatus.mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
  await wait(30_000);
  expect(answers).toHaveLength(1);
  fireEvent.click(screen.getByText('Ahora no'));
  answers[0](status(true));
  await settle();
  expect(screen.getByText('El mes')).toBeInTheDocument();
});

test('a connected person can reach the page to change number', async () => {
  fake.api.getWhatsAppStatus.mockResolvedValue(status(true));
  await open('/dashboard');
  fireEvent.click(screen.getByLabelText('Cuenta'));
  await settle();
  fireEvent.click(screen.getByText('WhatsApp'));
  await settle();
  expect(screen.getByText('Conectar otro número')).toBeInTheDocument();
});

test('a Google window that never answers does not block the page', async () => {
  fake.user = null;
  await open('/login');
  fake.google.mockReturnValue(new Promise(() => {}));
  fireEvent.click(screen.getByText('Entrar con Google'));
  await settle();
  expect(screen.getByText('Entrar con Google')).toBeEnabled();
});

test.each([
  ['auth/invalid-credential', 'no son correctos'],
  ['auth/network-request-failed', 'No hay conexión'],
  ['auth/too-many-requests', 'Demasiados intentos'],
])('password sign-in explains %s', async (code, text) => {
  fake.user = null;
  fake.password.mockResolvedValue({ user: null, error: { code, message: 'x' } });
  await open('/login');
  fireEvent.click(screen.getByText('Tengo contraseña'));
  fireEvent.change(screen.getByLabelText('Correo'), { target: { value: 'ana@example.com' } });
  fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'x' } });
  fireEvent.click(screen.getByText('Entrar'));
  await settle();
  expect(screen.getByRole('alert')).toHaveTextContent(text);
});

test('people: invite, remove, and nobody else gets in', async () => {
  await open('/people');
  expect(screen.getByText('Tú')).toBeInTheDocument();
  expect(screen.getAllByText('Quitar')).toHaveLength(1);

  fake.api.invitePerson.mockResolvedValue({ invited: true });
  fireEvent.change(screen.getByLabelText('Correo de su cuenta de Google'), { target: { value: ' Eva@Example.com ' } });
  fireEvent.click(screen.getByText('Invitar'));
  await settle();
  expect(fake.api.invitePerson).toHaveBeenCalledWith('eva@example.com');
  expect(screen.getByRole('status')).toHaveTextContent('ya puede entrar');

  fireEvent.click(screen.getByText('Quitar'));
  await settle();
  expect(fake.api.removePerson).toHaveBeenCalledWith('leo@example.com');
  cleanup();

  fake.api.getProfile.mockResolvedValue({ uid: 'u', email: 'ana@example.com', is_admin: false });
  fake.api.getPeople.mockClear();
  await open('/people');
  expect(screen.getByText('El mes')).toBeInTheDocument();
  expect(fake.api.getPeople).not.toHaveBeenCalled();
});
