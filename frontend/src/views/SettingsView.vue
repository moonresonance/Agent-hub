<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';
import { configApi, intentApi, wikiApi, workflowsApi } from '@/api/endpoints';
import type {
  IntentClassification,
  IntentMatchType,
  IntentRule,
  IntentStrategy,
  LangSmithTestResponse,
  ProviderCategory,
  ProviderProfile,
  ProviderProfilePayload,
  ProvidersConfigResponse,
  ProviderTestResponse,
  Workflow,
} from '@/api/types';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhCard from '@/components/ui/AhCard.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';
import { t, type LocaleCode } from '@/i18n';

type SettingsSection =
  | 'llm'
  | 'embedding'
  | 'ocr'
  | 'rerank'
  | 'intent'
  | 'langsmith'
  | 'language';

const VALID_SECTIONS: SettingsSection[] = [
  'llm',
  'embedding',
  'ocr',
  'rerank',
  'intent',
  'langsmith',
  'language',
];
const providerCategories: ProviderCategory[] = ['llm', 'embedding', 'ocr', 'rerank'];
const DEFAULT_LANGSMITH_ENDPOINT = 'https://api.smith.langchain.com';

const route = useRoute();
const router = useRouter();
const systemStore = useSystemStore();
const notify = useNotificationStore();

function parseHashSection(hash: string): SettingsSection {
  const clean = hash.replace(/^#/, '').trim() as SettingsSection;
  return VALID_SECTIONS.includes(clean) ? clean : 'llm';
}

const activeSection = ref<SettingsSection>(parseHashSection(route.hash));
const errorBanner = ref<string | null>(null);

// ============================================================================
// Providers State (LLM, Embedding, OCR)
// ============================================================================
const providersConfig = ref<ProvidersConfigResponse | null>(null);
const loadingProviders = ref(false);
const savingProfile = ref(false);
const activatingId = ref<string | null>(null);
const deletingId = ref<string | null>(null);
const testingProfileId = ref<string | null>(null);
const profileTestResults = ref<Record<string, ProviderTestResponse & { error?: string }>>({});
const reindexingWiki = ref(false);

const editingCategory = ref<ProviderCategory | null>(null);
const editingIsNew = ref(false);
const profileValidationError = ref<string | null>(null);
const temperatureValidationError = ref<string | null>(null);
const profileForm = reactive({
  id: '',
  name: '',
  provider_type: 'openai_compat',
  base_url: '',
  endpoint_url: '',
  api_key: '',
  model: '',
  temperature: '0.2',
  max_tokens: '2048',
  timeout_s: '60',
  dimensions: '384',
  languages: 'ch,en',
  is_default: false,
});

const providerTypeOptionsByCategory = computed<Record<ProviderCategory, SelectOption[]>>(() => ({
  llm: [
    { value: 'openai_compat', label: t('settings.provider.llm.openai_compat') },
    { value: 'ollama', label: t('settings.provider.llm.ollama') },
    { value: 'mock', label: t('settings.provider.llm.mock') },
  ],
  embedding: [
    { value: 'openai_compat', label: t('settings.provider.embedding.openai_compat') },
    { value: 'ollama', label: t('settings.provider.embedding.ollama') },
    { value: 'local_deterministic', label: t('settings.provider.embedding.local_deterministic') },
  ],
  ocr: [
    { value: 'rapidocr', label: t('settings.provider.ocr.rapidocr') },
    { value: 'pypdf', label: t('settings.provider.ocr.pypdf') },
    { value: 'vision_llm', label: t('settings.provider.ocr.vision_llm') },
    { value: 'http_custom', label: t('settings.provider.ocr.http_custom') },
    { value: 'tesseract', label: t('settings.provider.ocr.tesseract') },
    { value: 'mock', label: t('settings.provider.ocr.mock') },
  ],
  rerank: [
    { value: 'local_lexical', label: t('settings.provider.rerank.local_lexical') },
    { value: 'cohere_compat', label: t('settings.provider.rerank.cohere_compat') },
    { value: 'jina_compat', label: t('settings.provider.rerank.jina_compat') },
    { value: 'bge_http', label: t('settings.provider.rerank.bge_http') },
    { value: 'http_custom', label: t('settings.provider.rerank.http_custom') },
  ],
}));

// ============================================================================
// Intent Router State
// ============================================================================
const intentStrategy = ref<IntentStrategy>('hybrid_rules_llm');
const intentThreshold = ref<string>('0.7');
const intentFallbackRoute = ref<string>('chat');
const intentRules = ref<IntentRule[]>([]);
const workflows = ref<Workflow[]>([]);
const savingIntent = ref(false);
const intentValidationError = ref<string | null>(null);
const dryRunInput = ref<string>('');
const runningDryRun = ref(false);
const dryRunResult = ref<IntentClassification | null>(null);

const strategyOptions = computed<SelectOption[]>(() => [
  { value: 'hybrid_rules_llm', label: t('settings.intent.strategyHybrid') },
  { value: 'rules_only', label: t('settings.intent.strategyRules') },
  { value: 'llm_only', label: t('settings.intent.strategyLlm') },
]);

const intentRouteOptions: SelectOption[] = [
  { value: 'chat', label: 'chat' },
  { value: 'wiki_qa', label: 'wiki_qa' },
  { value: 'ocr_ingest', label: 'ocr_ingest' },
  { value: 'workflow_run', label: 'workflow_run' },
  { value: 'tool_mcp_exec', label: 'tool_mcp_exec' },
];

const matchTypeOptions: SelectOption[] = [
  { value: 'keyword', label: 'keyword' },
  { value: 'regex', label: 'regex' },
];

const workflowOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('common.none') },
  ...workflows.value.map((wf) => ({ value: wf.id, label: wf.name })),
]);

// ============================================================================
// LangSmith Observability State
// ============================================================================
const lsEnabled = ref(false);
const lsApiKey = ref('');
const lsEndpoint = ref(DEFAULT_LANGSMITH_ENDPOINT);
const lsProject = ref('agent-hub');
const lsLastStatus = ref<'local_only' | 'synced' | 'degraded'>('local_only');
const lsLastError = ref<string | null>(null);
const testingLangSmith = ref(false);
const savingLangSmith = ref(false);
const langsmithValidationError = ref<string | null>(null);
const lsTestResult = ref<LangSmithTestResponse | null>(null);

