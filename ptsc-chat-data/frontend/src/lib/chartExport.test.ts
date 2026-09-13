import { describe, expect, it } from 'vitest';
import { svgToDataUrl } from './chartExport';

describe('chartExport', () => {
  it('serializes an SVG with explicit dimensions and no foreignObject', () => {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.innerHTML = '<foreignObject><div>not portable</div></foreignObject><rect width="20" height="10" />';

    const dataUrl = svgToDataUrl(svg, { width: 120, height: 80, background: '#fff' });
    const serialized = decodeURIComponent(dataUrl.split(',', 2)[1] || '');

    expect(dataUrl).toMatch(/^data:image\/svg\+xml;/);
    expect(serialized).toContain('width="120"');
    expect(serialized).toContain('height="80"');
    expect(serialized).not.toContain('<foreignObject');
  });
});
