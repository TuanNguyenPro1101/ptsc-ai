import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { PersonaSelector } from './PersonaSelector';
import * as api from '../api';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

const PERSONAS = [
  { id: 'cfo', label: 'CFO / Giám đốc Tài chính', focus: ['VAS'], narrative_style: 'kế toán', default_period: null, default_metrics: [] },
  { id: 'coo', label: 'COO / Giám đốc Vận hành', focus: ['ops'], narrative_style: 'operational', default_period: null, default_metrics: [] },
];

describe('PersonaSelector', () => {
  it('renders nothing when templateSlug is empty', () => {
    const spy = vi.spyOn(api, 'listPersonas').mockResolvedValue([]);
    const { container } = render(<PersonaSelector templateSlug="" />);
    expect(container.firstChild).toBeNull();
    expect(spy).not.toHaveBeenCalled();
  });

  it('fetches personas for the slug and renders options', async () => {
    vi.spyOn(api, 'listPersonas').mockResolvedValue(PERSONAS);
    render(<PersonaSelector templateSlug="heavy_industry" />);
    await waitFor(() => {
      expect(screen.getByRole('combobox')).toBeInTheDocument();
    });
    expect(screen.getByRole('option', { name: 'CFO / Giám đốc Tài chính' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'COO / Giám đốc Vận hành' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Neutral / Executive' })).toBeInTheDocument();
  });

  it('persists selection to localStorage', async () => {
    vi.spyOn(api, 'listPersonas').mockResolvedValue(PERSONAS);
    const user = userEvent.setup();
    render(<PersonaSelector templateSlug="heavy_industry" />);
    const select = await screen.findByRole('combobox');
    await user.selectOptions(select, 'coo');
    expect(localStorage.getItem('ptsc_persona_id')).toBe('coo');
    await user.selectOptions(select, '');
    expect(localStorage.getItem('ptsc_persona_id')).toBeNull();
  });

  it('persists selection to a scoped storage key and clears legacy fallback', async () => {
    localStorage.setItem('ptsc_persona_id', 'cfo');
    vi.spyOn(api, 'listPersonas').mockResolvedValue(PERSONAS);
    const user = userEvent.setup();
    render(<PersonaSelector templateSlug="heavy_industry" storageKey="orca_persona_id:org_1:heavy_industry" />);
    const select = await screen.findByRole('combobox');
    await waitFor(() => {
      expect(select).toHaveValue('cfo');
    });

    await user.selectOptions(select, 'coo');

    expect(localStorage.getItem('orca_persona_id:org_1:heavy_industry')).toBe('coo');
    expect(localStorage.getItem('ptsc_persona_id')).toBeNull();
  });

  it('clears stale localStorage when stored persona is missing from response', async () => {
    localStorage.setItem('ptsc_persona_id', 'stale_id');
    vi.spyOn(api, 'listPersonas').mockResolvedValue(PERSONAS);
    render(<PersonaSelector templateSlug="heavy_industry" />);
    await waitFor(() => {
      expect(localStorage.getItem('ptsc_persona_id')).toBeNull();
    });
  });
});
