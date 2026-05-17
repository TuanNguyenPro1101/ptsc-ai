import TopNav from '../components/marketing/TopNav';
import { useEffect } from 'react';
import { syncPublicSeo } from '../lib/seo';

type Lang = 'vi' | 'en';
type PageKey = 'security' | 'privacy' | 'terms';

interface Props {
  page: PageKey;
  lang: Lang;
  onCta?: () => void;
  onSignIn?: () => void;
}

const COPY: Record<PageKey, Record<Lang, {
  eyebrow: string;
  title: string;
  intro: string;
  sections: Array<{ heading: string; body: string }>;
}>> = {
  security: {
    vi: {
      eyebrow: 'Security',
      title: 'Bảo mật và vận hành dữ liệu',
      intro: 'ORCA được thiết kế để trả lời dữ liệu doanh nghiệp với guardrail rõ ràng, audit trail, và tenant isolation làm mặc định.',
      sections: [
        {
          heading: 'Kiểm soát truy cập',
          body: 'Mỗi request được gắn theo tổ chức, người dùng, vai trò và phạm vi truy cập. Các lớp ứng dụng và dữ liệu cùng dùng tenant context để tránh lẫn dữ liệu giữa workspace.',
        },
        {
          heading: 'Minh bạch truy vấn',
          body: 'Các truy vấn analytics đi qua semantic validator và được ghi lại trong audit log. Quyết định query mode, trace và connector đều có thể được theo dõi lại.',
        },
        {
          heading: 'Lưu trữ và residency',
          body: 'Triển khai production có thể cấu hình hạ tầng và chính sách lưu trữ phù hợp với yêu cầu residency, retention và kiểm soát nội bộ của từng khách hàng.',
        },
      ],
    },
    en: {
      eyebrow: 'Security',
      title: 'Security and data operations',
      intro: 'ORCA is built for enterprise analytics with explicit guardrails, auditability, and tenant isolation as first principles.',
      sections: [
        {
          heading: 'Access control',
          body: 'Each request carries organization, user, role, and scope context. Application and data layers share the same tenant context to prevent workspace bleed-through.',
        },
        {
          heading: 'Query transparency',
          body: 'Analytics queries pass semantic validation and are written to an audit trail. Query mode, trace metadata, and connector decisions remain inspectable.',
        },
        {
          heading: 'Storage and residency',
          body: 'Production deployments can be configured to match customer requirements for residency, retention, and internal control policies.',
        },
      ],
    },
  },
  privacy: {
    vi: {
      eyebrow: 'Privacy',
      title: 'Quyền riêng tư dữ liệu',
      intro: 'ORCA xử lý dữ liệu nghiệp vụ theo phạm vi tenant và ưu tiên giảm lộ lọt thông tin nhạy cảm trong quá trình hỏi đáp và vận hành.',
      sections: [
        {
          heading: 'Phân tách dữ liệu',
          body: 'Dữ liệu nhập vào, tài liệu RAG, semantic override và log vận hành được gắn tenant rõ ràng để không dùng chéo giữa các tổ chức.',
        },
        {
          heading: 'Dữ liệu nhạy cảm',
          body: 'Hệ thống hỗ trợ masking PII và các guardrail đầu ra để giảm rủi ro lộ email, số điện thoại và thông tin định danh trong kết quả trả lời.',
        },
        {
          heading: 'Xóa và xuất dữ liệu',
          body: 'Workspace có thể xuất dữ liệu theo tenant và thực hiện quy trình xóa dữ liệu theo tổ chức khi được yêu cầu bởi quản trị viên phù hợp.',
        },
      ],
    },
    en: {
      eyebrow: 'Privacy',
      title: 'Data privacy',
      intro: 'ORCA processes business data within tenant scope and prioritizes limiting exposure of sensitive information during both Q&A and operations.',
      sections: [
        {
          heading: 'Data separation',
          body: 'Imported datasets, RAG documents, semantic overrides, and operational logs are all scoped per tenant and are not shared across organizations.',
        },
        {
          heading: 'Sensitive data',
          body: 'The system supports PII masking and output guardrails to reduce accidental exposure of emails, phone numbers, and identity data in answers.',
        },
        {
          heading: 'Export and deletion',
          body: 'A workspace can export tenant-scoped data and execute organization-level deletion workflows when requested by an authorized administrator.',
        },
      ],
    },
  },
  terms: {
    vi: {
      eyebrow: 'Terms',
      title: 'Điều khoản sử dụng',
      intro: 'Trang này tóm tắt các nguyên tắc vận hành ở mức sản phẩm. Bản điều khoản đầy đủ nên được chốt lại cùng thông tin pháp nhân và thương mại trước khi đưa production.',
      sections: [
        {
          heading: 'Phạm vi sử dụng',
          body: 'Người dùng chịu trách nhiệm về dữ liệu được tải lên và quyền sử dụng dữ liệu đó. ORCA là công cụ hỗ trợ phân tích, không thay thế phê duyệt nghiệp vụ nội bộ.',
        },
        {
          heading: 'Vận hành dịch vụ',
          body: 'Các giới hạn gói, retention, và tính năng enterprise có thể khác nhau theo hợp đồng hoặc môi trường triển khai.',
        },
        {
          heading: 'Bước trước khi phát hành',
          body: 'Trước khi mở public production, cần bổ sung pháp nhân, thông tin liên hệ chính thức, điều khoản thanh toán và quy trình xử lý sự cố vào bản điều khoản hoàn chỉnh.',
        },
      ],
    },
    en: {
      eyebrow: 'Terms',
      title: 'Terms of use',
      intro: 'This page summarizes product-level operating principles. A full production terms document should be finalized with legal entity and commercial details before public launch.',
      sections: [
        {
          heading: 'Permitted use',
          body: 'Customers remain responsible for the data they upload and their rights to use it. ORCA supports analysis and does not replace internal business approval processes.',
        },
        {
          heading: 'Service operations',
          body: 'Plan limits, retention windows, and enterprise features may vary by contract and deployment environment.',
        },
        {
          heading: 'Pre-launch completion',
          body: 'Before public production release, the full terms should be completed with legal entity details, official support contacts, billing terms, and incident handling language.',
        },
      ],
    },
  },
};

export default function PublicInfoPage({ page, lang, onCta, onSignIn }: Props) {
  const content = COPY[page][lang];
  const handleLangChange = (nextLang: Lang) => {
    const prefix = nextLang === 'en' ? '/en' : '';
    window.location.href = `${prefix}/${page}`;
  };

  useEffect(() => {
    syncPublicSeo(page, lang);
  }, [page, lang]);

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <TopNav lang={lang} setLang={handleLangChange} onCta={onCta ?? (() => {})} onSignIn={onSignIn ?? (() => {})} />
      <main className="mx-auto max-w-5xl px-5 py-16">
        <div className="max-w-3xl">
          <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{content.eyebrow}</p>
          <h1 className="mt-3 text-4xl font-extrabold tracking-tight text-ink sm:text-5xl">{content.title}</h1>
          <p className="mt-5 text-base leading-relaxed text-slate-600">{content.intro}</p>
        </div>
        <div className="mt-12 grid gap-5 md:grid-cols-3">
          {content.sections.map((section) => (
            <section key={section.heading} className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-lg font-bold text-slate-900">{section.heading}</h2>
              <p className="mt-3 text-sm leading-7 text-slate-600">{section.body}</p>
            </section>
          ))}
        </div>
      </main>
    </div>
  );
}
