import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  askQuestion,
  askQuestionStream,
  acceptPendingInvite,
  applyCurrentOrgTemplate,
  commitCurrentOrgImport,
  createCurrentOrgCheckoutSession,
  createCurrentOrgMember,
  createCurrentOrgPortalSession,
  createBriefing,
  declinePendingInvite,
  getCurrentOrgFeatures,
  getCurrentOrgReadiness,
  getCurrentOrgSetupState,
  getCurrentOrgUsage,
  getCurrentOrgDefinitions,
  getPendingInvites,
  inviteCurrentOrgMember,
  listBriefings,
  listCurrentOrgMembers,
  listTemplates,
  previewCurrentOrgImport,
  runCurrentOrgImportAiMap,
  selectCurrentOrgPlan,
  sendTestBriefing,
  updateBriefing,
  updateCurrentOrgAiExcelImportFeature,
  updateCurrentOrgDefinitions,
  updateCurrentOrgWebSearchFeature,
  updateCurrentOrgProfile,
  updateCurrentOrgSetupState,
  apiBaseCandidates,
  absoluteApiBaseCandidates,
} from './api';
import type { QueryResponse } from './types';

const baseResponse: QueryResponse = {
  question: 'test',
  sql: 'SELECT 1',
  columns: ['value'],
  column_labels: { value: 'giá trị' },
  rows: [{ value: 1 }],
  charts: [
    {
      type: 'bar',
      x_key: 'value',
      y_keys: ['value'],
      title: 'Chart',
      description: 'Biểu đồ test',
      colors: ['#1E3A5F'],
    },
  ],
  insight: {
    summary: 'ok',
    trends: [],
    anomalies: [],
    causes: [],
    actions: [],
    confidence: 1,
    data_sources: [],
  },
  entity_resolutions: [],
  cached: false,
  latency_ms: 10,
};

