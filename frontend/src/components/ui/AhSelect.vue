<script lang="ts">
export interface SelectOption {
  value: string | number;
  label: string;
  disabled?: boolean;
}
</script>

<script setup lang="ts">
import { computed, useAttrs, useId, type StyleValue } from 'vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(
  defineProps<{
    modelValue: string | number | null | undefined;
    options?: SelectOption[];
    label?: string;
    placeholder?: string;
    disabled?: boolean;
    error?: string;
    hint?: string;
    required?: boolean;
    id?: string;
  }>(),
  {
    options: () => [],
    disabled: false,
    required: false,
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: string];
}>();

const attrs = useAttrs();
const generatedId = useId();
const controlId = computed(() => props.id || generatedId);

const rootAttrs = computed(() => ({
  class: attrs.class,
  style: attrs.style as StyleValue | undefined,
}));

const controlAttrs = computed(() => {
  const copy: Record<string, unknown> = { ...attrs };
  delete copy.class;
  delete copy.style;
  return copy;
});

function handleChange(event: Event): void {
  const target = event.target as HTMLSelectElement;
  emit('update:modelValue', target.value);
}
</script>

<template>
  <div class="ah-field" v-bind="rootAttrs">
    <label v-if="label" :for="controlId" class="ah-field-label">
      <span>{{ label }}</span>
      <span v-if="required" class="ah-field-required" aria-hidden="true">*</span>
    </label>

    <select
      v-bind="controlAttrs"
      :id="controlId"
      :value="modelValue ?? ''"
      :disabled="disabled"
      :required="required"
      :aria-invalid="error ? 'true' : undefined"
      class="ah-select-control"
      :class="{ 'has-error': Boolean(error) }"
      @change="handleChange"
    >
      <option v-if="placeholder !== undefined" value="" disabled>
        {{ placeholder }}
      </option>
      <option
        v-for="opt in options"
        :key="String(opt.value)"
        :value="opt.value"
        :disabled="opt.disabled"
      >
        {{ opt.label }}
      </option>
      <slot />
    </select>

    <p v-if="error" class="ah-field-error">{{ error }}</p>
    <p v-else-if="hint" class="ah-field-hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.ah-field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.ah-field-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-secondary);
}

.ah-field-required {
  color: var(--status-error);
}

.ah-select-control {
  width: 100%;
  min-width: 0;
  height: 34px;
  padding: 0 28px 0 11px;
  appearance: none;
  -webkit-appearance: none;
  background-color: var(--bg-inset);
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%238a8f98' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: right 10px center;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--text-primary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background-color 0.15s ease;
}

.ah-select-control:hover:not(:disabled) {
  border-color: var(--border-strong);
}

.ah-select-control option {
  background-color: var(--bg-surface);
  color: var(--text-primary);
}

.ah-select-control:focus {
  outline: none;
  border-color: var(--border-focus);
  box-shadow: var(--focus-ring);
}

.ah-select-control.has-error {
  border-color: var(--status-error);
}

.ah-select-control:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.ah-field-error {
  font-size: var(--text-xs);
  color: var(--status-error);
}

.ah-field-hint {
  font-size: var(--text-xs);
  color: var(--text-muted);
}
</style>
