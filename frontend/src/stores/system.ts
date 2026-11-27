import { defineStore } from 'pinia';
import { computed, ref } from 'vue';
import { configApi, healthApi } from '@/api/endpoints';
import {
  currentLocale,
  setLocale,
  syncLocaleFromStorage,
  t,
  toggleLocale,
  type LocaleCode,
} from '@/i18n';
import type {
  ActiveProviderSummary,
  HealthResponse,
  LangSmithConfigResponse,
  LangSmithSyncState,
  ProviderProfile,
  ProvidersConfigResponse,
  SystemCapabilitiesResponse,
} from '@/api/types';

export type ThemeMode = 'dark' | 'light';
export type ShellHealthStatus = 'ok' | 'degraded' | 'offline';

const THEME_STORAGE_KEY = 'agent-hub:theme';
const RAIL_STORAGE_KEY = 'agent-hub:rail-collapsed';

function readStoredTheme(): ThemeMode {
  if (typeof window === 'undefined' || typeof localStorage === 'undefined') {
    return 'dark';
  }
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    return saved === 'light' ? 'light' : 'dark';
  } catch {
    return 'dark';
  }
}

function readStoredRailCollapsed(): boolean {
  if (typeof window === 'undefined' || typeof localStorage === 'undefined') {
    return false;
  }
  try {
    return localStorage.getItem(RAIL_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

function applyThemeToDom(mode: ThemeMode): void {
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('data-theme', mode);
  }
}

export const useSystemStore = defineStore('system', () => {
  const health = ref<HealthResponse | null>(null);
  const capabilities = ref<SystemCapabilitiesResponse | null>(null);
  const providers = ref<ProvidersConfigResponse | null>(null);
  const langsmith = ref<LangSmithConfigResponse | null>(null);
  const loading = ref(false);
  const error = ref<string | null>(null);
  const healthReachable = ref(true);

  const theme = ref<ThemeMode>(readStoredTheme());
  const railCollapsed = ref<boolean>(readStoredRailCollapsed());
  const embeddingReindexNeeded = ref<boolean>(false);

  applyThemeToDom(theme.value);
  syncLocaleFromStorage();
  const locale = computed<LocaleCode>(() => currentLocale.value);

  const activeLlmProfile = computed<ProviderProfile | ActiveProviderSummary | null>(() => {
    const activeId = providers.value?.active?.llm_id;
    const list = providers.value?.llm_profiles ?? [];
    if (activeId) {
      const found = list.find((p) => p.id === activeId);
      if (found) return found;
    }
    return capabilities.value?.active_providers?.llm ?? null;
  });

  const activeEmbeddingProfile = computed<ProviderProfile | ActiveProviderSummary | null>(() => {
    const activeId = providers.value?.active?.embedding_id;
    const list = providers.value?.embedding_profiles ?? [];
    if (activeId) {
      const found = list.find((p) => p.id === activeId);
      if (found) return found;
    }
    return capabilities.value?.active_providers?.embedding ?? null;
  });

  const activeOcrProfile = computed<ProviderProfile | ActiveProviderSummary | null>(() => {
    const activeId = providers.value?.active?.ocr_id;
    const list = providers.value?.ocr_profiles ?? [];
    if (activeId) {
      const found = list.find((p) => p.id === activeId);
      if (found) return found;
    }
    return capabilities.value?.active_providers?.ocr ?? null;
  });

  const activeRerankProfile = computed<ProviderProfile | ActiveProviderSummary | null>(() => {
    const activeId = providers.value?.active?.rerank_id;
    const list = providers.value?.rerank_profiles ?? [];
    if (activeId) {
      const found = list.find((p) => p.id === activeId);
      if (found) return found;
    }
    return capabilities.value?.active_providers?.rerank ?? null;
  });

  const langsmithBadgeStatus = computed<LangSmithSyncState>(() => {
    if (langsmith.value) {
      return langsmith.value.last_status;
    }
    if (capabilities.value?.langsmith_status) {
      return capabilities.value.langsmith_status.status;
    }
    return 'local_only';
  });

  const healthStatus = computed<ShellHealthStatus>(() => {
    if (!healthReachable.value || !health.value) {
      return 'offline';
    }
    return health.value.status === 'ok' ? 'ok' : 'degraded';
  });

  function extractErrorMessage(err: unknown): string {
    return err instanceof Error ? err.message : t('common.requestFailed');
  }

  async function refreshHealth(): Promise<void> {
    try {
      const data = await healthApi.getHealth();
      health.value = data;
      healthReachable.value = true;
      error.value = null;
    } catch (err) {
      health.value = null;
      healthReachable.value = false;
      error.value = extractErrorMessage(err);
    }
  }

  async function fetchProviders(): Promise<void> {
    providers.value = await configApi.getProviders();
  }

  async function fetchLangSmith(): Promise<void> {
    langsmith.value = await configApi.getLangSmith();
  }

  async function fetchAll(): Promise<void> {
    loading.value = true;
    error.value = null;

    const [healthRes, capRes, provRes, lsRes] = await Promise.allSettled([
      healthApi.getHealth(),
      healthApi.getCapabilities(),
      configApi.getProviders(),
      configApi.getLangSmith(),
    ]);

    const errors: string[] = [];

    if (healthRes.status === 'fulfilled') {
      health.value = healthRes.value;
      healthReachable.value = true;
    } else {
      health.value = null;
      healthReachable.value = false;
      errors.push(extractErrorMessage(healthRes.reason));
    }

    if (capRes.status === 'fulfilled') {
      capabilities.value = capRes.value;
    } else {
      errors.push(extractErrorMessage(capRes.reason));
    }

    if (provRes.status === 'fulfilled') {
      providers.value = provRes.value;
    } else {
      errors.push(extractErrorMessage(provRes.reason));
    }

    if (lsRes.status === 'fulfilled') {
      langsmith.value = lsRes.value;
    } else {
      errors.push(extractErrorMessage(lsRes.reason));
    }

    if (errors.length > 0) {
      error.value = errors[0];
    }

    loading.value = false;
  }

  function setTheme(next: ThemeMode): void {
    theme.value = next;
    applyThemeToDom(next);
    if (typeof window !== 'undefined' && typeof localStorage !== 'undefined') {
      try {
        localStorage.setItem(THEME_STORAGE_KEY, next);
      } catch {
        // ignore storage access errors
      }
    }
  }

  function toggleTheme(): void {
    setTheme(theme.value === 'dark' ? 'light' : 'dark');
  }

  function setRailCollapsed(collapsed: boolean): void {
    railCollapsed.value = collapsed;
    if (typeof window !== 'undefined' && typeof localStorage !== 'undefined') {
      try {
        localStorage.setItem(RAIL_STORAGE_KEY, String(collapsed));
      } catch {
        // ignore storage access errors
      }
    }
  }

  function toggleRail(): void {
    setRailCollapsed(!railCollapsed.value);
  }

  function setEmbeddingReindexNeeded(needed: boolean): void {
    embeddingReindexNeeded.value = needed;
  }

  return {
    health,
    capabilities,
    providers,
    langsmith,
    loading,
    error,
    theme,
    locale,
    railCollapsed,
    embeddingReindexNeeded,
    activeLlmProfile,
    activeEmbeddingProfile,
    activeOcrProfile,
    activeRerankProfile,
    langsmithBadgeStatus,
    healthStatus,
    fetchAll,
    refreshHealth,
    fetchProviders,
    fetchLangSmith,
    setTheme,
    toggleTheme,
    setLocale,
    toggleLocale,
    setRailCollapsed,
    toggleRail,
    setEmbeddingReindexNeeded,
  };
});
