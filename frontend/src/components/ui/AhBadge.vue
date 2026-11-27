<script setup lang="ts">
withDefaults(
  defineProps<{
    variant?:
      | 'neutral'
      | 'primary'
      | 'success'
      | 'warning'
      | 'error'
      | 'info'
      | 'intent'
      | 'wiki'
      | 'ocr'
      | 'tool'
      | 'mcp'
      | 'langsmith';
    size?: 'sm' | 'md';
    pill?: boolean;
    mono?: boolean;
  }>(),
  {
    variant: 'neutral',
    size: 'sm',
    pill: true,
    mono: false,
  },
);
</script>

<template>
  <span
    class="ah-badge"
    :class="[
      `ah-badge--${variant}`,
      `ah-badge--${size}`,
      { 'is-pill': pill, 'font-mono': mono },
    ]"
  >
    <span v-if="$slots.prefix" class="ah-badge-prefix">
      <slot name="prefix" />
    </span>
    <span class="ah-badge-content">
      <slot />
    </span>
  </span>
</template>

<style scoped>
.ah-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  font-weight: 500;
  line-height: 1.25;
  white-space: nowrap;
  max-width: 100%;
}

.ah-badge.is-pill {
  border-radius: var(--radius-pill);
}

.ah-badge--sm {
  padding: 2px 7px;
  font-size: 11px;
}

.ah-badge--md {
  padding: 3px 10px;
  font-size: var(--text-xs);
}

.ah-badge--neutral {
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  border-color: var(--border-subtle);
}

.ah-badge--primary {
  background-color: var(--accent-primary-soft);
  color: var(--accent-primary-hover);
  border-color: color-mix(in srgb, var(--accent-primary) 26%, transparent);
}

.ah-badge--success {
  background-color: var(--status-success-soft);
  color: var(--status-success);
  border-color: color-mix(in srgb, var(--status-success) 26%, transparent);
}

.ah-badge--warning {
  background-color: var(--status-warning-soft);
  color: var(--status-warning);
  border-color: color-mix(in srgb, var(--status-warning) 26%, transparent);
}

.ah-badge--error {
  background-color: var(--status-error-soft);
  color: var(--status-error);
  border-color: color-mix(in srgb, var(--status-error) 26%, transparent);
}

.ah-badge--info {
  background-color: var(--status-running-soft);
  color: var(--status-running);
  border-color: color-mix(in srgb, var(--status-running) 26%, transparent);
}

.ah-badge--intent {
  background-color: var(--domain-intent-soft);
  color: var(--domain-intent);
  border-color: color-mix(in srgb, var(--domain-intent) 24%, transparent);
}

.ah-badge--wiki {
  background-color: var(--domain-wiki-soft);
  color: var(--domain-wiki);
  border-color: color-mix(in srgb, var(--domain-wiki) 24%, transparent);
}

.ah-badge--ocr {
  background-color: var(--domain-ocr-soft);
  color: var(--domain-ocr);
  border-color: color-mix(in srgb, var(--domain-ocr) 24%, transparent);
}

.ah-badge--tool {
  background-color: var(--domain-tool-soft);
  color: var(--domain-tool);
  border-color: color-mix(in srgb, var(--domain-tool) 24%, transparent);
}

.ah-badge--mcp {
  background-color: var(--domain-mcp-soft);
  color: var(--domain-mcp);
  border-color: color-mix(in srgb, var(--domain-mcp) 24%, transparent);
}

.ah-badge--langsmith {
  background-color: var(--domain-langsmith-soft);
  color: var(--domain-langsmith);
  border-color: color-mix(in srgb, var(--domain-langsmith) 24%, transparent);
}

.ah-badge-prefix,
.ah-badge-content {
  display: inline-flex;
  align-items: center;
  min-width: 0;
}
</style>
