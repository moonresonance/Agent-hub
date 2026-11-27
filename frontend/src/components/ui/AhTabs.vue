<script lang="ts">
export interface TabItem {
  id: string;
  label: string;
  count?: number;
  disabled?: boolean;
  testId?: string;
}
</script>

<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    modelValue: string;
    tabs: TabItem[];
    variant?: 'underline' | 'pill';
  }>(),
  {
    variant: 'underline',
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: string];
}>();

function selectTab(tab: TabItem): void {
  if (tab.disabled || tab.id === props.modelValue) return;
  emit('update:modelValue', tab.id);
}

function handleKeydown(event: KeyboardEvent, index: number): void {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
  const enabledTabs = props.tabs.filter((t) => !t.disabled);
  if (enabledTabs.length === 0) return;

  const currentTab = props.tabs[index];
  const enabledIdx = currentTab ? enabledTabs.findIndex((t) => t.id === currentTab.id) : 0;
  const delta = event.key === 'ArrowRight' ? 1 : -1;
  const nextIdx = (Math.max(0, enabledIdx) + delta + enabledTabs.length) % enabledTabs.length;
  const nextTab = enabledTabs[nextIdx];
  if (nextTab) {
    event.preventDefault();
    emit('update:modelValue', nextTab.id);
  }
}
</script>

<template>
  <div class="ah-tabs-root">
    <div
      class="ah-tabs-list"
      :class="`ah-tabs-list--${variant}`"
      role="tablist"
    >
      <button
        v-for="(tab, idx) in tabs"
        :key="tab.id"
        type="button"
        role="tab"
        class="ah-tab-btn"
        :class="{
          'is-active': tab.id === modelValue,
          'is-disabled': Boolean(tab.disabled),
        }"
        :aria-selected="tab.id === modelValue ? 'true' : 'false'"
        :disabled="tab.disabled"
        :data-testid="tab.testId"
        @click="selectTab(tab)"
        @keydown="handleKeydown($event, idx)"
      >
        <slot name="tab" :tab="tab" :active="tab.id === modelValue">
          <span class="ah-tab-label">{{ tab.label }}</span>
          <span v-if="tab.count !== undefined" class="ah-tab-count font-mono tabular-nums">
            {{ tab.count }}
          </span>
        </slot>
      </button>
    </div>

    <div v-if="$slots.default" class="ah-tabs-panel">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.ah-tabs-root {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.ah-tabs-list {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}

.ah-tabs-list::-webkit-scrollbar {
  display: none;
}

.ah-tabs-list--underline {
  border-bottom: 1px solid var(--border-subtle);
  gap: var(--space-2);
}

.ah-tabs-list--pill {
  padding: var(--space-1);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.ah-tab-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-sm);
  font-weight: 500;
  white-space: nowrap;
  transition: color 0.15s ease, background-color 0.15s ease, border-color 0.15s ease;
}

.ah-tabs-list--underline .ah-tab-btn {
  padding: var(--space-2) var(--space-3);
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}

.ah-tabs-list--underline .ah-tab-btn.is-active {
  color: var(--text-primary);
  border-bottom-color: var(--accent-primary);
}

.ah-tabs-list--pill .ah-tab-btn {
  padding: 6px var(--space-3);
  border-radius: var(--radius-sm);
}

.ah-tabs-list--pill .ah-tab-btn.is-active {
  background-color: var(--bg-surface);
  color: var(--text-primary);
  box-shadow: var(--shadow-sm);
}

.ah-tab-btn:hover:not(:disabled) {
  color: var(--text-primary);
}

.ah-tab-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.ah-tab-count {
  padding: 1px 6px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-muted);
  font-size: var(--text-xs);
}

.ah-tab-btn.is-active .ah-tab-count {
  color: var(--accent-primary-hover);
  border-color: var(--accent-primary);
  background-color: var(--accent-primary-soft);
}

.ah-tabs-panel {
  min-width: 0;
}
</style>
