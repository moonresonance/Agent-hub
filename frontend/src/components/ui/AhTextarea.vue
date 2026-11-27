<script setup lang="ts">
import { computed, useAttrs, useId, type StyleValue } from 'vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(
  defineProps<{
    modelValue: string | null | undefined;
    label?: string;
    placeholder?: string;
    rows?: number;
    disabled?: boolean;
    readonly?: boolean;
    error?: string;
    hint?: string;
    mono?: boolean;
    resize?: 'none' | 'vertical' | 'both';
    required?: boolean;
    id?: string;
  }>(),
  {
    rows: 3,
    disabled: false,
    readonly: false,
    mono: false,
    resize: 'vertical',
    required: false,
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: string];
  keydown: [event: KeyboardEvent];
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

function handleInput(event: Event): void {
  const target = event.target as HTMLTextAreaElement;
  emit('update:modelValue', target.value);
}
</script>

<template>
  <div class="ah-field" v-bind="rootAttrs">
    <label v-if="label" :for="controlId" class="ah-field-label">
      <span>{{ label }}</span>
      <span v-if="required" class="ah-field-required" aria-hidden="true">*</span>
    </label>

    <textarea
      v-bind="controlAttrs"
      :id="controlId"
      :rows="rows"
      :value="modelValue ?? ''"
      :placeholder="placeholder"
      :disabled="disabled"
      :readonly="readonly"
      :required="required"
      :aria-invalid="error ? 'true' : undefined"
      class="ah-textarea-control"
      :class="{ 'has-error': Boolean(error), 'font-mono': mono }"
      :style="{ resize }"
      @input="handleInput"
      @keydown="emit('keydown', $event)"
    />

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

.ah-textarea-control {
  width: 100%;
  min-width: 0;
  padding: 8px 11px;
  background-color: var(--bg-inset);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--text-primary);
  font-size: var(--text-sm);
  line-height: 1.55;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.ah-textarea-control:hover:not(:disabled) {
  border-color: var(--border-strong);
}

.ah-textarea-control::placeholder {
  color: var(--text-muted);
}

.ah-textarea-control:focus {
  outline: none;
  border-color: var(--border-focus);
  box-shadow: var(--focus-ring);
}

.ah-textarea-control.has-error {
  border-color: var(--status-error);
}

.ah-textarea-control:disabled {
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
