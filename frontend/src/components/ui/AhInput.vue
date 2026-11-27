<script setup lang="ts">
import { computed, useAttrs, useId, type StyleValue } from 'vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(
  defineProps<{
    modelValue: string | number | null | undefined;
    label?: string;
    type?: string;
    placeholder?: string;
    disabled?: boolean;
    readonly?: boolean;
    error?: string;
    hint?: string;
    mono?: boolean;
    required?: boolean;
    id?: string;
  }>(),
  {
    type: 'text',
    disabled: false,
    readonly: false,
    mono: false,
    required: false,
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: string];
  blur: [event: FocusEvent];
  focus: [event: FocusEvent];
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
  const target = event.target as HTMLInputElement;
  emit('update:modelValue', target.value);
}
</script>

<template>
  <div class="ah-field" v-bind="rootAttrs">
    <label v-if="label" :for="controlId" class="ah-field-label">
      <span>{{ label }}</span>
      <span v-if="required" class="ah-field-required" aria-hidden="true">*</span>
    </label>

    <div
      class="ah-input-wrap"
      :class="{ 'has-error': Boolean(error), 'is-disabled': disabled }"
    >
      <span v-if="$slots.prefix" class="ah-input-affix">
        <slot name="prefix" />
      </span>

      <input
        v-bind="controlAttrs"
        :id="controlId"
        :type="type"
        :value="modelValue ?? ''"
        :placeholder="placeholder"
        :disabled="disabled"
        :readonly="readonly"
        :required="required"
        :aria-invalid="error ? 'true' : undefined"
        class="ah-input-control"
        :class="{ 'font-mono': mono }"
        @input="handleInput"
        @blur="emit('blur', $event)"
        @focus="emit('focus', $event)"
      />

      <span v-if="$slots.suffix" class="ah-input-affix">
        <slot name="suffix" />
      </span>
    </div>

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

.ah-input-wrap {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  background-color: var(--bg-inset);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  padding: 0 11px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background-color 0.15s ease;
}

.ah-input-wrap:hover:not(.is-disabled) {
  border-color: var(--border-strong);
}

.ah-input-wrap:focus-within {
  border-color: var(--border-focus);
  box-shadow: var(--focus-ring);
}

.ah-input-wrap.has-error {
  border-color: var(--status-error);
}

.ah-input-wrap.is-disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.ah-input-control {
  width: 100%;
  min-width: 0;
  height: 34px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-sm);
  outline: none;
}

.ah-input-control::placeholder {
  color: var(--text-muted);
}

.ah-input-control:disabled {
  cursor: not-allowed;
}

.ah-input-affix {
  display: inline-flex;
  align-items: center;
  color: var(--text-muted);
  flex-shrink: 0;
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
