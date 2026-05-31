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
    // Component is now a custom dropdown: button trigger + portal listbox with role="option" buttons
    const trigger = await screen.findByRole('button', { name: 'Chọn góc nhìn phân tích' });
    await userEvent.click(trigger);
    expect(screen.getByRole('option', { name: /CFO \/ Giám đốc Tài chính/ })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: /COO \/ Giám đốc Vận hành/ })).toBeInTheDocument();
    // Neutral option label is 'Neutral' (not 'Neutral / Executive')
    expect(screen.getByRole('option', { name: /^Neutral/ })).toBeInTheDocument();
  });

  it('persists selection to localStorage', async () => {
    vi.spyOn(api, 'listPersonas').mockResolvedValue(PERSONAS);
    const user = userEvent.setup();
    render(<PersonaSelector templateSlug="heavy_industry" />);
    const trigger = await screen.findByRole('button', { name: 'Chọn góc nhìn phân tích' });
    // Select COO
    await user.click(trigger);
    await user.click(screen.getByRole('option', { name: /COO \/ Giám đốc Vận hành/ }));
    expect(localStorage.getItem('ptsc_persona_id')).toBe('coo');
    // Deselect back to neutral (id='')
    await user.click(trigger);
    await user.click(screen.getByRole('option', { name: /^Neutral/ }));
    expect(localStorage.getItem('ptsc_persona_id')).toBeNull();
  });

  it('persists selection to a scoped storage key and clears legacy fallback', async () => {
    localStorage.setItem('ptsc_persona_id', 'cfo');
    vi.spyOn(api, 'listPersonas').mockResolvedValue(PERSONAS);
    const user = userEvent.setup();
    render(<PersonaSelector templateSlug="heavy_industry" storageKey="orca_persona_id:org_1:heavy_industry" />);
    const trigger = await screen.findByRole('button', { name: 'Chọn góc nhìn phân tích' });
    // readPersonaId falls back to default key → shows CFO from prior localStorage
    await waitFor(() => {
      expect(trigger).toHaveTextContent('CFO / Giám đốc Tài chính');
    });

    await user.click(trigger);
    await user.click(screen.getByRole('option', { name: /COO \/ Giám đốc Vận hành/ }));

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
