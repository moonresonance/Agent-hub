<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
    size?: 'sm' | 'md' | 'lg';
    type?: 'button' | 'submit' | 'reset';
    loading?: boolean;
    disabled?: boolean;
    block?: boolean;
  }>(),
  {
    variant: 'secondary',
    size: 'md',
    type: 'button',
    loading: false,
    disabled: false,
    block: false,
  },
);

const emit = defineEmits<{
  click: [event: MouseEvent];
}>();

function handleClick(event: MouseEvent): void {
  if (props.disabled || props.loading) {
    event.preventDefault();
    return;
  }
  emit('click', event);
}
</script>

<template>
  <button
    :type="type"
    class="ah-btn"
    :class="[
      `ah-btn--${variant}`,
      `ah-btn--${size}`,
      { 'is-loading': loading, 'is-block': block },
    ]"
    :disabled="disabled || loading"
    :aria-busy="loading ? 'true' : undefined"
    @click="handleClick"
  >
    <span v-if="loading" class="ah-btn-spinner" aria-hidden="true" />
    <span v-else-if="$slots['icon-left']" class="ah-btn-slot">
      <slot name="icon-left" />
    </span>
    <span v-if="$slots.default" class="ah-btn-label">
      <slot />
    </span>
    <span v-if="$slots['icon-right']" class="ah-btn-slot">
      <slot name="icon-right" />
    </span>
  </button>
</template>

<style scoped>
.ah-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  font-weight: 500;
  letter-spacing: -0.006em;
  line-height: 1;
  white-space: nowrap;
  transition:
    background-color 0.16s ease,
    border-color 0.16s ease,
    color 0.16s ease,
    box-shadow 0.16s ease,
    transform 0.1s ease,
    opacity 0.15s ease;
  min-width: 0;
}

.ah-btn:active:not(:disabled) {
  transform: translateY(0.5px);
}

.ah-btn--sm {
  height: 30px;
  padding: 0 10px;
  font-size: var(--text-xs);
}

.ah-btn--md {
  height: 34px;
  padding: 0 13px;
  font-size: var(--text-sm);
}

.ah-btn--lg {
  height: 40px;
  padding: 0 16px;
  font-size: var(--text-base);
}

.ah-btn--primary {
  background-color: var(--accent-primary);
  color: #ffffff;
  border-color: transparent;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.16),
    0 1px 2px rgba(0, 0, 0, 0.18);
}

.ah-btn--primary:hover:not(:disabled) {
  background-color: var(--accent-primary-hover);
}

.ah-btn--secondary {
  background-color: var(--bg-elevated);
  color: var(--text-primary);
  border-color: var(--border-default);
}

.ah-btn--secondary:hover:not(:disabled) {
  background-color: var(--bg-hover);
  border-color: var(--border-strong);
}

.ah-btn--ghost {
  background-color: transparent;
  color: var(--text-secondary);
  border-color: transparent;
}

.ah-btn--ghost:hover:not(:disabled) {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.ah-btn--danger {
  background-color: var(--status-error-soft);
  color: var(--status-error);
  border-color: color-mix(in srgb, var(--status-error) 35%, transparent);
}

.ah-btn--danger:hover:not(:disabled) {
  background-color: var(--status-error);
  border-color: var(--status-error);
  color: #ffffff;
}

.ah-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ah-btn.is-block {
  width: 100%;
}

.ah-btn-slot {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}

.ah-btn-label {
  display: inline-flex;
  align-items: center;
  min-width: 0;
}

.ah-btn-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: ah-spin 0.7s linear infinite;
  flex-shrink: 0;
}

@keyframes ah-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