const languageOptions = computed<SelectOption[]>(() => [
  { value: 'en-US', label: t('settings.language.enLabel') },
  { value: 'zh-CN', label: t('settings.language.zhLabel') },
]);

const navItems = computed<Array<{ id: SettingsSection; label: string }>>(() => [
  { id: 'llm', label: t('settings.nav.llm') },
  { id: 'embedding', label: t('settings.nav.embedding') },
  { id: 'ocr', label: t('settings.nav.ocr') },
  { id: 'rerank', label: t('settings.nav.rerank') },
  { id: 'intent', label: t('settings.nav.intent') },
  { id: 'langsmith', label: t('settings.nav.langsmith') },
  { id: 'language', label: t('settings.nav.language') },
]);

function profilesFor(category: ProviderCategory): ProviderProfile[] {
  if (!providersConfig.value) return [];
  if (category === 'llm') return providersConfig.value.llm_profiles ?? [];
  if (category === 'embedding') return providersConfig.value.embedding_profiles ?? [];
  if (category === 'ocr') return providersConfig.value.ocr_profiles ?? [];
  return providersConfig.value.rerank_profiles ?? [];
}

function isActiveProfile(category: ProviderCategory, profile: ProviderProfile): boolean {
  if (profile.is_active) return true;
  const active = providersConfig.value?.active;
  if (!active) return false;
  if (category === 'llm') return active.llm_id === profile.id;
  if (category === 'embedding') return active.embedding_id === profile.id;
  if (category === 'ocr') return active.ocr_id === profile.id;
  return (active.rerank_id ?? null) === profile.id;
}

function scrollToSection(section: SettingsSection): void {
  if (typeof document === 'undefined') return;
  const el = document.getElementById(`settings-section-${section}`);
  el?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
}

function selectNavSection(section: SettingsSection): void {
  activeSection.value = section;
  if (route.hash !== `#${section}`) {
    void router.replace({ hash: `#${section}` });
  }
  scrollToSection(section);
}

watch(
  () => route.hash,
  (nextHash) => {
    const parsed = parseHashSection(nextHash);
    activeSection.value = parsed;
    scrollToSection(parsed);
  },
);

function normalizeProfilePayload(
  category: ProviderCategory,
  raw: {
    id: string;
    name: string;
    provider_type: string;
    base_url?: string;
    endpoint_url?: string;
    api_key?: string | null;
    model?: string;
    temperature?: number | string;
    max_tokens?: number | string;
    timeout_s?: number | string;
    dimensions?: number | string;
    languages?: string;
    is_default?: boolean;
  },
): ProviderProfilePayload {
  const maxTokensNum = Number(raw.max_tokens);
  const timeoutNum = Number(raw.timeout_s);
  const dimNum = Number(raw.dimensions);
  const tempNum = Number(raw.temperature);

  return {
    id: raw.id.trim(),
    name: raw.name.trim(),
    provider_type: raw.provider_type.trim(),
    base_url: (raw.base_url ?? '').trim(),
    endpoint_url: (raw.endpoint_url ?? '').trim(),
    api_key: raw.api_key ?? '',
    model: (raw.model ?? '').trim(),
    temperature: Number.isFinite(tempNum) ? tempNum : 0.2,
    max_tokens: Number.isFinite(maxTokensNum) && maxTokensNum >= 1 ? Math.round(maxTokensNum) : 2048,
    timeout_s: Number.isFinite(timeoutNum) && timeoutNum > 0 ? timeoutNum : 60,
    dimensions: Number.isFinite(dimNum) && dimNum >= 1 ? Math.round(dimNum) : 384,
    languages: category === 'ocr' ? (raw.languages ?? 'ch,en').trim() : (raw.languages ?? '').trim(),
    is_default: Boolean(raw.is_default),
  };
}

function snapshotActiveEmbedding(cfg: ProvidersConfigResponse | null): {
  id: string | null;
  provider_type: string;
  model: string;
  dimensions: number;
} | null {
  if (!cfg) return null;
  const activeId = cfg.active?.embedding_id ?? null;
  const prof =
    cfg.embedding_profiles.find((p) => p.id === activeId) ??
    cfg.embedding_profiles.find((p) => p.is_active) ??
    null;
  return {
    id: prof?.id ?? activeId,
    provider_type: prof?.provider_type ?? '',
    model: prof?.model ?? '',
    dimensions: prof?.dimensions ?? 0,
  };
}

function checkEmbeddingChanged(
  prev: ReturnType<typeof snapshotActiveEmbedding>,
  nextCfg: ProvidersConfigResponse,
): boolean {
  const next = snapshotActiveEmbedding(nextCfg);
  if (!prev || !next) return false;
  return (
    prev.id !== next.id ||
    prev.provider_type !== next.provider_type ||
    prev.model !== next.model ||
    prev.dimensions !== next.dimensions
  );
}

function openAddProfileForm(category: ProviderCategory): void {
  editingCategory.value = category;
  editingIsNew.value = true;
  profileValidationError.value = null;
  temperatureValidationError.value = null;
  const uid = `${category}-${Date.now().toString(36)}`;
  profileForm.id = uid;
  profileForm.name = '';
  profileForm.provider_type =
    category === 'llm'
      ? 'openai_compat'
      : category === 'embedding'
        ? 'local_deterministic'
        : category === 'ocr'
          ? 'rapidocr'
          : 'local_lexical';
  profileForm.base_url = category === 'llm' ? 'https://api.openai.com/v1' : '';
  profileForm.endpoint_url = '';
  profileForm.api_key = '';
  profileForm.model =
    category === 'llm'
      ? 'gpt-4o-mini'
      : category === 'embedding'
        ? 'hash-384'
        : category === 'rerank'
          ? 'local-lexical-v1'
          : '';
  profileForm.temperature = '0.2';
  profileForm.max_tokens = '2048';
  profileForm.timeout_s = category === 'rerank' ? '30' : '60';
  profileForm.dimensions = '384';
  profileForm.languages = 'ch,en';
  profileForm.is_default = false;
}

