export interface SvgExportOptions {
  width?: number;
  height?: number;
  background?: string;
}

function svgSize(svgElement: SVGElement, dimension: 'width' | 'height', fallback: number): number {
  const rect = svgElement.getBoundingClientRect?.();
  const measured = rect?.[dimension];
  if (measured && Number.isFinite(measured)) return measured;
  const declared = Number.parseFloat(svgElement.getAttribute(dimension) || '');
  return Number.isFinite(declared) && declared > 0 ? declared : fallback;
}

export function svgToDataUrl(svgElement: SVGElement, options: SvgExportOptions = {}): string {
  const width = options.width ?? svgSize(svgElement, 'width', 640);
  const height = options.height ?? svgSize(svgElement, 'height', 360);
  const clone = svgElement.cloneNode(true) as SVGElement;
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  clone.setAttribute('width', String(width));
  clone.setAttribute('height', String(height));
  if (!clone.getAttribute('viewBox')) clone.setAttribute('viewBox', `0 0 ${width} ${height}`);

  clone.querySelectorAll('foreignObject').forEach((node) => node.remove());
  const background = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  background.setAttribute('width', String(width));
  background.setAttribute('height', String(height));
  background.setAttribute('fill', options.background || '#ffffff');
  clone.insertBefore(background, clone.firstChild);

  const serialized = new XMLSerializer().serializeToString(clone);
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(serialized)}`;
}

function loadImage(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('Không thể dựng ảnh PNG từ biểu đồ'));
    image.src = dataUrl;
  });
}

function canvasBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error('Không thể tạo file PNG từ biểu đồ'));
    }, 'image/png');
  });
}

function downloadPng(blob: Blob): 'download' {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'orca-chart.png';
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
  return 'download';
}

export async function copyChartToPng(container: HTMLElement, sourceNote = ''): Promise<'clipboard' | 'download'> {
  const svg = container.querySelector('svg');
  if (!svg) throw new Error('Không tìm thấy biểu đồ để sao chép');

  const width = svgSize(svg, 'width', 640);
  const height = svgSize(svg, 'height', 360);
  const footerHeight = sourceNote.trim() ? 26 : 0;
  const dataUrl = svgToDataUrl(svg, { width, height, background: '#ffffff' });
  const image = await loadImage(dataUrl);
  const scale = (window.devicePixelRatio || 1) * 2;
  const canvas = document.createElement('canvas');
  canvas.width = Math.ceil(width * scale);
  canvas.height = Math.ceil((height + footerHeight) * scale);
  const context = canvas.getContext('2d');
  if (!context) throw new Error('Trình duyệt không hỗ trợ dựng ảnh PNG');

  context.scale(scale, scale);
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, width, height + footerHeight);
  context.drawImage(image, 0, 0, width, height);
  if (sourceNote.trim()) {
    context.fillStyle = '#64748b';
    context.font = '11px sans-serif';
    context.textBaseline = 'middle';
    context.fillText(sourceNote.trim(), 12, height + footerHeight / 2);
  }

  const blob = await canvasBlob(canvas);
  const clipboard = navigator.clipboard;
  const ClipboardItemConstructor = (globalThis as typeof globalThis & {
    ClipboardItem?: new (items: Record<string, Blob>) => ClipboardItem;
  }).ClipboardItem;
  if (clipboard?.write && ClipboardItemConstructor) {
    try {
      await clipboard.write([new ClipboardItemConstructor({ 'image/png': blob })]);
      return 'clipboard';
    } catch {
      // A browser permission denial still gets a visible download fallback.
    }
  }
  return downloadPng(blob);
}
