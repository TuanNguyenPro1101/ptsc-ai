import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { RagAnswerCard } from './RagAnswerCard';
import type { RagSearchHit } from '../types';

const sampleHit: RagSearchHit = {
  doc_id: 'doc_pvn_bm',
  chunk_id: 'doc_pvn_bm_chunk_0001',
  title: 'Hợp đồng PVN Bình Minh',
  doc_type: 'contract',
  source_kind: 'document',
  source_path: 'docs/sample-rag/hop_dong_pvn_binh_minh.md',
  page: null,
  section: 'Điều 4. Bảo lãnh thực hiện hợp đồng',
  content:
    'Bên B nộp Bảo lãnh thực hiện hợp đồng giá trị bằng 8% tổng giá trị hợp đồng (22.833.600.000 VND), do ngân hàng có vốn nhà nước phát hành.',
  score: 0.91,
  text_score: 0.4,
  citation: 'Hợp đồng PVN Bình Minh, Điều 4. Bảo lãnh thực hiện hợp đồng',
};

afterEach(() => {
  cleanup();
});

describe('RagAnswerCard', () => {
  it('renders synthesized-answer layout with compact source labels', () => {
    render(
      <RagAnswerCard
        question="bảo lãnh hợp đồng PVN"
        hits={[sampleHit]}
        summary="Bảo lãnh thực hiện hợp đồng là 8% tổng giá trị hợp đồng [1]."
      />
    );

    expect(screen.getByText('Câu trả lời')).toBeInTheDocument();
    expect(screen.getByText(/Bảo lãnh thực hiện hợp đồng là 8%/)).toBeInTheDocument();
    expect(screen.getByText('Nguồn tham khảo (1)')).toBeInTheDocument();
    expect(screen.getByText('Hợp đồng PVN Bình Minh')).toBeInTheDocument();
    expect(screen.getByText('Hợp đồng')).toBeInTheDocument(); // Vietnamese doc_type label
    expect(screen.getByText('Điều 4. Bảo lãnh thực hiện hợp đồng')).toBeInTheDocument();
    expect(screen.getByText('Tham khảo từ tài liệu')).toBeInTheDocument();
    expect(screen.getByText('Nguồn chính')).toBeInTheDocument();
    expect(screen.queryByText('91% khớp')).not.toBeInTheDocument();
    expect(screen.queryByText(/Bảo lãnh thực hiện hợp đồng giá trị bằng 8%/)).not.toBeInTheDocument();
  });

  it('renders markdown highlights and compact tables in the answer', () => {
    render(
      <RagAnswerCard
        question="so sánh báo giá"
        hits={[sampleHit]}
        summary={`| Mục | Giá |
|---|---|
| Mug | **119,000 VND** |`}
      />
    );

    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByText('119,000 VND')).toHaveClass('font-semibold');
  });

  it('does not expose source path or roadmap note in the card', () => {
    render(<RagAnswerCard question="x" hits={[sampleHit]} />);
    expect(screen.queryByText(/Phase 3/)).not.toBeInTheDocument();
    expect(screen.queryByText(/docs\/sample-rag/)).not.toBeInTheDocument();
  });

  it('shows empty-state copy when no hits returned', () => {
    render(<RagAnswerCard question="từ khóa lạ" hits={[]} summary="Không có kết quả" />);
    expect(screen.getByText(/Không tìm thấy đoạn tài liệu nào khớp/)).toBeInTheDocument();
    expect(screen.getByText(/từ khóa cụ thể hơn/)).toBeInTheDocument();
  });

  it('shows and truncates chunk content only after expanding a source', () => {
    const longHit: RagSearchHit = {
      ...sampleHit,
      content: 'A'.repeat(500),
    };
    render(<RagAnswerCard question="x" hits={[longHit]} />);
    expect(screen.queryByText((_, node) => Boolean(node?.textContent?.endsWith('…')))).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Xem đoạn trích/ }));
    const blockquotes = screen.getAllByText((_, node) =>
      Boolean(node?.textContent?.endsWith('…'))
    );
    expect(blockquotes.length).toBeGreaterThan(0);
  });
});