function openEditProfileForm(category: ProviderCategory, profile: ProviderProfile): void {
  editingCategory.value = category;
  editingIsNew.value = false;
  profileValidationError.value = null;
  temperatureValidationError.value = null;
  profileForm.id = profile.id;
  profileForm.name = profile.name;
  profileForm.provider_type = profile.provider_type;
  profileForm.base_url = profile.base_url ?? '';
  profileForm.endpoint_url = profile.endpoint_url ?? '';
  profileForm.api_key = profile.api_key ?? '';
  profileForm.model = profile.model ?? '';
  profileForm.temperature = String(profile.temperature ?? 0.2);
  profileForm.max_tokens = String(Math.max(1, profile.max_tokens || 2048));
  profileForm.timeout_s = String(profile.timeout_s > 0 ? profile.timeout_s : 60);
  profileForm.dimensions = String(Math.max(1, profile.dimensions || 384));
  profileForm.languages = profile.languages || 'ch,en';
  profileForm.is_default = Boolean(profile.is_default);
}

function cancelProfileForm(): void {
  editingCategory.value = null;
  profileValidationError.value = null;
  temperatureValidationError.value = null;
}

async function handleSaveProfile(): Promise<void> {
  if (!editingCategory.value || savingProfile.value) return;
  const category = editingCategory.value;
  profileValidationError.value = null;
  temperatureValidationError.value = null;

  if (!profileForm.name.trim()) {
    const msg = t('settings.err.nameRequired');
    profileValidationError.value = msg;
    errorBanner.value = msg;
    return;
  }

  if (category === 'llm') {
    const rawTemp = String(profileForm.temperature ?? '').trim();
    const tempNum = Number(rawTemp);
    if (rawTemp === '' || !Number.isFinite(tempNum) || tempNum < 0 || tempNum > 2) {
      const msg = t('settings.err.temperatureRange');
      temperatureValidationError.value = msg;
      profileValidationError.value = msg;
      errorBanner.value = msg;
      return;
    }
  }

  savingProfile.value = true;
  errorBanner.value = null;
  const prevEmb = snapshotActiveEmbedding(providersConfig.value);

  try {
    const payloadItem = normalizeProfilePayload(category, profileForm);
    const updateBody =
      category === 'llm'
        ? { llm_profiles: [payloadItem] }
        : category === 'embedding'
          ? { embedding_profiles: [payloadItem] }
          : category === 'ocr'
            ? { ocr_profiles: [payloadItem] }
            : { rerank_profiles: [payloadItem] };

    const updated = await configApi.updateProviders(updateBody);
    providersConfig.value = updated;
    editingCategory.value = null;

    if (category === 'embedding' && checkEmbeddingChanged(prevEmb, updated)) {
      systemStore.setEmbeddingReindexNeeded(true);
    }

    await systemStore.fetchAll();
    notify.success(
      t('settings.notify.savedProfile', {
        cat: category.toUpperCase(),
        name: payloadItem.name,
      }),
    );
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('settings.err.saveProfile');
  } finally {
    savingProfile.value = false;
  }
}

async function handleActivateProfile(
  category: ProviderCategory,
  profile: ProviderProfile,
): Promise<void> {
  if (activatingId.value) return;
  activatingId.value = profile.id;
  errorBanner.value = null;
  const prevEmb = snapshotActiveEmbedding(providersConfig.value);

  try {
    const activePatch =
      category === 'llm'
        ? { llm_id: profile.id }
        : category === 'embedding'
          ? { embedding_id: profile.id }
          : category === 'ocr'
            ? { ocr_id: profile.id }
            : { rerank_id: profile.id };

    const updated = await configApi.updateProviders({ active: activePatch });
    providersConfig.value = updated;

    if (category === 'embedding' && checkEmbeddingChanged(prevEmb, updated)) {
      systemStore.setEmbeddingReindexNeeded(true);
    }

    await systemStore.fetchAll();
    notify.success(
      t('settings.notify.activatedProfile', {
        name: profile.name,
        cat: category.toUpperCase(),
      }),
    );
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('settings.err.activateProfile');
  } finally {
    activatingId.value = null;
  }
}

async function handleTestProfile(
  category: ProviderCategory,
  profile: ProviderProfile,
): Promise<void> {
  testingProfileId.value = profile.id;
  try {
    const res = await configApi.testProvider({
      category,
      profile_id: profile.id,
    });
    profileTestResults.value = {
      ...profileTestResults.value,
      [profile.id]: res,
    };
  } catch (err) {
    const msg = err instanceof Error ? err.message : t('settings.err.testFailed');
    profileTestResults.value = {
      ...profileTestResults.value,
      [profile.id]: {
        healthy: false,
        latency_ms: 0,
        message: msg,
        model: profile.model,
        error: msg,
      },
    };
  } finally {
    testingProfileId.value = null;
  }
}

