<script setup lang="ts">
import { computed, useAttrs, useId, type StyleValue } from 'vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(
  defineProps<{
    modelValue: boolean;
    label?: string;
    description?: string;
    disabled?: boolean;
    id?: string;
  }>(),
  {
    disabled: false,
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: boolean];
}>();

const attrs = useAttrs();
const generatedLabelId = useId();
const labelElementId = computed(() => (props.id ? `${props.id}-label` : generatedLabelId));

const computedAriaLabelledby = computed(() => {
  if (attrs['aria-labelledby']) return String(attrs['aria-labelledby']);
  if (props.label && !attrs['aria-label']) return labelElementId.value;
  return undefined;
});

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

function toggle(): void {
  if (props.disabled) return;
  emit('update:modelValue', !props.modelValue);
}
</script>

<template>
  <div class="ah-switch-field" :class="{ 'is-disabled': disabled }" v-bind="rootAttrs">
    <button
      v-bind="controlAttrs"
      :id="id"
      type="button"
      role="switch"
      class="ah-switch-track"
      :class="{ 'is-checked': modelValue }"
      :aria-checked="modelValue ? 'true' : 'false'"
      :aria-labelledby="computedAriaLabelledby"
      :disabled="disabled"
      @click="toggle"
    >
      <span class="ah-switch-thumb" />
    </button>

    <div v-if="label || description" class="ah-switch-copy" @click="toggle">
      <span v-if="label" :id="labelElementId" class="ah-switch-label">{{ label }}</span>
      <span v-if="description" class="ah-switch-desc">{{ description }}</span>
    </div>
  </div>
</template>

<style scoped>
.ah-switch-field {
  display: inline-flex;
  align-items: flex-start;
  gap: var(--space-3);
  min-width: 0;
}

.ah-switch-field.is-disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ah-switch-track {
  position: relative;
  display: inline-flex;
  align-items: center;
  width: 38px;
  height: 22px;
  padding: 2px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-default);
  background-color: var(--bg-inset);
  flex-shrink: 0;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.ah-switch-track.is-checked {
  background-color: var(--accent-primary);
  border-color: var(--accent-primary);
}

.ah-switch-track:disabled {
  cursor: not-allowed;
}

.ah-switch-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background-color: var(--text-primary);
  transition: transform 0.15s ease;
}

.ah-switch-track.is-checked .ah-switch-thumb {
  transform: translateX(16px);
  background-color: #ffffff;
}

.ah-switch-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  cursor: pointer;
}

.ah-switch-field.is-disabled .ah-switch-copy {
  cursor: not-allowed;
}

.ah-switch-label {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
}

.ah-switch-desc {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}
</style>