describe('api.askQuestion', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('calls a local API base URL and returns data on success', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => baseResponse,
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/query$/),
      expect.objectContaining({ method: 'POST' })
    );
    expect(result.sql).toBe('SELECT 1');
  });

  it('does not expose localhost fallback candidates on production hostnames', () => {
    const prodLocation = { protocol: 'https:', hostname: 'orca.thegeng.com' } as Location;
    const prodCandidates = apiBaseCandidates(prodLocation);
    const absoluteProdCandidates = absoluteApiBaseCandidates(prodLocation);

    expect(prodCandidates.join(' ')).not.toContain('localhost');
    expect(prodCandidates.join(' ')).not.toContain('127.0.0.1');
    expect(prodCandidates.join(' ')).not.toContain(':8000');
    expect(prodCandidates.join(' ')).not.toContain(':8010');
    expect(absoluteProdCandidates.join(' ')).not.toContain('localhost');
    expect(absoluteProdCandidates.join(' ')).not.toContain('127.0.0.1');
    expect(absoluteProdCandidates.join(' ')).not.toContain(':8000');
    expect(absoluteProdCandidates.join(' ')).not.toContain(':8010');
  });

  it('keeps localhost fallback candidates for local development', () => {
    const localLocation = { protocol: 'http:', hostname: 'localhost' } as Location;
    const localCandidates = apiBaseCandidates(localLocation);

    expect(localCandidates).toContain('http://localhost:8000/api');
    expect(localCandidates).toContain('http://localhost:8010/api');
    expect(localCandidates).toContain('http://127.0.0.1:8000/api');
    expect(localCandidates).toContain('http://127.0.0.1:8010/api');
  });

  it('sends persona_id when a persona is selected', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => baseResponse,
    } as Response);

    await askQuestion('Doanh thu?', 'session_1', 'ceo');

    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(init.body))).toMatchObject({
      question: 'Doanh thu?',
      session_id: 'session_1',
      persona_id: 'ceo',
    });
  });

  it('sends structured clarification entity_set_id on non-stream requests', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => baseResponse,
    } as Response);

    await askQuestion('Doanh thu?', 'session_1', 'ceo', 'turn_1.project');

    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(init.body))).toMatchObject({
      question: 'Doanh thu?',
      session_id: 'session_1',
      persona_id: 'ceo',
      clarification_entity_set_id: 'turn_1.project',
    });
  });

  it('sends structured clarification entity_set_id on stream requests', async () => {
    const streamPayload = `data: ${JSON.stringify({
      event: 'done',
      data: { response: baseResponse },
    })}\n\n`;
    fetchMock.mockResolvedValue({
      ok: true,
      body: new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode(streamPayload));
          controller.close();
        },
      }),
    } as Response);

    await askQuestionStream('Doanh thu?', 'session_1', vi.fn(), 'ceo', 'turn_1.project');

    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(init.body))).toMatchObject({
      question: 'Doanh thu?',
      session_id: 'session_1',
      persona_id: 'ceo',
      clarification_entity_set_id: 'turn_1.project',
    });
  });

  it('sends web_search_mode when provided', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => baseResponse,
    } as Response);

    await askQuestion('So sánh với nguồn web', 'session_1', 'ceo', undefined, 'off');

    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(init.body))).toMatchObject({
      question: 'So sánh với nguồn web',
      session_id: 'session_1',
      persona_id: 'ceo',
      web_search_mode: 'off',
    });
  });

  it('falls back to another local API base when the first host fails', async () => {
    fetchMock
      .mockRejectedValueOnce(new Error('connection refused'))
      .mockResolvedValueOnce({
        ok: true,
        json: async () => baseResponse,
      } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.sql).toBe('SELECT 1');
  });

  it('maps backend detail message on API failure', async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Only SELECT queries are allowed' }),
    } as Response);

    await expect(askQuestion('bad', 'session_1')).rejects.toThrow('Only SELECT queries are allowed');
  });

  it('returns connection error message when network fails', async () => {
    fetchMock.mockRejectedValue(new Error('network down'));

    await expect(askQuestion('Doanh thu?', 'session_1')).rejects.toThrow(
      'Không thể kết nối tới máy chủ API'
    );
  });

  it('repairs mojibake text in analytics insight payloads', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        ...baseResponse,
        insight: {
          ...baseResponse.insight,
          summary: 'Káº¿t quáº£ hiá»‡n cho tháº¥y Giếng khoan Tây Nam 41 Ä‘ang dáº«n Ä‘áº§u vá» lợi nhuận.',
          trends: ['BiÃªn lá»£i nhuáº­n trung bÃ¬nh cá»§a nhÃ³m top Ä‘áº¡t 19.2%.'],
          anomalies: ['Thi công Cá Voi Xanh 43 cÃ³ biÃªn lá»£i nhuáº­n tháº¥p nháº¥t.'],
          causes: ['ChÃªnh lá»‡ch biÃªn lá»£i nhuáº­n cho tháº¥y cáº¥u trÃºc doanh thu/chi phÃ­ khÃ´ng Ä‘á»“ng Ä‘á»u.'],
        },
        charts: [
          {
            ...baseResponse.charts[0],
            description: 'Biá»ƒu Ä‘á»“ cho tháº¥y xu hÆ°á»›ng lá»£i nhuáº­n.',
          },
        ],
      }),
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(result.insight.summary).toContain('Kết quả hiện cho thấy');
    expect(result.insight.summary).toContain('đang dẫn đầu về lợi nhuận');
    expect(result.insight.trends[0]).toContain('Biên lợi nhuận trung bình');
    expect(result.insight.anomalies[0]).toContain('có biên lợi nhuận thấp nhất');
    expect(result.insight.causes[0]).toContain('cấu trúc doanh thu/chi phí');
    expect(result.charts[0].description).toContain('Biểu đồ cho thấy xu hướng lợi nhuận');
  });

  it('accepts a public demo response without internal fields', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        question: 'test',
        columns: ['value'],
        column_labels: { value: 'giá trị' },
        rows: [{ value: 1 }],
        charts: [],
        insight: baseResponse.insight,
        cached: false,
        latency_ms: 10,
        query_mode: 'ranking',
        response_type: 'analytics',
      }),
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(result.sql).toBeUndefined();
    expect(result.entity_resolutions).toBeUndefined();
    expect(result.rows).toEqual([{ value: 1 }]);
  });

  it('returns template catalog entries for onboarding', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        templates: [
          {
            slug: 'commerce_logistics',
            name: 'Commerce & Logistics',
            description: 'Retail and 3PL starter template',
            status: 'ready',
            metric_count: 12,
            starter_question_count: 10,
            sample_doc_count: 6,
            metrics: [],
            starter_questions: ['Top 5 SKU nào bán chạy nhất tuần qua?'],
            sample_corpus_files: ['hop_dong_3pl.md'],
            landing: { hero: '# Hero' },
            assets: { schema_sql: true, data_contract: true, excel_template: 'excel_template.xlsx' },
          },
        ],
      }),
    } as Response);

    const result = await listTemplates();

    expect(result[0].slug).toBe('commerce_logistics');
    expect(result[0].starter_questions[0]).toContain('SKU');
  });

  it('posts template selection and reads org usage summary', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org: {
            org_id: 'alpha-logistics',
            org_name: 'Alpha Logistics',
            industry: 'commerce_logistics',
            plan: 'trial',
          },
          template: {
            slug: 'commerce_logistics',
            name: 'Commerce & Logistics',
            description: '',
            status: 'ready',
            metric_count: 12,
            starter_question_count: 10,
            sample_doc_count: 6,
            metrics: [],
            starter_questions: [],
            sample_corpus_files: [],
            landing: {},
            assets: { schema_sql: true, data_contract: true, excel_template: 'excel_template.xlsx' },
          },
          bootstrap_applied: false,
          ingested_documents: 0,
          notes: [],
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'alpha-logistics',
          plan: 'trial',
          billing_status: 'trialing',
          trial_ends_at: null,
          limits: { monthly_query_limit: 500, seat_limit: 3, rag_doc_limit: 250 },
          usage: {
            queries_this_month: 2,
            seats_used: 3,
            rag_docs_uploaded: 0,
            cache_hits_this_month: 1,
            estimated_cost_saved_usd: 0.03,
          },
          utilization: { queries_ratio: 0.004, seats_ratio: 1, rag_docs_ratio: 0 },
          near_limit_dimensions: ['seats'],
          upgrade_recommended: true,
          notes: [],
        }),
      } as Response);

    const applyResult = await applyCurrentOrgTemplate('commerce_logistics');
    const usageResult = await getCurrentOrgUsage();

    expect(applyResult.org.industry).toBe('commerce_logistics');
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      expect.stringMatching(/\/api\/orgs\/current\/template$/),
      expect.objectContaining({ method: 'POST' }),
    );
    expect(usageResult.upgrade_recommended).toBe(true);
    expect(usageResult.near_limit_dimensions).toContain('seats');
  });

  it('selects a plan and builds checkout and portal scaffolds', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org: {
            org_id: 'alpha-logistics',
            org_name: 'Alpha Logistics',
            industry: 'commerce_logistics',
            plan: 'growth',
            billing_status: 'trialing',
          },
          selected_price: {
            currency: 'USD',
            cycle: 'monthly',
            amount: 499,
            price_id: null,
          },
          trial_started: true,
          next_action: 'checkout_optional_during_trial',
          notes: [],
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org: {
            org_id: 'alpha-logistics',
            org_name: 'Alpha Logistics',
            industry: 'commerce_logistics',
            plan: 'growth',
            billing_status: 'trialing',
          },
          selected_price: {
            currency: 'USD',
            cycle: 'monthly',
            amount: 499,
            price_id: null,
          },
          mode: 'config_required',
          session_id: 'checkout_intent_123',
          checkout_url: null,
          success_url: 'http://localhost:5173/dashboard/billing?checkout=success',
          cancel_url: 'http://localhost:5173/dashboard/billing?checkout=cancel',
          missing_config: ['STRIPE_SECRET_KEY'],
          next_action: 'Provide Stripe keys and price IDs to enable live checkout session creation.',
          preview_payload: { mode: 'subscription' },
          notes: [],
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'alpha-logistics',
          mode: 'config_required',
          portal_url: null,
          return_url: 'http://localhost:5173/dashboard/billing',
          missing_config: ['STRIPE_SECRET_KEY', 'stripe_customer_id'],
          next_action: 'Connect Stripe customer data before launching the customer portal.',
          preview_payload: { configuration: 'default' },
          notes: [],
        }),
      } as Response);

    const selection = await selectCurrentOrgPlan({ plan: 'growth' });
    const checkout = await createCurrentOrgCheckoutSession({ plan: 'growth' });
    const portal = await createCurrentOrgPortalSession();

    expect(selection.org.plan).toBe('growth');
    expect(checkout.mode).toBe('config_required');
    expect(checkout.session_id).toBe('checkout_intent_123');
    expect(portal.missing_config).toContain('stripe_customer_id');
  });

  it('updates org profile and manages org members', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'alpha-logistics',
          org_name: 'Alpha Logistics Updated',
          industry: 'commerce_logistics',
          company_size: '50-200',
          country: 'Vietnam',
          phone: '+84 901 234 567',
          onboarding_completed_at: '2026-05-15T01:02:03Z',
          plan: 'growth',
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ([
          {
            org_id: 'alpha-logistics',
            user_id: 'owner@alpha.com',
            user_email: 'owner@alpha.com',
            role: 'admin',
            joined_at: '2026-05-15T01:02:03Z',
          },
        ]),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'alpha-logistics',
          user_id: 'analyst@alpha.com',
          user_email: 'analyst@alpha.com',
          role: 'analyst',
          joined_at: '2026-05-15T01:04:00Z',
        }),
      } as Response);

    const org = await updateCurrentOrgProfile({
      orgName: 'Alpha Logistics Updated',
      companySize: '50-200',
      country: 'Vietnam',
      phone: '+84 901 234 567',
      onboardingCompleted: true,
    });
    const members = await listCurrentOrgMembers();
    const member = await createCurrentOrgMember({
      userId: 'analyst@alpha.com',
      userEmail: 'analyst@alpha.com',
      role: 'analyst',
    });

    expect(org.company_size).toBe('50-200');
    expect(members[0].role).toBe('admin');
    expect(member.user_id).toBe('analyst@alpha.com');
  });

  it('reads briefing schedules and treats 404 as feature hidden', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          items: [
            {
              id: 7,
              org_id: 'alpha-logistics',
              owner_user_id: 'owner@example.com',
              name: 'ORCA Daily Brief',
              frequency: 'daily',
              send_time: '07:30',
              timezone: 'Asia/Ho_Chi_Minh',
              enabled: true,
              kpi_set: ['revenue_net'],
              sections: { headline: true },
              recipients: ['owner@example.com'],
              created_at: '2026-05-21T00:00:00Z',
              updated_at: '2026-05-21T00:00:00Z',
            },
          ],
          history: [],
          org_tier: 'growth',
          flag_enabled: true,
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: false,
        status: 404,
        json: async () => ({ detail: 'Briefings are disabled.' }),
      } as Response);

    const visible = await listBriefings();
    const hidden = await listBriefings();

    expect(visible?.items[0].name).toBe('ORCA Daily Brief');
    expect(hidden).toBeNull();
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      expect.stringMatching(/\/api\/briefings$/),
      expect.any(Object),
    );
  });

  it('creates, updates, and sends a test briefing', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          id: 7,
          org_id: 'alpha-logistics',
          owner_user_id: 'owner@example.com',
          name: 'ORCA Daily Brief',
          frequency: 'daily',
          send_time: '07:30',
          timezone: 'Asia/Ho_Chi_Minh',
          enabled: true,
          kpi_set: ['revenue_net'],
          sections: { headline: true },
          recipients: ['owner@example.com'],
          created_at: '2026-05-21T00:00:00Z',
          updated_at: '2026-05-21T00:00:00Z',
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          id: 7,
          org_id: 'alpha-logistics',
          owner_user_id: 'owner@example.com',
          name: 'Ops Brief',
          frequency: 'daily',
          send_time: '07:30',
          timezone: 'Asia/Ho_Chi_Minh',
          enabled: false,
          kpi_set: ['revenue_net', 'aov'],
          sections: { headline: true, anomalies: true },
          recipients: ['owner@example.com'],
          created_at: '2026-05-21T00:00:00Z',
          updated_at: '2026-05-21T00:01:00Z',
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ ok: true, status: 'sent', delivery_count: 1 }),
      } as Response);

    const created = await createBriefing({ name: 'ORCA Daily Brief' });
    const updated = await updateBriefing(7, {
      name: 'Ops Brief',
      enabled: false,
      kpiSet: ['revenue_net', 'aov'],
      sections: { headline: true, anomalies: true },
    });
    const sent = await sendTestBriefing(7);

    expect(created.id).toBe(7);
    expect(updated.name).toBe('Ops Brief');
    expect(sent.status).toBe('sent');

    const [, createInit] = fetchMock.mock.calls[0];
    expect(JSON.parse(String(createInit.body))).toMatchObject({ name: 'ORCA Daily Brief' });

    const [, updateInit] = fetchMock.mock.calls[1];
    expect(JSON.parse(String(updateInit.body))).toMatchObject({
      name: 'Ops Brief',
      enabled: false,
      kpi_set: ['revenue_net', 'aov'],
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      expect.stringMatching(/\/api\/briefings\/7\/send-test$/),
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('reads workspace readiness for setup gating', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        is_ready: false,
        template_applied: false,
        has_data: false,
        missing_steps: ['template', 'data'],
        checked_at: '2026-05-19T08:30:00Z',
      }),
    } as Response);

    const readiness = await getCurrentOrgReadiness();

    expect(readiness.is_ready).toBe(false);
    expect(readiness.missing_steps).toEqual(['template', 'data']);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/orgs\/current\/readiness$/),
      expect.objectContaining({ headers: expect.any(Object) }),
    );
  });

  it('reads and updates workspace web search feature state', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'org_alpha',
          ai_excel_import: {
            feature_key: 'ai_excel_import',
            allowed: true,
            enabled: true,
            locked_reason: null,
            required_tiers: ['growth', 'business'],
            org_tier: 'growth',
          },
          web_search: {
            feature_key: 'web_search',
            allowed: true,
            enabled: true,
            locked_reason: null,
            required_tiers: ['growth', 'business'],
            org_tier: 'growth',
          },
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'org_alpha',
          ai_excel_import: {
            feature_key: 'ai_excel_import',
            allowed: true,
            enabled: true,
            locked_reason: null,
            required_tiers: ['growth', 'business'],
            org_tier: 'growth',
          },
          web_search: {
            feature_key: 'web_search',
            allowed: true,
            enabled: false,
            locked_reason: null,
            required_tiers: ['growth', 'business'],
            org_tier: 'growth',
          },
        }),
      } as Response);

    const current = await getCurrentOrgFeatures();
    const updated = await updateCurrentOrgWebSearchFeature(false);

    expect(current.web_search.enabled).toBe(true);
    expect(updated.web_search.enabled).toBe(false);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      expect.stringMatching(/\/api\/orgs\/current\/features$/),
      expect.objectContaining({ headers: expect.any(Object) }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      expect.stringMatching(/\/api\/orgs\/current\/features\/web-search$/),
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ enabled: false }),
      }),
    );
  });

  it('updates workspace ai excel import feature state', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        org_id: 'org_alpha',
        ai_excel_import: {
          feature_key: 'ai_excel_import',
          allowed: true,
          enabled: false,
          locked_reason: null,
          required_tiers: ['growth', 'business'],
          org_tier: 'growth',
        },
        web_search: {
          feature_key: 'web_search',
          allowed: true,
          enabled: true,
          locked_reason: null,
          required_tiers: ['growth', 'business'],
          org_tier: 'growth',
        },
      }),
    } as Response);

    const updated = await updateCurrentOrgAiExcelImportFeature(false);

    expect(updated.ai_excel_import.enabled).toBe(false);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/orgs\/current\/features\/ai-excel-import$/),
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ enabled: false }),
      }),
    );
  });

  it('reads and updates onboarding setup state', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'org_alpha',
          setup_step: 'upload',
          setup_template: 'heavy_industry',
          setup_updated_at: '2026-05-22T10:00:00Z',
          onboarding_completed_at: null,
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'org_alpha',
          setup_step: 'done',
          setup_template: 'heavy_industry',
          setup_updated_at: '2026-05-22T10:05:00Z',
          onboarding_completed_at: '2026-05-22T10:05:00Z',
        }),
      } as Response);

    const current = await getCurrentOrgSetupState();
    const updated = await updateCurrentOrgSetupState({
      setupStep: 'done',
      setupTemplate: 'heavy_industry',
      onboardingCompleted: true,
    });

    expect(current.setup_step).toBe('upload');
    expect(updated.onboarding_completed_at).toBe('2026-05-22T10:05:00Z');
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      expect.stringMatching(/\/api\/orgs\/current\/setup$/),
      expect.objectContaining({ headers: expect.any(Object) }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      expect.stringMatching(/\/api\/orgs\/current\/setup$/),
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({
          setup_step: 'done',
          setup_template: 'heavy_industry',
          onboarding_completed: true,
        }),
      }),
    );
  });

  it('uses the invite endpoint for pending member setup', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        invite_id: 'invite_demo123',
        invited_at: '2026-05-19T08:35:00Z',
        expires_at: '2026-05-26T08:35:00Z',
      }),
    } as Response);

    const member = await inviteCurrentOrgMember({
      email: 'invitee@alpha.com',
      role: 'viewer',
    });

    expect(member.invite_id).toBe('invite_demo123');
    expect(member.expires_at).toBe('2026-05-26T08:35:00Z');
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/orgs\/current\/members\/invite$/),
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ email: 'invitee@alpha.com', role: 'viewer' }),
      }),
    );
  });

  it('reads and resolves pending cross-org invites', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ([
          {
            org_id: 'paid-org',
            org_name: 'Paid Org',
            industry: 'heavy_industry',
            plan: 'growth',
            role_offered: 'viewer',
            invited_by: 'admin@example.com',
            invited_at: '2026-05-24T08:35:00Z',
            expires_at: '2026-05-31T08:35:00Z',
            members: [{ user_email: 'admin@example.com', role: 'admin' }],
          },
        ]),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'paid-org',
          org_name: 'Paid Org',
          role: 'viewer',
          joined_at: '2026-05-24T09:00:00Z',
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ ok: true }),
      } as Response);

    const invites = await getPendingInvites();
    const accepted = await acceptPendingInvite('paid-org');
    await declinePendingInvite('paid-org');

    expect(invites[0].org_id).toBe('paid-org');
    expect(accepted.role).toBe('viewer');
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      expect.stringMatching(/\/api\/invites\/pending$/),
      expect.objectContaining({ headers: expect.any(Object) }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      expect.stringMatching(/\/api\/invites\/pending\/accept$/),
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ org_id: 'paid-org' }),
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      expect.stringMatching(/\/api\/invites\/pending\/decline$/),
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ org_id: 'paid-org' }),
      }),
    );
  });

  it('creates an import preview request with multipart form data', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        file_name: 'dim_business_unit.csv',
        file_size_bytes: 128,
        template_slug: 'heavy_industry',
        plan: 'trial',
        supported: true,
        table_summaries: [{ table_name: 'dim_business_unit', row_count: 1, columns: ['unit_name'] }],
        missing_tables: [],
        errors: [],
        notes: [],
        ai_summary: null,
        summary: { block_count: 0, warn_count: 0, can_commit: true },
        requires_ai_mapping: false,
        ai_mapping_available: true,
        ai_mapping_locked_reason: null,
        suggested_action: 'ready_for_commit',
      }),
    } as Response);

    const file = new File(['unit_name\nOperations South\n'], 'dim_business_unit.csv', { type: 'text/csv' });
    const preview = await previewCurrentOrgImport(file);

    expect(preview.supported).toBe(true);
    expect(preview.summary.can_commit).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/orgs\/current\/data\/import-preview$/),
      expect.objectContaining({ method: 'POST', body: expect.any(FormData) }),
    );
  });

  it('creates an ai import mapping request with multipart form data', async () => {
    const timeoutSpy = vi.spyOn(AbortSignal, 'timeout');
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        file_name: 'messy.xlsx',
        file_size_bytes: 128,
        template_slug: 'mechanical_manufacturing',
        plan: 'growth',
        supported: true,
        table_summaries: [{ table_name: 'fact_downtime', row_count: 1, columns: ['machine_code'] }],
        missing_tables: [],
        errors: [],
        notes: [],
        ai_summary: null,
        summary: { block_count: 0, warn_count: 1, can_commit: true },
        requires_ai_mapping: false,
        ai_mapping_available: true,
        ai_mapping_locked_reason: null,
        suggested_action: 'ready_for_commit',
      }),
    } as Response);

    const file = new File(['fake'], 'messy.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    const preview = await runCurrentOrgImportAiMap(file);

    expect(preview.ai_mapping_available).toBe(true);
    expect(timeoutSpy).toHaveBeenCalledWith(90_000);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/orgs\/current\/data\/import-ai-map$/),
      expect.objectContaining({ method: 'POST', body: expect.any(FormData) }),
    );
  });

  it('creates a full import request with multipart form data', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        org: {
          org_id: 'alpha-logistics',
          org_name: 'Alpha Logistics',
          industry: 'commerce_logistics',
          active_import_batch_id: 'commerce_logistics-20260515073000',
          active_imported_at: '2026-05-15T07:30:00Z',
          plan: 'trial',
        },
        batch_id: 'commerce_logistics-20260515073000',
        file_name: 'sales.xlsx',
        file_size_bytes: 2048,
        template_slug: 'commerce_logistics',
        imported_tables: { fact_sales: 5, dim_product: 2 },
        warnings: [],
        activated: true,
        notes: [],
      }),
    } as Response);

    const file = new File(['fake'], 'sales.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    const payload = await commitCurrentOrgImport(file);

    expect(payload.activated).toBe(true);
    expect(payload.batch_id).toContain('commerce_logistics');
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/orgs\/current\/data\/import$/),
      expect.objectContaining({ method: 'POST', body: expect.any(FormData) }),
    );
  });

  it('loads and updates org definitions for the onboarding editor', async () => {
    fetchMock
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'alpha-logistics',
          template_slug: 'commerce_logistics',
          metrics: [
            {
              name: 'revenue_by_channel',
              label: 'Doanh thu theo kenh',
              description: 'Mac dinh',
              formula_expression: 'SUM(s.revenue) FROM fact_sales s GROUP BY s.channel',
              grain: 'month',
              owner: 'Sales Team',
              tags: ['revenue'],
              aliases: ['doanh thu'],
              overridden: false,
            },
          ],
          columns: [
            {
              table_name: 'fact_sales',
              table_label: 'Fact Sales',
              table_description: 'Sales rows',
              column_name: 'channel',
              label: 'Channel',
              description: 'Sales channel',
              dtype: 'str',
              required: false,
              overridden: false,
            },
          ],
          metric_override_count: 0,
          column_override_count: 0,
          notes: [],
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          org_id: 'alpha-logistics',
          template_slug: 'commerce_logistics',
          metrics: [
            {
              name: 'revenue_by_channel',
              label: 'Doanh thu theo kenh ban hang',
              description: 'Da override',
              formula_expression: 'SUM(s.revenue) FROM fact_sales s GROUP BY s.channel',
              grain: 'month',
              owner: 'Revenue Ops',
              tags: ['revenue', 'channel'],
              aliases: ['doanh thu', 'kenh ban'],
              overridden: true,
            },
          ],
          columns: [
            {
              table_name: 'fact_sales',
              table_label: 'Fact Sales',
              table_description: 'Sales rows',
              column_name: 'channel',
              label: 'Kenh ban hang',
              description: 'Kenh doanh thu chinh',
              dtype: 'str',
              required: false,
              overridden: true,
            },
          ],
          metric_override_count: 1,
          column_override_count: 1,
          notes: [],
        }),
      } as Response);

    const definitions = await getCurrentOrgDefinitions();
    const updated = await updateCurrentOrgDefinitions({
      metrics: [
        {
          name: 'revenue_by_channel',
          label: 'Doanh thu theo kenh ban hang',
          description: 'Da override',
          owner: 'Revenue Ops',
          tags: ['revenue', 'channel'],
          aliases: ['doanh thu', 'kenh ban'],
        },
      ],
      columns: [
        {
          tableName: 'fact_sales',
          columnName: 'channel',
          label: 'Kenh ban hang',
          description: 'Kenh doanh thu chinh',
        },
      ],
    });

    expect(definitions.template_slug).toBe('commerce_logistics');
    expect(updated.metric_override_count).toBe(1);
    expect(updated.columns[0].overridden).toBe(true);
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      expect.stringMatching(/\/api\/orgs\/current\/definitions$/),
      expect.objectContaining({ method: 'PATCH' }),
    );
  });
});