async function handleDeleteProfile(
  category: ProviderCategory,
  profile: ProviderProfile,
): Promise<void> {
  const list = profilesFor(category);
  if (isActiveProfile(category, profile) || list.length <= 1 || deletingId.value) {
    return;
  }
  deletingId.value = profile.id;
  errorBanner.value = null;
  try {
    await configApi.deleteProviderProfile(profile.id);
    providersConfig.value = await configApi.getProviders();
    await systemStore.fetchAll();
    notify.success(t('settings.notify.deletedProfile', { name: profile.name }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('settings.err.deleteProfile');
  } finally {
    deletingId.value = null;
  }
}

async function handleReindexWiki(): Promise<void> {
  if (reindexingWiki.value) return;
  reindexingWiki.value = true;
  errorBanner.value = null;
  try {
    const res = await wikiApi.reindex();
    systemStore.setEmbeddingReindexNeeded(false);
    notify.success(
      t('settings.notify.reindexed', {
        docs: res.reindexed_documents,
        chunks: res.reindexed_chunks,
        model: res.embedding_model,
      }),
    );
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('settings.err.reindex');
  } finally {
    reindexingWiki.value = false;
  }
}

// ============================================================================
// Intent Router Handlers
// ============================================================================
function addIntentRule(): void {
  intentRules.value = [
    ...intentRules.value,
    {
      id: `rule-${Date.now().toString(36)}`,
      name: t('settings.intent.newRuleDefaultName'),
      intent: 'wiki_qa',
      pattern: '',
      match_type: 'keyword',
      priority: 100,
      confidence: 0.9,
      target_workflow_id: null,
      target_tools: [],
      enabled: true,
    },
  ];
}

function removeIntentRule(idx: number): void {
  intentRules.value = intentRules.value.filter((_, i) => i !== idx);
}

async function handleSaveIntent(): Promise<void> {
  if (savingIntent.value) return;
  const rawThreshold = String(intentThreshold.value ?? '').trim();
  const threshold = Number(rawThreshold);
  if (rawThreshold === '' || !Number.isFinite(threshold) || threshold < 0 || threshold > 1) {
    const msg = t('settings.err.thresholdRange');
    intentValidationError.value = msg;
    errorBanner.value = msg;
    return;
  }

  for (let i = 0; i < intentRules.value.length; i += 1) {
    const rule = intentRules.value[i];
    if (!rule.name.trim()) {
      const msg = t('settings.err.ruleNameRequired', { num: i + 1 });
      intentValidationError.value = msg;
      errorBanner.value = msg;
      return;
    }
    if (!rule.pattern.trim()) {
      const msg = t('settings.err.rulePatternRequired', { name: rule.name.trim() });
      intentValidationError.value = msg;
      errorBanner.value = msg;
      return;
    }
  }

  savingIntent.value = true;
  intentValidationError.value = null;
  errorBanner.value = null;
  try {
    const sanitizedRules: IntentRule[] = intentRules.value.map((r) => {
      const rawConf = String(r.confidence ?? '').trim();
      const parsedConf =
        rawConf !== '' && Number.isFinite(Number(rawConf)) ? Number(r.confidence) : 0.85;
      const rawPriority = String(r.priority ?? '').trim();
      const parsedPriority =
        rawPriority !== '' && Number.isFinite(Number(rawPriority)) ? Number(r.priority) : 0;
      return {
        ...r,
        name: r.name.trim(),
        pattern: r.pattern.trim(),
        match_type: (r.match_type === 'regex' ? 'regex' : 'keyword') as IntentMatchType,
        priority: parsedPriority,
        confidence: Math.min(1, Math.max(0, parsedConf)),
        target_workflow_id: r.target_workflow_id ? r.target_workflow_id : null,
        target_tools: Array.isArray(r.target_tools) ? r.target_tools : [],
      };
    });

    const updated = await intentApi.updateRules({
      strategy: intentStrategy.value,
      confidence_threshold: threshold,
      fallback_route: intentFallbackRoute.value,
      rules: sanitizedRules,
    });

    intentStrategy.value = updated.strategy ?? intentStrategy.value;
    intentThreshold.value = String(updated.confidence_threshold ?? threshold);
    intentFallbackRoute.value = updated.fallback_route ?? intentFallbackRoute.value;
    intentRules.value = updated.rules;
    notify.success(t('settings.notify.savedIntent'));
  } catch (err) {
    const msg = err instanceof Error ? err.message : t('settings.err.saveIntent');
    intentValidationError.value = msg;
    errorBanner.value = msg;
  } finally {
    savingIntent.value = false;
  }
}

async function handleDryRunClassify(): Promise<void> {
  const text = dryRunInput.value.trim();
  if (!text || runningDryRun.value) return;
  runningDryRun.value = true;
  errorBanner.value = null;
  try {
    dryRunResult.value = await intentApi.classify({ text });
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('settings.err.dryRun');
  } finally {
    runningDryRun.value = false;
  }
}

// ============================================================================
// LangSmith Handlers
// ============================================================================
function resolveSafeEndpoint(): string {
  const trimmed = lsEndpoint.value.trim();
  return trimmed || DEFAULT_LANGSMITH_ENDPOINT;
}

async function handleTestLangSmith(): Promise<void> {
  if (testingLangSmith.value) return;
  const endpoint = resolveSafeEndpoint();
  if (!/^https?:\/\/.+/i.test(endpoint)) {
    const msg = t('settings.err.langsmithUrl');
    langsmithValidationError.value = msg;
    errorBanner.value = msg;
    return;
  }

  testingLangSmith.value = true;
  langsmithValidationError.value = null;
  errorBanner.value = null;
  try {
    const res = await configApi.testLangSmith({
      api_key: lsApiKey.value,
      endpoint,
      project: lsProject.value.trim() || 'agent-hub',
    });
    lsTestResult.value = res;
    lsLastStatus.value = res.status;
    await systemStore.fetchAll();
  } catch (err) {
    const msg = err instanceof Error ? err.message : t('settings.err.langsmithTest');
    langsmithValidationError.value = msg;
    errorBanner.value = msg;
  } finally {
    testingLangSmith.value = false;
  }
}

async function handleSaveLangSmith(): Promise<void> {
  if (savingLangSmith.value) return;
  const endpoint = resolveSafeEndpoint();
  if (!/^https?:\/\/.+/i.test(endpoint)) {
    const msg = t('settings.err.langsmithUrl');
    langsmithValidationError.value = msg;
    errorBanner.value = msg;
    return;
  }

  savingLangSmith.value = true;
  langsmithValidationError.value = null;
  errorBanner.value = null;
  try {
    const updated = await configApi.updateLangSmith({
      enabled: lsEnabled.value,
      api_key: lsApiKey.value,
      endpoint,
      project: lsProject.value.trim() || 'agent-hub',
      local_recording: true,
    });
    lsEnabled.value = updated.enabled;
    lsApiKey.value = updated.api_key ?? '';
    lsEndpoint.value = updated.endpoint || DEFAULT_LANGSMITH_ENDPOINT;
    lsProject.value = updated.project || 'agent-hub';
    lsLastStatus.value = updated.last_status;
    lsLastError.value = updated.last_error;

    await systemStore.fetchAll();
    notify.success(t('settings.notify.savedLangSmith'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('settings.err.saveLangSmith');
  } finally {
    savingLangSmith.value = false;
  }
}

const currentLocaleCode = computed<LocaleCode>(() => systemStore.locale);

function handleSelectLocale(next: string): void {
  const code: LocaleCode = next === 'zh-CN' ? 'zh-CN' : 'en-US';
  systemStore.setLocale(code);
}

async function loadAllSettings(): Promise<void> {
  loadingProviders.value = true;
  try {
    const [provRes, lsRes, intentRes, wfRes] = await Promise.allSettled([
      configApi.getProviders(),
      configApi.getLangSmith(),
      intentApi.getRules(),
      workflowsApi.list(),
    ]);

    if (provRes.status === 'fulfilled') {
      providersConfig.value = provRes.value;
    } else {
      errorBanner.value = t('settings.err.loadProviders');
    }

    if (lsRes.status === 'fulfilled') {
      lsEnabled.value = lsRes.value.enabled;
      lsApiKey.value = lsRes.value.api_key ?? '';
      lsEndpoint.value = lsRes.value.endpoint || DEFAULT_LANGSMITH_ENDPOINT;
      lsProject.value = lsRes.value.project || 'agent-hub';
      lsLastStatus.value = lsRes.value.last_status;
      lsLastError.value = lsRes.value.last_error;
    }

    if (intentRes.status === 'fulfilled') {
      intentStrategy.value = intentRes.value.strategy ?? 'hybrid_rules_llm';
      intentThreshold.value = String(intentRes.value.confidence_threshold ?? 0.7);
      intentFallbackRoute.value = intentRes.value.fallback_route ?? 'chat';
      intentRules.value = intentRes.value.rules ?? [];
    }

    if (wfRes.status === 'fulfilled') {
      workflows.value = wfRes.value;
    }
  } finally {
    loadingProviders.value = false;
  }
}

onMounted(() => {
  void loadAllSettings();
});
</script>

<template>
  <div class="settings-view">
    <div v-if="errorBanner" class="settings-error-banner" role="alert">
      <div class="settings-error-copy">
        <AhIcon name="warning" :size="16" />
        <span class="wrap-anywhere">{{ errorBanner }}</span>
      </div>
      <AhButton size="sm" variant="ghost" :aria-label="t('common.dismissError')" @click="errorBanner = null">
        <AhIcon name="close" :size="14" />
      </AhButton>
    </div>

    <!-- PM M1 Embedding Reindex Advisory Hook -->
    <div
      v-if="systemStore.embeddingReindexNeeded"
      data-testid="settings-reindex-advisory"
      class="settings-reindex-banner"
      role="status"
    >
      <div class="settings-reindex-copy">
        <AhIcon name="warning" :size="16" />
        <span>{{ t('settings.reindexBannerText') }}</span>
      </div>
      <div class="settings-reindex-actions">
        <AhButton
          data-testid="settings-reindex-btn"
          size="sm"
          variant="primary"
          :loading="reindexingWiki"
          @click="handleReindexWiki"
        >
          {{ reindexingWiki ? t('settings.reindexing') : t('settings.reindexBtn') }}
        </AhButton>
        <RouterLink to="/wiki" class="settings-wiki-link">{{ t('settings.goToWiki') }}</RouterLink>
      </div>
    </div>

    <div class="pane-split settings-split">
      <!-- Left Sub-Nav (220px) -->
      <aside class="settings-subnav" :aria-label="t('settings.navAria')">
        <button
          v-for="item in navItems"
          :key="item.id"
          type="button"
          :data-testid="`settings-nav-${item.id}`"
          class="settings-nav-btn"
          :class="{ 'is-active': activeSection === item.id }"
          @click="selectNavSection(item.id)"
        >
          {{ item.label }}
        </button>
      </aside>

      <!-- Right Sections Stack -->
      <div class="settings-content">
        <!-- Sections 1, 2, 3, 4: LLM, Embedding, OCR, Rerank Profiles -->
        <section
          v-for="cat in providerCategories"
          :id="`settings-section-${cat}`"
          :key="cat"
          class="settings-section"
        >
          <AhCard
            :title="
              cat === 'llm'
                ? t('settings.section.llm.title')
                : cat === 'embedding'
                  ? t('settings.section.embedding.title')
                  : cat === 'ocr'
                    ? t('settings.section.ocr.title')
                    : t('settings.section.rerank.title')
            "
            :subtitle="
              cat === 'llm'
                ? t('settings.section.llm.subtitle')
                : cat === 'embedding'
                  ? t('settings.section.embedding.subtitle')
                  : cat === 'ocr'
                    ? t('settings.section.ocr.subtitle')
                    : t('settings.section.rerank.subtitle')
            "
          >
            <template #actions>
              <AhButton
                :data-testid="`settings-add-${cat}-btn`"
                size="sm"
                variant="primary"
                @click="openAddProfileForm(cat)"
              >
                <template #icon-left>
                  <AhIcon name="plus" :size="14" />
                </template>
                {{ t('settings.addProfile') }}
              </AhButton>
            </template>

            <div class="settings-profiles-grid">
              <div
                v-for="profile in profilesFor(cat)"
                :key="profile.id"
                :data-testid="`settings-profile-card-${profile.id}`"
                class="settings-profile-card"
                :class="{ 'is-active': isActiveProfile(cat, profile) }"
              >
                <div class="settings-profile-head">
                  <div class="settings-profile-title">
                    <strong class="wrap-anywhere">{{ profile.name }}</strong>
                    <AhBadge v-if="isActiveProfile(cat, profile)" variant="success">
                      {{ t('common.active') }}
                    </AhBadge>
                    <AhBadge variant="neutral" mono>{{ profile.provider_type }}</AhBadge>
                  </div>
                  <span class="id-chip font-mono">{{ profile.id }}</span>
                </div>

                <div class="settings-profile-meta font-mono wrap-anywhere">
                  <span v-if="profile.model">
                    {{ t('settings.meta.model', { val: profile.model }) }}
                  </span>
                  <span v-if="profile.base_url">
                    {{ t('settings.meta.url', { val: profile.base_url }) }}
                  </span>
                  <span v-if="profile.endpoint_url">
                    {{ t('settings.meta.endpoint', { val: profile.endpoint_url }) }}
                  </span>
                  <span v-if="cat === 'embedding'" class="tabular-nums">
                    {{ t('settings.meta.dim', { val: profile.dimensions }) }}
                  </span>
                  <span v-if="cat === 'ocr' && profile.languages">
                    {{ t('settings.meta.langs', { val: profile.languages }) }}
                  </span>
                </div>

                <div
                  v-if="profileTestResults[profile.id]"
                  :data-testid="`settings-profile-test-result-${profile.id}`"
                  class="settings-test-result"
                  :class="profileTestResults[profile.id].healthy ? 'is-ok' : 'is-err'"
                >
                  <AhStatusDot :status="profileTestResults[profile.id].healthy ? 'ok' : 'error'" />
                  <span class="font-mono tabular-nums">
                    {{
                      profileTestResults[profile.id].healthy
                        ? t('settings.testOk')
                        : t('settings.testFail')
                    }} ·
                    {{ Math.round(profileTestResults[profile.id].latency_ms) }}ms
                  </span>
                  <span class="wrap-anywhere">{{ profileTestResults[profile.id].message }}</span>
                </div>

                <div class="settings-profile-actions">
                  <AhButton
                    :data-testid="`settings-profile-activate-${profile.id}`"
                    size="sm"
                    :variant="isActiveProfile(cat, profile) ? 'secondary' : 'primary'"
                    :disabled="isActiveProfile(cat, profile)"
                    :loading="activatingId === profile.id"
                    @click="handleActivateProfile(cat, profile)"
                  >
                    {{
                      isActiveProfile(cat, profile)
                        ? t('common.active')
                        : t('settings.setActive')
                    }}
                  </AhButton>

                  <AhButton
                    :data-testid="`settings-profile-test-${profile.id}`"
                    size="sm"
                    variant="secondary"
                    :loading="testingProfileId === profile.id"
                    @click="handleTestProfile(cat, profile)"
                  >
                    {{ t('settings.testConnection') }}
                  </AhButton>

                  <AhButton
                    size="sm"
                    variant="ghost"
                    @click="openEditProfileForm(cat, profile)"
                  >
                    {{ t('common.edit') }}
                  </AhButton>

                  <AhButton
                    size="sm"
                    variant="danger"
                    :disabled="isActiveProfile(cat, profile) || profilesFor(cat).length <= 1"
                    :loading="deletingId === profile.id"
                    @click="handleDeleteProfile(cat, profile)"
                  >
                    {{ t('common.delete') }}
                  </AhButton>
                </div>
              </div>
            </div>

            <!-- Inline Add / Edit Profile Form -->
            <form
              v-if="editingCategory === cat"
              class="settings-profile-form"
              novalidate
              @submit.prevent="handleSaveProfile"
            >
              <div class="settings-form-head">
                <h4>
                  {{
                    editingIsNew
                      ? t('settings.form.newTitle', { cat: cat.toUpperCase() })
                      : t('settings.form.editTitle', { name: profileForm.name })
                  }}
                </h4>
                <AhButton size="sm" variant="ghost" @click="cancelProfileForm">
                  <AhIcon name="close" :size="14" />
                </AhButton>
              </div>

              <div class="settings-form-grid">
                <AhInput
                  v-model="profileForm.name"
                  name="name"
                  :label="t('settings.form.name')"
                  :placeholder="t('settings.form.namePlaceholder')"
                  required
                />
                <AhSelect
                  v-model="profileForm.provider_type"
                  name="provider_type"
                  :label="t('settings.form.providerType')"
                  :options="providerTypeOptionsByCategory[cat]"
                />
                <AhInput
                  v-if="cat !== 'ocr'"
                  v-model="profileForm.base_url"
                  name="base_url"
                  :label="t('settings.form.baseUrl')"
                  placeholder="https://api.openai.com/v1 or http://127.0.0.1:11434"
                  mono
                />
                <AhInput
                  v-if="cat === 'ocr' || cat === 'rerank'"
                  v-model="profileForm.endpoint_url"
                  name="endpoint_url"
                  :label="
                    cat === 'rerank'
                      ? t('settings.form.rerankEndpointUrl')
                      : t('settings.form.endpointUrl')
                  "
                  :placeholder="
                    cat === 'rerank'
                      ? 'http://127.0.0.1:8080/rerank'
                      : 'http://127.0.0.1:9000/ocr'
                  "
                  mono
                />
                <AhInput
                  v-model="profileForm.api_key"
                  name="api_key"
                  :label="t('settings.form.apiKey')"
                  type="password"
                  :placeholder="t('settings.form.apiKeyPlaceholder')"
                  mono
                />
                <AhInput
                  v-model="profileForm.model"
                  name="model"
                  :label="t('settings.form.model')"
                  placeholder="gpt-4o-mini / nomic-embed-text"
                  mono
                />

                <AhInput
                  v-if="editingCategory === 'llm'"
                  v-model="profileForm.temperature"
                  name="temperature"
                  :label="t('settings.form.temperature')"
                  type="number"
                  step="0.1"
                  min="0"
                  max="2"
                  :error="temperatureValidationError ?? undefined"
                  mono
                  @update:model-value="temperatureValidationError = null"
                />
                <AhInput
                  v-if="editingCategory === 'llm'"
                  v-model="profileForm.max_tokens"
                  name="max_tokens"
                  :label="t('settings.form.maxTokens')"
                  type="number"
                  min="1"
                  mono
                />
                <AhInput
                  v-if="editingCategory === 'llm' || editingCategory === 'rerank'"
                  v-model="profileForm.timeout_s"
                  name="timeout_s"
                  :label="t('settings.form.timeout')"
                  type="number"
                  min="1"
                  mono
                />

                <AhInput
                  v-if="editingCategory === 'embedding'"
                  v-model="profileForm.dimensions"
                  name="dimensions"
                  :label="t('settings.form.dimensions')"
                  type="number"
                  min="1"
                  mono
                />

                <AhInput
                  v-if="editingCategory === 'ocr'"
                  v-model="profileForm.languages"
                  name="languages"
                  :label="t('settings.form.languages')"
                  placeholder="ch,en"
                  mono
                />
              </div>

              <div
                v-if="profileValidationError"
                data-testid="settings-profile-error"
                class="settings-test-result is-err"
              >
                <AhIcon name="warning" :size="14" />
                <span class="wrap-anywhere">{{ profileValidationError }}</span>
              </div>

              <div class="settings-form-actions">
                <AhButton variant="ghost" @click="cancelProfileForm">
                  {{ t('common.cancel') }}
                </AhButton>
                <AhButton
                  data-testid="settings-profile-save-btn"
                  type="submit"
                  variant="primary"
                  :loading="savingProfile"
                >
                  {{ t('settings.form.saveProfile') }}
                </AhButton>
              </div>
            </form>
          </AhCard>
        </section>

        <!-- Section 5: Intent Router -->
        <section id="settings-section-intent" class="settings-section">
          <AhCard
            :title="t('settings.intent.title')"
            :subtitle="t('settings.intent.subtitle')"
          >
            <div class="settings-intent-stack">
              <div class="settings-form-grid">
                <AhSelect
                  v-model="intentStrategy"
                  :label="t('settings.intent.strategy')"
                  :options="strategyOptions"
                />
                <AhInput
                  v-model="intentThreshold"
                  data-testid="settings-intent-threshold-input"
                  :label="t('settings.intent.threshold')"
                  type="number"
                  step="0.05"
                  min="0"
                  max="1"
                  mono
                />
                <AhSelect
                  v-model="intentFallbackRoute"
                  :label="t('settings.intent.fallbackRoute')"
                  :options="intentRouteOptions"
                />
              </div>

              <div class="settings-rules-header">
                <h4>{{ t('settings.intent.rulesHeader', { count: intentRules.length }) }}</h4>
                <AhButton size="sm" variant="secondary" @click="addIntentRule">
                  <template #icon-left>
                    <AhIcon name="plus" :size="14" />
                  </template>
                  {{ t('settings.intent.addRule') }}
                </AhButton>
              </div>

              <div class="table-scroll">
                <table class="settings-rules-table">
                  <thead>
                    <tr>
                      <th>{{ t('settings.intent.colName') }}</th>
                      <th>{{ t('settings.intent.colIntent') }}</th>
                      <th>{{ t('settings.intent.colMatchType') }}</th>
                      <th>{{ t('settings.intent.colPattern') }}</th>
                      <th>{{ t('settings.intent.colPriority') }}</th>
                      <th>{{ t('settings.intent.colWorkflow') }}</th>
                      <th>{{ t('settings.intent.colEnabled') }}</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-if="intentRules.length === 0">
                      <td colspan="8" class="settings-empty-cell">
                        {{ t('settings.intent.emptyRules') }}
                      </td>
                    </tr>
                    <tr v-for="(rule, idx) in intentRules" :key="rule.id">
                      <td><AhInput v-model="rule.name" :aria-label="t('settings.intent.ariaRuleName')" /></td>
                      <td>
                        <AhSelect
                          v-model="rule.intent"
                          :aria-label="t('settings.intent.ariaRuleIntent')"
                          :options="intentRouteOptions"
                        />
                      </td>
                      <td>
                        <AhSelect
                          v-model="rule.match_type"
                          :aria-label="t('settings.intent.ariaRuleMatchType')"
                          :options="matchTypeOptions"
                        />
                      </td>
                      <td><AhInput v-model="rule.pattern" :aria-label="t('settings.intent.ariaRulePattern')" mono /></td>
                      <td>
                        <AhInput
                          :model-value="String(rule.priority)"
                          :aria-label="t('settings.intent.ariaRulePriority')"
                          type="number"
                          mono
                          @update:model-value="rule.priority = Number($event) || 0"
                        />
                      </td>
                      <td>
                        <AhSelect
                          :model-value="rule.target_workflow_id ?? ''"
                          :aria-label="t('settings.intent.ariaTargetWorkflow')"
                          :options="workflowOptions"
                          @update:model-value="rule.target_workflow_id = $event || null"
                        />
                      </td>
                      <td>
                        <AhSwitch v-model="rule.enabled" :aria-label="t('settings.intent.ariaEnableRule')" />
                      </td>
                      <td>
                        <AhButton
                          size="sm"
                          variant="danger"
                          :aria-label="t('settings.intent.ariaRemoveRule')"
                          @click="removeIntentRule(idx)"
                        >
                          <AhIcon name="trash" :size="13" />
                        </AhButton>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div
                v-if="intentValidationError"
                data-testid="settings-intent-error"
                class="settings-test-result is-err"
              >
                <AhIcon name="warning" :size="14" />
                <span class="wrap-anywhere">{{ intentValidationError }}</span>
              </div>

              <div class="settings-form-actions">
                <AhButton
                  data-testid="settings-intent-save-btn"
                  variant="primary"
                  :loading="savingIntent"
                  @click="handleSaveIntent"
                >
                  {{ t('settings.intent.saveBtn') }}
                </AhButton>
              </div>

              <div class="settings-dryrun-box">
                <h4>{{ t('settings.intent.dryRunTitle') }}</h4>
                <div class="settings-dryrun-row">
                  <AhInput
                    v-model="dryRunInput"
                    data-testid="settings-intent-dryrun-input"
                    :placeholder="t('settings.intent.dryRunPlaceholder')"
                    class="settings-dryrun-input"
                    @keydown.enter="handleDryRunClassify"
                  />
                  <AhButton
                    data-testid="settings-intent-dryrun-btn"
                    variant="secondary"
                    :loading="runningDryRun"
                    :disabled="!dryRunInput.trim()"
                    @click="handleDryRunClassify"
                  >
                    {{ t('settings.intent.classifyBtn') }}
                  </AhButton>
                </div>

                <div
                  v-if="dryRunResult"
                  data-testid="settings-intent-dryrun-result"
                  class="settings-dryrun-result"
                >
                  <div class="settings-dryrun-badges">
                    <AhBadge variant="intent">{{ dryRunResult.intent }}</AhBadge>
                    <AhBadge variant="neutral" mono>
                      conf: {{ dryRunResult.confidence.toFixed(2) }}
                    </AhBadge>
                    <AhBadge variant="info">{{ dryRunResult.method }}</AhBadge>
                    <AhBadge v-if="dryRunResult.target_workflow_id" variant="primary" mono>
                      wf: {{ dryRunResult.target_workflow_id }}
                    </AhBadge>
                  </div>
                  <p class="wrap-anywhere">{{ dryRunResult.reasoning }}</p>
                </div>
              </div>
            </div>
          </AhCard>
        </section>

        <!-- Section 6: LangSmith Observability -->
        <section id="settings-section-langsmith" class="settings-section">
          <AhCard
            :title="t('settings.langsmith.title')"
            :subtitle="t('settings.langsmith.subtitle')"
          >
            <div class="settings-langsmith-stack">
              <div class="settings-ls-top-row">
                <AhSwitch
                  v-model="lsEnabled"
                  data-testid="settings-langsmith-enabled-toggle"
                  :label="t('settings.langsmith.enableLabel')"
                  :description="t('settings.langsmith.enableDesc')"
                />
                <div class="settings-ls-badges">
                  <AhBadge variant="success">{{ t('settings.langsmith.alwaysLocal') }}</AhBadge>
                  <AhBadge :variant="lsLastStatus === 'synced' ? 'langsmith' : lsLastStatus === 'degraded' ? 'warning' : 'neutral'">
                    <template #prefix>
                      <AhStatusDot :status="lsLastStatus" />
                    </template>
                    {{ lsLastStatus }}
                  </AhBadge>
                </div>
              </div>

              <div class="settings-form-grid">
                <AhInput
                  v-model="lsApiKey"
                  data-testid="settings-langsmith-apikey-input"
                  :label="t('settings.langsmith.apiKey')"
                  type="password"
                  :placeholder="t('settings.langsmith.apiKeyPlaceholder')"
                  mono
                />
                <AhInput
                  v-model="lsEndpoint"
                  data-testid="settings-langsmith-endpoint-input"
                  :label="t('settings.langsmith.endpoint')"
                  placeholder="https://api.smith.langchain.com"
                  mono
                />
                <AhInput
                  v-model="lsProject"
                  data-testid="settings-langsmith-project-input"
                  :label="t('settings.langsmith.project')"
                  placeholder="agent-hub"
                  mono
                />
              </div>

              <div
                v-if="langsmithValidationError"
                data-testid="settings-langsmith-error"
                class="settings-test-result is-err"
              >
                <AhIcon name="warning" :size="14" />
                <span class="wrap-anywhere">{{ langsmithValidationError }}</span>
              </div>

              <div
                v-if="lsTestResult"
                class="settings-test-result"
                :class="lsTestResult.healthy ? 'is-ok' : 'is-err'"
              >
                <AhStatusDot :status="lsTestResult.status" />
                <span class="font-mono tabular-nums">
                  {{ lsTestResult.status }} · {{ Math.round(lsTestResult.latency_ms) }}ms
                </span>
                <span class="wrap-anywhere">{{ lsTestResult.message }}</span>
              </div>

              <div class="settings-form-actions">
                <AhButton
                  data-testid="settings-langsmith-test-btn"
                  variant="secondary"
                  :loading="testingLangSmith"
                  @click="handleTestLangSmith"
                >
                  {{ t('settings.testConnection') }}
                </AhButton>
                <AhButton
                  data-testid="settings-langsmith-save-btn"
                  variant="primary"
                  :loading="savingLangSmith"
                  @click="handleSaveLangSmith"
                >
                  {{ t('settings.langsmith.saveBtn') }}
                </AhButton>
              </div>
            </div>
          </AhCard>
        </section>

        <!-- Section 7: Interface Language -->
        <section id="settings-section-language" class="settings-section">
          <AhCard
            :title="t('settings.language.title')"
            :subtitle="t('settings.language.subtitle')"
          >
            <div class="settings-language-stack">
              <div class="settings-language-controls">
                <AhSelect
                  :model-value="currentLocaleCode"
                  data-testid="settings-lang-select"
                  :label="t('settings.language.selectLabel')"
                  :options="languageOptions"
                  @update:model-value="handleSelectLocale"
                />

                <div class="settings-language-buttons">
                  <AhButton
                    data-testid="settings-lang-en-btn"
                    size="sm"
                    :variant="currentLocaleCode === 'en-US' ? 'primary' : 'secondary'"
                    @click="handleSelectLocale('en-US')"
                  >
                    {{ t('settings.language.enLabel') }}
                  </AhButton>
                  <AhButton
                    data-testid="settings-lang-zh-btn"
                    size="sm"
                    :variant="currentLocaleCode === 'zh-CN' ? 'primary' : 'secondary'"
                    @click="handleSelectLocale('zh-CN')"
                  >
                    {{ t('settings.language.zhLabel') }}
                  </AhButton>
                </div>
              </div>

              <p class="settings-language-hint">{{ t('settings.language.hint') }}</p>
            </div>
          </AhCard>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.settings-view {
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
  max-width: 100%;
}

.settings-error-banner,
.settings-reindex-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
}

.settings-error-banner {
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
}

.settings-error-copy {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--status-error);
  min-width: 0;
}

.settings-reindex-banner {
  background-color: var(--status-warning-soft);
  border: 1px solid var(--status-warning);
}

.settings-reindex-copy {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--text-primary);
  font-size: var(--text-sm);
  min-width: 0;
}

.settings-reindex-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.settings-wiki-link {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--accent-primary-hover);
  text-decoration: underline;
}

