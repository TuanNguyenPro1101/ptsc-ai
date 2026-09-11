import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';

vi.mock('../api', () => ({
  listPmoDepartments: vi.fn(),
  runPmoMeetingBrief: vi.fn(),
  exportArtifactAsHtml: vi.fn(),
}));

import { exportArtifactAsHtml, listPmoDepartments, runPmoMeetingBrief } from '../api';
import { PmoMeetingBriefButton } from './PmoMeetingBriefButton';

const mockList = listPmoDepartments as unknown as ReturnType<typeof vi.fn>;
const mockRun = runPmoMeetingBrief as unknown as ReturnType<typeof vi.fn>;
const mockExport = exportArtifactAsHtml as unknown as ReturnType<typeof vi.fn>;

beforeEach(() => vi.clearAllMocks());

describe('PmoMeetingBriefButton', () => {
  it('opens the PMO department picker and exports the created artifact', async () => {
    mockList.mockResolvedValue({ departments: ['Ban Công nghiệp'] });
    mockRun.mockResolvedValue({ artifact_id: 'art_pmo_1', title: 'Báo cáo', overview: {} });
    mockExport.mockResolvedValue(undefined);

    render(<PmoMeetingBriefButton />);
    fireEvent.click(screen.getByRole('button', { name: /Báo cáo giao ban/ }));
    await waitFor(() => expect(screen.getByRole('option', { name: 'Ban Công nghiệp' })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Tạo báo cáo' }));
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalledWith('Ban Công nghiệp');
      expect(mockExport).toHaveBeenCalledWith('art_pmo_1');
    });
  });
});
