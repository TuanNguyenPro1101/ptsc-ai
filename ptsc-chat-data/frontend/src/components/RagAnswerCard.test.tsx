import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RagAnswerCard } from './RagAnswerCard';
import type { RagSearchHit } from '../types';

const sampleHit: RagSearchHit = {
  doc_id: 'doc_pvn_bm',
  chunk_id: 'doc_pvn_bm_chunk_0001',
  title: 'Hợp đồng PVN Bình Minh',
  doc_type: 'contract',
  source_path: 'docs/sample-rag/hop_dong_pvn_binh_minh.md',
  page: null,
  section: 'Điều 4. Bảo lãnh thực hiện hợp đồng',
  content:
    'Bên B nộp Bảo lãnh thực hiện hợp đồng giá trị bằng 8% tổng giá trị hợp đồng (22.833.600.000 VND), do ngân hàng có vốn nhà nước phát hành.',
  score: 0.91,
  text_score: 0.4,
  citation: 'Hợp đồng PVN Bình Minh, Điều 4. Bảo lãnh thực hiện hợp đồng',
};

describe('RagAnswerCard', () => {
  it('renders hit list with citation, score and Vietnamese doc-type label', () => {
    render(<RagAnswerCard question="bảo lãnh hợp đồng PVN" hits={[sampleHit]} />);

    expect(screen.getByText(/Tìm thấy 1 đoạn tài liệu liên quan/)).toBeInTheDocument();
    expect(screen.getByText('Hợp đồng PVN Bình Minh')).toBeInTheDocument();
    expect(screen.getByText('Hợp đồng')).toBeInTheDocument(); // Vietnamese doc_type label
    expect(screen.getByText('Điều 4. Bảo lãnh thực hiện hợp đồng')).toBeInTheDocument();
    expect(screen.getByText('91% khớp')).toBeInTheDocument();
    expect(screen.getByText(/Bảo lãnh thực hiện hợp đồng giá trị bằng 8%/)).toBeInTheDocument();
  });

  it('renders Phase 2 carve-out note (no SQL+RAG fusion yet)', () => {
    render(<RagAnswerCard question="x" hits={[sampleHit]} />);
    const matches = screen.getAllByText(/Phase 3/);
    expect(matches.length).toBeGreaterThan(0);
  });

  it('shows empty-state copy when no hits returned', () => {
    render(<RagAnswerCard question="từ khóa lạ" hits={[]} summary="Không có kết quả" />);
    expect(screen.getByText(/Không tìm thấy đoạn tài liệu nào khớp/)).toBeInTheDocument();
    expect(screen.getByText(/từ khóa cụ thể hơn/)).toBeInTheDocument();
  });

  it('truncates very long chunk content with ellipsis', () => {
    const longHit: RagSearchHit = {
      ...sampleHit,
      content: 'A'.repeat(500),
    };
    render(<RagAnswerCard question="x" hits={[longHit]} />);
    const blockquote = screen.getByText((_, node) =>
      Boolean(node?.textContent?.endsWith('…'))
    );
    expect(blockquote).toBeTruthy();
  });
});
