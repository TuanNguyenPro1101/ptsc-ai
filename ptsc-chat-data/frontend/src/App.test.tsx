import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { mockUseChat } = vi.hoisted(() => ({
  mockUseChat: vi.fn(),
}));

const { mockUseAuth } = vi.hoisted(() => ({
  mockUseAuth: vi.fn(),
}));

vi.mock('./hooks/useChat', () => ({
  useChat: mockUseChat,
}));

vi.mock('./hooks/useAuth', () => ({
  useAuth: mockUseAuth,
}));

vi.mock('./components/ChatPanel', () => ({
  ChatPanel: () => <div data-testid="chat-panel">chat panel</div>,
}));

vi.mock('./components/ResultPanel', () => ({
  ResultPanel: () => <div data-testid="result-panel">result panel</div>,
}));

vi.mock('./components/CookieConsent', () => ({
  CookieConsentBanner: () => <div data-testid="cookie-consent">cookie consent</div>,
  useCookieConsent: () => ({ consent: 'accepted', accept: vi.fn() }),
}));

vi.mock('./pages/LandingPage', () => ({
  default: () => <div data-testid="landing-page">landing page</div>,
}));

vi.mock('./pages/PublicInfoPage', () => ({
  default: () => <div data-testid="public-info-page">public info page</div>,
}));

vi.mock('./components/LoginPage', () => ({
  LoginPage: () => <div data-testid="login-page">login page</div>,
}));

import App from './App';

const RESULT_DATA = {
  question: 'test',
  sql: 'SELECT 1',
  columns: ['value'],
  rows: [{ value: 1 }],
  charts: [],
  insight: {
    summary: 'ok',
    trends: [],
    anomalies: [],
    causes: [],
    actions: [],
    confidence: 0.9,
    data_sources: [],
  },
  entity_resolutions: [],
  cached: false,
  latency_ms: 1,
};

describe('App responsive shell', () => {
  beforeEach(() => {
    window.history.pushState({}, '', '/dashboard');
    mockUseAuth.mockReturnValue({
      user: null,
      session: null,
      loading: false,
    });
    mockUseChat.mockReturnValue({
      messages: [
        { id: '1', role: 'user', content: 'hello', createdAt: '2026-05-13T00:00:00.000Z' },
        { id: '2', role: 'assistant', content: 'ok', createdAt: '2026-05-13T00:00:01.000Z', data: RESULT_DATA },
      ],
      suggestions: [],
      sendMessage: vi.fn(),
      retryMessage: vi.fn(),
      clarifyMessage: vi.fn(),
      sessionTitle: 'Test session',
      sessions: [],
      currentSessionId: 'session-1',
      newChat: vi.fn(),
      loadSession: vi.fn(),
      renameCurrentSession: vi.fn(),
      renameSession: vi.fn(),
      deleteSession: vi.fn(),
      isAwaitingFirstResponse: false,
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('toggles the mobile chat drawer while preserving desktop layout classes', async () => {
    const user = userEvent.setup();
    const { container } = render(<App />);

    await vi.dynamicImportSettled();
    await screen.findByTestId('result-panel');

    // Desktop sidebar: always hidden on mobile (lg:flex), open by default (data-sidebar-open=true)
    const aside = container.querySelector('aside');
    expect(aside).not.toBeNull();
    expect(aside?.className).toContain('lg:w-[400px]');
    expect(aside?.className).toContain('hidden lg:flex');
    expect(aside).toHaveAttribute('data-sidebar-open', 'true');

    // Mobile chat is now a Sheet drawer — button tracks isMobileChatOpen via aria-expanded
    const openButton = screen.getByRole('button', { name: 'Mở khung chat' });
    expect(openButton).toHaveAttribute('aria-expanded', 'false');

    await user.click(openButton);

    expect(openButton).toHaveAttribute('aria-expanded', 'true');

    // Sheet close button has sr-only text "Đóng"
    await user.click(screen.getByRole('button', { name: 'Đóng' }));

    expect(openButton).toHaveAttribute('aria-expanded', 'false');
    // Desktop sidebar state is unaffected by mobile sheet interactions
    expect(aside?.className).toContain('hidden lg:flex');
  });

  it('uses the desktop highlight badge for the mobile ORCA label', async () => {
    render(<App />);

    await vi.dynamicImportSettled();
    await screen.findByTestId('result-panel');

    const mobileOrcaBadge = screen.getByText('ORCA');
    expect(mobileOrcaBadge.className).toContain('bg-orca-amber');
    expect(mobileOrcaBadge.className).toContain('font-extrabold');
  });

  it('shows a running state on the mobile chat button while awaiting first response', async () => {
    mockUseChat.mockReturnValue({
      messages: [
        { id: '1', role: 'user', content: 'hello', createdAt: '2026-05-13T00:00:00.000Z' },
        { id: '2', role: 'assistant', content: '', createdAt: '2026-05-13T00:00:01.000Z' },
      ],
      suggestions: [],
      sendMessage: vi.fn(),
      retryMessage: vi.fn(),
      clarifyMessage: vi.fn(),
      sessionTitle: 'Test session',
      sessions: [],
      currentSessionId: 'session-1',
      newChat: vi.fn(),
      loadSession: vi.fn(),
      renameCurrentSession: vi.fn(),
      renameSession: vi.fn(),
      deleteSession: vi.fn(),
      isAwaitingFirstResponse: true,
    });

    render(<App />);

    await vi.dynamicImportSettled();
    const openButton = await screen.findByRole('button', { name: 'Mở khung chat' });
    expect(openButton.className).toContain('bg-cyan-50');
    expect(openButton.querySelector('.animate-spin')).not.toBeNull();
    expect(openButton.querySelector('.animate-ping')).not.toBeNull();
  });

  it('renders the marketing landing page at the public root route', async () => {
    window.history.pushState({}, '', '/');

    render(<App />);

    expect(await screen.findByTestId('landing-page')).toBeInTheDocument();
    expect(screen.queryByTestId('chat-panel')).not.toBeInTheDocument();
  });

  it('renders the signup page on /signup', async () => {
    window.history.pushState({}, '', '/signup');

    render(<App />);

    expect(await screen.findByTestId('login-page')).toBeInTheDocument();
    expect(screen.queryByTestId('landing-page')).not.toBeInTheDocument();
  });

  it('renders public info content on /legal', async () => {
    window.history.pushState({}, '', '/legal');

    render(<App />);

    expect(await screen.findByTestId('public-info-page')).toBeInTheDocument();
    expect(screen.queryByTestId('chat-panel')).not.toBeInTheDocument();
  });
});