.settings-split {
  grid-template-columns: 220px minmax(0, 1fr);
  align-items: start;
}

.settings-subnav {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  position: sticky;
  top: var(--space-4);
  padding: var(--space-2);
  border-radius: var(--radius-lg);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.settings-nav-btn {
  padding: var(--space-2) var(--space-3);
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-secondary);
  text-align: left;
  font-size: var(--text-sm);
  font-weight: 500;
}

.settings-nav-btn:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.settings-nav-btn.is-active {
  background-color: var(--accent-primary-soft);
  color: var(--accent-primary-hover);
}

.settings-content,
.settings-intent-stack,
.settings-langsmith-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
}

.settings-profiles-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: var(--space-3);
}

.settings-profile-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  min-width: 0;
}

.settings-profile-card.is-active {
  border-color: var(--status-success);
}

.settings-profile-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-profile-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-profile-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.settings-profile-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-top: auto;
  padding-top: var(--space-2);
}

.settings-test-result {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
}

.settings-test-result.is-ok {
  background-color: var(--status-success-soft);
  border: 1px solid var(--status-success);
}

.settings-test-result.is-err {
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
  color: var(--status-error);
}

.settings-profile-form {
  margin-top: var(--space-4);
  padding: var(--space-4);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-default);
  background-color: var(--bg-surface);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.settings-form-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.settings-form-head h4,
.settings-rules-header h4,
.settings-dryrun-box h4 {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: 600;
}

.settings-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.settings-form-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-rules-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.settings-rules-table th,
.settings-rules-table td {
  padding: var(--space-2);
  text-align: left;
  border-bottom: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
  vertical-align: middle;
}

.settings-rules-table th {
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
}

.settings-empty-cell {
  text-align: center;
  color: var(--text-muted);
  padding: var(--space-4);
}

.settings-dryrun-box {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.settings-dryrun-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-dryrun-input {
  flex: 1;
  min-width: 220px;
}

.settings-dryrun-result {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
}

.settings-dryrun-badges {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-ls-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.settings-ls-badges {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-language-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.settings-language-controls {
  display: flex;
  align-items: flex-end;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.settings-language-buttons {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.settings-language-hint {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--text-muted);
}

@media (max-width: 1023px) {
  .settings-subnav {
    position: static;
    flex-direction: row;
    overflow-x: auto;
  }

  .settings-nav-btn {
    white-space: nowrap;
    flex-shrink: 0;
  }
}

@media (max-width: 767px) {
  .settings-form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
