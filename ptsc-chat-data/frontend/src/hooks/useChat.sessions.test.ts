import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const {
  mockAskQuestion,
  mockAskQuestionStream,
  mockDeleteSessionApi,
  mockGetSession,
  mockGetSuggestions,
  mockListSessions,
  mockRenameSessionApi,
  mockSaveSession,
} = vi.hoisted(() => ({
  mockAskQuestion: vi.fn(),
  mockAskQuestionStream: vi.fn(),
  mockDeleteSessionApi: vi.fn(),
  mockGetSession: vi.fn(),
  mockGetSuggestions: vi.fn(),
  mockListSessions: vi.fn(),
  mockRenameSessionApi: vi.fn(),
  mockSaveSession: vi.fn(),
}));

vi.mock('../api', () => ({
  askQuestion: mockAskQuestion,
  askQuestionStream: mockAskQuestionStream,
  deleteSessionApi: mockDeleteSessionApi,
  getSession: mockGetSession,
  getSuggestions: mockGetSuggestions,
  listSessions: mockListSessions,
  renameSessionApi: mockRenameSessionApi,
  saveSession: mockSaveSession,
}));

import { useChat } from './useChat';

describe('useChat session history recovery', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('ptsc_session_id', 'session-12345678');
    mockAskQuestion.mockReset();
    mockAskQuestionStream.mockReset();
    mockDeleteSessionApi.mockReset();
    mockGetSession.mockReset();
    mockGetSuggestions.mockReset();
    mockListSessions.mockReset();
    mockRenameSessionApi.mockReset();
    mockSaveSession.mockReset();
    mockGetSuggestions.mockResolvedValue([]);
    mockGetSession.mockResolvedValue({
      id: 'session-12345678',
      title: 'Phiên hiện tại',
      first_question: 'Câu hỏi trước đó',
      created_at: '2026-07-08T01:00:00Z',
      updated_at: '2026-07-08T01:00:00Z',
      message_count: 0,
      messages: [],
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('keeps the previous session list and shows a banner when refresh fails', async () => {
    const initialSessions = [
      {
        id: 'session-a',
        title: 'Doanh thu khách hàng',
        first_question: 'Doanh thu khách hàng',
        created_at: '2026-07-08T01:00:00Z',
        updated_at: '2026-07-08T01:00:00Z',
        message_count: 4,
      },
    ];

    mockListSessions
      .mockResolvedValueOnce(initialSessions)
      .mockRejectedValueOnce(new Error('gateway timeout'));
    mockRenameSessionApi.mockResolvedValue({
      ...initialSessions[0],
      title: 'Doanh thu khách hàng Q2',
    });

    const { result } = renderHook(() => useChat());

    await waitFor(() => {
      expect(result.current.sessions).toEqual(initialSessions);
    });

    await act(async () => {
      await result.current.renameSession('session-a', 'Doanh thu khách hàng Q2');
    });

    expect(result.current.sessions).toEqual(initialSessions);
    expect(result.current.sessionHistoryNotice).toMatch(/Lịch sử tạm thời không tải được/i);
  });
});
