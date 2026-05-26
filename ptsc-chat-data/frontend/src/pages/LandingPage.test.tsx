import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import LandingPage from './LandingPage';

const { mockSyncPublicSeo } = vi.hoisted(() => ({
  mockSyncPublicSeo: vi.fn(),
}));

vi.mock('../components/marketing/TopNav', () => ({
  default: () => <div data-testid="top-nav">top nav</div>,
}));

vi.mock('../components/marketing/HeroAnimation', () => ({
  default: () => <div data-testid="hero-animation">animated hero</div>,
}));

vi.mock('../components/marketing/HeroStatic', () => ({
  default: () => <div data-testid="hero-static">static hero</div>,
}));

vi.mock('../components/ContactSalesModal', () => ({
  default: () => null,
}));

vi.mock('../lib/seo', () => ({
  syncPublicSeo: mockSyncPublicSeo,
}));

function mockMatchMedia(queryState: Record<string, boolean>) {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn((query: string) => ({
      matches: queryState[query] ?? false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe('LandingPage', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('keeps the animated hero on mobile widths when reduced motion is off', async () => {
    mockMatchMedia({
      '(prefers-reduced-motion: reduce)': false,
    });

    render(<LandingPage />);

    expect(await screen.findByTestId('hero-animation')).toBeInTheDocument();
    expect(screen.queryByTestId('hero-static')).not.toBeInTheDocument();
  });

  it('falls back to the static hero when reduced motion is enabled', async () => {
    mockMatchMedia({
      '(prefers-reduced-motion: reduce)': true,
    });

    render(<LandingPage />);

    expect(await screen.findByTestId('hero-static')).toBeInTheDocument();
    expect(screen.queryByTestId('hero-animation')).not.toBeInTheDocument();
  });
});
