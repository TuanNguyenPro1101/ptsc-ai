import React, { ReactNode } from 'react';

const IS_DEV_OR_TEST = Boolean(import.meta.env.DEV || import.meta.env.MODE === 'test');

type BoundaryArea = 'chart' | 'table' | 'insight' | 'pipeline';

const FALLBACK_TEXT: Record<BoundaryArea, string> = {
  chart: 'Không thể hiển thị biểu đồ.',
  table: 'Không thể hiển thị bảng dữ liệu.',
  insight: 'Không thể hiển thị insight.',
  pipeline: 'Không thể hiển thị chi tiết pipeline.',
};

export class ErrorBoundary extends React.Component<
  { area: BoundaryArea; children: ReactNode },
  { hasError: boolean }
> {
  constructor(props: { area: BoundaryArea; children: ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true };
  }

  componentDidCatch(error: Error): void {
    if (IS_DEV_OR_TEST) {
      console.error(`[ErrorBoundary:${this.props.area}]`, error);
    }
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return <div className="text-sm text-slate-500">{FALLBACK_TEXT[this.props.area]}</div>;
    }
    return this.props.children;
  }
}
