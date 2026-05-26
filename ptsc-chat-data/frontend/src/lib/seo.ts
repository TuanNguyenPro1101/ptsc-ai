type Lang = 'vi' | 'en';
type PublicPage = 'home' | 'pricing' | 'legal' | 'security' | 'privacy' | 'terms';

const OG_IMAGE_PATH = '/assets/orca-og.png';
const SITE_ORIGIN = 'https://orca.thegeng.com';

const PATHS: Record<PublicPage, Record<Lang, string>> = {
  home: { vi: '/', en: '/en/' },
  pricing: { vi: '/pricing', en: '/en/pricing' },
  legal: { vi: '/legal', en: '/en/legal' },
  security: { vi: '/security', en: '/en/security' },
  privacy: { vi: '/privacy', en: '/en/privacy' },
  terms: { vi: '/terms', en: '/en/terms' },
};

const META: Record<PublicPage, Record<Lang, { title: string; description: string }>> = {
  home: {
    vi: {
      title: 'ORCA AI - Hỏi dữ liệu bằng tiếng Việt',
      description: 'Analytics copilot cho doanh nghiệp muốn hỏi dữ liệu bằng ngôn ngữ tự nhiên và nhận insight có kiểm chứng từ dữ liệu nội bộ.',
    },
    en: {
      title: 'ORCA AI - Ask business data in plain language',
      description: 'Analytics copilot for business teams. Ask questions in plain language and get grounded insight from internal data.',
    },
  },
  pricing: {
    vi: {
      title: 'Bảng giá ORCA AI',
      description: 'Gói Starter, Growth và Business cho analytics copilot tự phục vụ, có trial 14 ngày và overage minh bạch.',
    },
    en: {
      title: 'ORCA AI Pricing',
      description: 'Starter, Growth, and Business plans for self-serve analytics, with a 14-day trial and transparent overage.',
    },
  },
  legal: {
    vi: {
      title: 'Pháp lý ORCA AI',
      description: 'Tổng hợp bảo mật, quyền riêng tư, điều khoản và DPA của ORCA trên một trang để khách hàng rà soát nhanh.',
    },
    en: {
      title: 'ORCA AI Legal',
      description: 'One place for ORCA security, privacy, terms, and DPA details for customer review.',
    },
  },
  security: {
    vi: {
      title: 'Bảo mật ORCA AI',
      description: 'Cách ORCA vận hành tenant isolation, audit trail, query guardrails và chính sách dữ liệu cho doanh nghiệp.',
    },
    en: {
      title: 'ORCA AI Security',
      description: 'How ORCA handles tenant isolation, audit trails, query guardrails, and enterprise data operations.',
    },
  },
  privacy: {
    vi: {
      title: 'Quyền riêng tư ORCA AI',
      description: 'Tổng quan cách ORCA phân tách tenant, giảm lộ lọt thông tin nhạy cảm và hỗ trợ xóa/xuất dữ liệu.',
    },
    en: {
      title: 'ORCA AI Privacy',
      description: 'How ORCA scopes tenant data, limits sensitive data exposure, and supports export and deletion workflows.',
    },
  },
  terms: {
    vi: {
      title: 'Điều khoản ORCA AI',
      description: 'Tóm tắt nguyên tắc sử dụng và vận hành dịch vụ ORCA trước khi phát hành production.',
    },
    en: {
      title: 'ORCA AI Terms',
      description: 'Product-level operating principles for ORCA before production terms are finalized.',
    },
  },
};

function absoluteUrl(path: string): string {
  return `${SITE_ORIGIN}${path}`;
}

function upsertMeta(selector: string, attrs: Record<string, string>) {
  let node = document.head.querySelector<HTMLMetaElement>(selector);
  if (!node) {
    node = document.createElement('meta');
    document.head.appendChild(node);
  }
  Object.entries(attrs).forEach(([key, value]) => node?.setAttribute(key, value));
}

function upsertLink(selector: string, attrs: Record<string, string>) {
  let node = document.head.querySelector<HTMLLinkElement>(selector);
  if (!node) {
    node = document.createElement('link');
    document.head.appendChild(node);
  }
  Object.entries(attrs).forEach(([key, value]) => node?.setAttribute(key, value));
}

