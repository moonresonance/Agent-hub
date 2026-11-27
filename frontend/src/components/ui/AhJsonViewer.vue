<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { t } from '@/i18n';
import AhIcon from './AhIcon.vue';

const props = withDefaults(
  defineProps<{
    value: unknown;
    collapsed?: boolean;
    maxHeight?: string;
    copyable?: boolean;
    label?: string;
  }>(),
  {
    collapsed: false,
    maxHeight: '320px',
    copyable: true,
  },
);

const isCollapsed = ref(props.collapsed);
const copyState = ref<'idle' | 'copied' | 'failed'>('idle');
let copyTimer: ReturnType<typeof setTimeout> | null = null;

watch(
  () => props.collapsed,
  (next) => {
    isCollapsed.value = next;
  },
);

const formattedJson = computed(() => {
  if (props.value === undefined) return 'undefined';
  if (typeof props.value === 'string') return props.value;
  try {
    return JSON.stringify(props.value, null, 2) ?? 'null';
  } catch {
    return String(props.value);
  }
});

async function copyJson(): Promise<void> {
  let ok = false;
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    try {
      await navigator.clipboard.writeText(formattedJson.value);
      ok = true;
    } catch {
      ok = false;
    }
  }
  if (!ok && typeof document !== 'undefined') {
    const ta = document.createElement('textarea');
    ta.value = formattedJson.value;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try {
      ok = typeof document.execCommand === 'function' && document.execCommand('copy');
    } catch {
      ok = false;
    } finally {
      document.body.removeChild(ta);
    }
  }
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
  }
  copyState.value = ok ? 'copied' : 'failed';
  copyTimer = setTimeout(() => {
    copyState.value = 'idle';
  }, 1600);
}

onBeforeUnmount(() => {
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
  }
});
</script>

<template>
  <div class="ah-json-viewer">
    <div class="ah-json-toolbar">
      <button
        type="button"
        class="ah-json-toggle"
        :aria-expanded="!isCollapsed"
        @click="isCollapsed = !isCollapsed"
      >
        <AhIcon :name="isCollapsed ? 'chevron-right' : 'chevron-down'" :size="14" />
        <span class="ah-json-label">{{ label || t('ui.json.defaultLabel') }}</span>
      </button>

      <button
        v-if="copyable"
        type="button"
        class="ah-json-copy"
        @click="copyJson"
      >
        <AhIcon :name="copyState === 'copied' ? 'check' : 'copy'" :size="13" />
        <span>{{
          copyState === 'copied'
            ? t('ui.json.copied')
            : copyState === 'failed'
              ? t('ui.json.failed')
              : t('ui.json.copy')
        }}</span>
      </button>
    </div>

    <pre
      v-if="!isCollapsed"
      class="json-block ah-json-pre"
      :style="{ maxHeight }"
    ><code>{{ formattedJson }}</code></pre>
  </div>
</template>

<style scoped>
.ah-json-viewer {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  overflow: hidden;
}

.ah-json-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: 6px var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
}

.ah-json-toggle,
.ah-json-copy {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  padding: 2px 4px;
  border-radius: var(--radius-sm);
}

.ah-json-toggle:hover,
.ah-json-copy:hover {
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

.ah-json-label {
  font-family: var(--font-mono);
  font-weight: 500;
}

.ah-json-pre {
  margin: 0;
  border: none;
  border-radius: 0;
  overflow-y: auto;
  overflow-x: auto;
  white-space: pre;
}
</style>
