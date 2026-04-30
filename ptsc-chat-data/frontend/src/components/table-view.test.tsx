import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { TableView } from './TableView';

describe('TableView enterprise formatting', () => {
  it('shows empty state when no rows', () => {
    render(<TableView columns={['project_name', 'revenue']} rows={[]} />);
    expect(screen.getByText('Không có dữ liệu để hiển thị.')).toBeInTheDocument();
  });

  it('right-aligns numeric cells and formats values', () => {
    render(
      <TableView
        columns={['project_name', 'revenue', 'profit']}
        columnLabels={{ project_name: 'tên dự án', revenue: 'doanh thu', profit: 'lợi nhuận' }}
        rows={[
          { project_name: 'A', revenue: 1200, profit: 350.56 },
          { project_name: 'B', revenue: -900, profit: -12.3 },
        ]}
      />,
    );

    const revenueCell = screen.getByText('1.200');
    const profitCell = screen.getByText('350,56');
    const negativeCell = screen.getByText('-900');

    expect(revenueCell.className).toContain('text-right');
    expect(profitCell.className).toContain('text-right');
    expect(negativeCell.className).toContain('text-rose-600');
  });
});