function syncRobots(content: string) {
  upsertMeta('meta[name="robots"]', { name: 'robots', content });
}

export function syncPublicSeo(page: PublicPage, lang: Lang) {
  const meta = META[page][lang];
  const canonicalPath = PATHS[page][lang];
  const viPath = PATHS[page].vi;
  const enPath = PATHS[page].en;

  document.documentElement.lang = lang;
  document.title = meta.title;
  syncRobots('index,follow');

  upsertMeta('meta[name="description"]', { name: 'description', content: meta.description });
  upsertMeta('meta[property="og:title"]', { property: 'og:title', content: meta.title });
  upsertMeta('meta[property="og:description"]', { property: 'og:description', content: meta.description });
  upsertMeta('meta[property="og:url"]', { property: 'og:url', content: absoluteUrl(canonicalPath) });
  upsertMeta('meta[property="og:image"]', { property: 'og:image', content: absoluteUrl(OG_IMAGE_PATH) });
  upsertMeta('meta[name="twitter:title"]', { name: 'twitter:title', content: meta.title });
  upsertMeta('meta[name="twitter:description"]', { name: 'twitter:description', content: meta.description });
  upsertMeta('meta[name="twitter:image"]', { name: 'twitter:image', content: absoluteUrl(OG_IMAGE_PATH) });

  upsertLink('link[rel="canonical"]', { rel: 'canonical', href: absoluteUrl(canonicalPath) });
  upsertLink('link[rel="alternate"][hreflang="vi"]', { rel: 'alternate', hreflang: 'vi', href: absoluteUrl(viPath) });
  upsertLink('link[rel="alternate"][hreflang="en"]', { rel: 'alternate', hreflang: 'en', href: absoluteUrl(enPath) });
  upsertLink('link[rel="alternate"][hreflang="x-default"]', { rel: 'alternate', hreflang: 'x-default', href: absoluteUrl(viPath) });
}

export function syncLegalSeo(path: string, title: string, description: string) {
  document.documentElement.lang = 'en';
  document.title = title;
  syncRobots('index,follow');
  upsertMeta('meta[name="description"]', { name: 'description', content: description });
  upsertMeta('meta[property="og:title"]', { property: 'og:title', content: title });
  upsertMeta('meta[property="og:description"]', { property: 'og:description', content: description });
  upsertMeta('meta[property="og:url"]', { property: 'og:url', content: absoluteUrl(path) });
  upsertMeta('meta[property="og:image"]', { property: 'og:image', content: absoluteUrl(OG_IMAGE_PATH) });
  upsertMeta('meta[name="twitter:title"]', { name: 'twitter:title', content: title });
  upsertMeta('meta[name="twitter:description"]', { name: 'twitter:description', content: description });
  upsertMeta('meta[name="twitter:image"]', { name: 'twitter:image', content: absoluteUrl(OG_IMAGE_PATH) });
  upsertLink('link[rel="canonical"]', { rel: 'canonical', href: absoluteUrl(path) });
}

export function syncAuthSeo(path = '/signup') {
  const title = 'Sign in - ORCA AI';
  const description = 'Sign in to ORCA AI to access your analytics workspace.';

  document.documentElement.lang = 'en';
  document.title = title;
  syncRobots('noindex,nofollow');
  upsertMeta('meta[name="description"]', { name: 'description', content: description });
  upsertMeta('meta[property="og:title"]', { property: 'og:title', content: title });
  upsertMeta('meta[property="og:description"]', { property: 'og:description', content: description });
  upsertMeta('meta[property="og:url"]', { property: 'og:url', content: absoluteUrl(path) });
  upsertMeta('meta[property="og:image"]', { property: 'og:image', content: absoluteUrl(OG_IMAGE_PATH) });
  upsertMeta('meta[name="twitter:title"]', { name: 'twitter:title', content: title });
  upsertMeta('meta[name="twitter:description"]', { name: 'twitter:description', content: description });
  upsertMeta('meta[name="twitter:image"]', { name: 'twitter:image', content: absoluteUrl(OG_IMAGE_PATH) });
  upsertLink('link[rel="canonical"]', { rel: 'canonical', href: absoluteUrl(path) });
}
