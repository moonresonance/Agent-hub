import { readonly, ref, type Ref } from 'vue';
import { enUS, type MessageDictionary, type MessageKey } from './en-US';
import { zhCN } from './zh-CN';

export type LocaleCode = 'en-US' | 'zh-CN';
export const LOCALE_STORAGE_KEY = 'agent_hub_locale';

const MESSAGES: Record<LocaleCode, MessageDictionary> = {
  'en-US': enUS,
  'zh-CN': zhCN,
};

export function readStoredLocale(): LocaleCode {
  if (typeof window === 'undefined' || typeof localStorage === 'undefined') {
    return 'en-US';
  }
  try {
    return localStorage.getItem(LOCALE_STORAGE_KEY) === 'zh-CN' ? 'zh-CN' : 'en-US';
  } catch {
    return 'en-US';
  }
}

export function applyLocaleToDom(locale: LocaleCode): void {
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('lang', locale);
  }
}

const GLOBAL_LOCALE_KEY = '__AGENT_HUB_LOCALE_REF__';

function getOrCreateLocaleRef(): Ref<LocaleCode> {
  const g = globalThis as Record<string, unknown>;
  const existing = g[GLOBAL_LOCALE_KEY] as Ref<LocaleCode> | undefined;
  if (existing && typeof existing === 'object' && 'value' in existing) {
    return existing;
  }
  const created = ref<LocaleCode>(readStoredLocale());
  g[GLOBAL_LOCALE_KEY] = created;
  return created;
}

export const currentLocale = getOrCreateLocaleRef();
applyLocaleToDom(currentLocale.value);

export function syncLocaleFromStorage(): LocaleCode {
  const next = readStoredLocale();
  currentLocale.value = next;
  applyLocaleToDom(next);
  return next;
}

export function setLocale(next: LocaleCode): void {
  const normalized: LocaleCode = next === 'zh-CN' ? 'zh-CN' : 'en-US';
  currentLocale.value = normalized;
  applyLocaleToDom(normalized);
  if (typeof window !== 'undefined' && typeof localStorage !== 'undefined') {
    try {
      localStorage.setItem(LOCALE_STORAGE_KEY, normalized);
    } catch {
      // ignore storage access errors
    }
  }
}

export function toggleLocale(): LocaleCode {
  const next: LocaleCode = currentLocale.value === 'en-US' ? 'zh-CN' : 'en-US';
  setLocale(next);
  return next;
}

export function t(
  key: MessageKey,
  params?: Record<string, string | number | null | undefined>,
): string {
  const dict = MESSAGES[currentLocale.value] ?? enUS;
  let template = dict[key] ?? enUS[key] ?? key;
  if (params) {
    template = template.replace(/\{(\w+)\}/g, (_, name: string) => {
      const val = params[name];
      return val === undefined || val === null ? '' : String(val);
    });
  }
  return template;
}

export function useI18n() {
  return {
    locale: readonly(currentLocale),
    t,
    setLocale,
    toggleLocale,
    syncLocaleFromStorage,
  };
}

export { enUS, zhCN };
export type { MessageKey, MessageDictionary };
