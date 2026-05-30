/** Nhãn tiếng Việt cho từng template slug — dùng nhất quán toàn app */
export const TEMPLATE_LABELS: Record<string, string> = {
  heavy_industry: 'Công nghiệp nặng',
  commerce_logistics: 'Thương mại & Logistics',
  real_estate_services: 'Bất động sản & Dịch vụ',
  mechanical_manufacturing: 'Cơ khí & Sản xuất',
};

export function templateLabel(slug: string): string {
  return TEMPLATE_LABELS[slug] || slug.replace(/_/g, ' ');
}
