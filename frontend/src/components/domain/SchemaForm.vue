<script lang="ts">
export interface JsonSchemaProperty {
  type?: string | string[];
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  format?: string;
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  items?: Record<string, unknown>;
  properties?: Record<string, JsonSchemaProperty>;
  anyOf?: JsonSchemaProperty[];
  oneOf?: JsonSchemaProperty[];
  $ref?: string;
}
</script>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { t } from '@/i18n';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';

const props = withDefaults(
  defineProps<{
    schema: Record<string, unknown>;
    modelValue: Record<string, unknown>;
    disabled?: boolean;
    showValidation?: boolean;
    idPrefix?: string;
  }>(),
  {
    disabled: false,
    showValidation: false,
    idPrefix: 'schema',
  },
);

const emit = defineEmits<{
  'update:modelValue': [value: Record<string, unknown>];
  'validation-change': [valid: boolean, errors: Record<string, string>];
}>();

type FieldKind = 'string' | 'number' | 'integer' | 'boolean' | 'enum' | 'array' | 'object';

interface NormalizedField {
  key: string;
  label: string;
  description?: string;
  kind: FieldKind;
  required: boolean;
  nullable: boolean;
  defaultValue: unknown;
  enumValues?: unknown[];
  enumOptions?: SelectOption[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
}

const touched = ref<Record<string, boolean>>({});
const forceShowValidation = ref(false);
const jsonBuffers = ref<Record<string, string>>({});
const jsonParseErrors = ref<Record<string, string>>({});
const fieldParseErrors = ref<Record<string, string>>({});

function cloneValue<T>(value: T): T {
  if (value === null || value === undefined || typeof value !== 'object') {
    return value;
  }
  return JSON.parse(JSON.stringify(value)) as T;
}

function resolveProperty(
  rawProp: JsonSchemaProperty,
  defs: Record<string, JsonSchemaProperty>,
  depth = 0,
): { resolved: JsonSchemaProperty; nullable: boolean } {
  if (depth > 6) {
    return { resolved: rawProp, nullable: false };
  }

  let current: JsonSchemaProperty = { ...rawProp };
  let nullable = false;

  if (typeof current.$ref === 'string') {
    const refName = current.$ref
      .replace(/^#\/\$defs\//, '')
      .replace(/^#\/definitions\//, '');
    const target = defs[refName];
    if (target) {
      const targetRes = resolveProperty(target, defs, depth + 1);
      nullable = nullable || targetRes.nullable;
      current = {
        ...targetRes.resolved,
        ...current,
        $ref: undefined,
      };
    }
  }

  const unionBranches = current.anyOf ?? current.oneOf;
  if (Array.isArray(unionBranches) && unionBranches.length > 0) {
    nullable = nullable || unionBranches.some((b) => b.type === 'null');
    const primary = unionBranches.find((b) => b.type !== 'null');
    if (primary) {
      const branchRes = resolveProperty(primary, defs, depth + 1);
      nullable = nullable || branchRes.nullable;
      current = {
        ...branchRes.resolved,
        ...current,
        type: current.type ?? branchRes.resolved.type,
        enum: current.enum ?? branchRes.resolved.enum,
        minimum: current.minimum ?? branchRes.resolved.minimum,
        maximum: current.maximum ?? branchRes.resolved.maximum,
        minLength: current.minLength ?? branchRes.resolved.minLength,
        maxLength: current.maxLength ?? branchRes.resolved.maxLength,
        items: current.items ?? branchRes.resolved.items,
        properties: current.properties ?? branchRes.resolved.properties,
      };
    }
  }

  if (Array.isArray(current.type)) {
    nullable = nullable || current.type.includes('null');
    const primaryType = current.type.find((t) => t !== 'null') ?? 'string';
    current = { ...current, type: primaryType };
  }

  return { resolved: current, nullable };
}

function detectKind(prop: JsonSchemaProperty): FieldKind {
  if (Array.isArray(prop.enum) && prop.enum.length > 0) return 'enum';
  if (prop.type === 'boolean') return 'boolean';
  if (prop.type === 'integer') return 'integer';
  if (prop.type === 'number') return 'number';
  if (prop.type === 'array') return 'array';
  if (prop.type === 'object') return 'object';
  return 'string';
}

const fields = computed<NormalizedField[]>(() => {
  const schemaObj = props.schema ?? {};
  const properties = (schemaObj.properties ?? {}) as Record<string, JsonSchemaProperty>;
  const defs = ((schemaObj.$defs ?? schemaObj.definitions ?? {}) as Record<
    string,
    JsonSchemaProperty
  >);
  const requiredSet = new Set(
    Array.isArray(schemaObj.required)
      ? schemaObj.required.filter((item): item is string => typeof item === 'string')
      : [],
  );

  return Object.entries(properties).map(([key, rawProp]) => {
    const { resolved, nullable } = resolveProperty(rawProp ?? {}, defs);
    const kind = detectKind(resolved);
    const enumValues = Array.isArray(resolved.enum) ? resolved.enum : undefined;
    const enumOptions: SelectOption[] | undefined = enumValues?.map((v, idx) => ({
      value: String(idx),
      label: String(v),
    }));

    return {
      key,
      label: resolved.title || key,
      description: resolved.description,
      kind,
      required: requiredSet.has(key),
      nullable,
      defaultValue: resolved.default,
      enumValues,
      enumOptions,
      minimum: resolved.minimum,
      maximum: resolved.maximum,
      minLength: resolved.minLength,
      maxLength: resolved.maxLength,
    };
  });
});

// Seed schema defaults without mutating props.modelValue
watch(
  () => props.schema,
  () => {
    const next: Record<string, unknown> = { ...(props.modelValue ?? {}) };
    let changed = false;
    for (const field of fields.value) {
      if (field.defaultValue !== undefined && next[field.key] === undefined) {
        next[field.key] = cloneValue(field.defaultValue);
        changed = true;
      }
    }
    if (changed) {
      emit('update:modelValue', next);
    }
  },
  { immediate: true, deep: true },
);

// Sync JSON buffers for array/object fields from modelValue when not dirty with parse error
watch(
  () => [props.modelValue, fields.value] as const,
  ([newModel], oldPair) => {
    const oldModel = oldPair?.[0];
    for (const field of fields.value) {
      if (field.kind !== 'array' && field.kind !== 'object') continue;
      const val = newModel?.[field.key];
      const oldVal = oldModel?.[field.key];

      if (val === undefined || val === null) {
        const hadDefinedValue = oldVal !== undefined && oldVal !== null;
        if (hadDefinedValue && jsonParseErrors.value[field.key]) {
          const errCopy = { ...jsonParseErrors.value };
          delete errCopy[field.key];
          jsonParseErrors.value = errCopy;
        }
        if (!jsonParseErrors.value[field.key]) {
          const currentRaw = jsonBuffers.value[field.key];
          if (currentRaw === undefined || currentRaw.trim() !== '') {
            jsonBuffers.value = { ...jsonBuffers.value, [field.key]: '' };
          }
        }
        continue;
      }

      if (jsonParseErrors.value[field.key]) continue;
      const nextSerialized = JSON.stringify(val, null, 2);
      const currentRaw = jsonBuffers.value[field.key];
      let sameValue = false;
      if (currentRaw && currentRaw.trim()) {
        try {
          sameValue = JSON.stringify(JSON.parse(currentRaw)) === JSON.stringify(val);
        } catch {
          sameValue = false;
        }
      }
      if (!sameValue && currentRaw !== nextSerialized) {
        jsonBuffers.value = { ...jsonBuffers.value, [field.key]: nextSerialized };
      }
    }
  },
  { immediate: true, deep: true },
);

const errors = computed<Record<string, string>>(() => {
  const errs: Record<string, string> = {};
  const data = props.modelValue ?? {};

  for (const field of fields.value) {
    const key = field.key;
    if (jsonParseErrors.value[key]) {
      errs[key] = jsonParseErrors.value[key];
      continue;
    }
    if (fieldParseErrors.value[key]) {
      errs[key] = fieldParseErrors.value[key];
      continue;
    }

    const val = data[key];
    if (field.required) {
      if (val === undefined || val === null) {
        errs[key] = t('schema.required', { label: field.label });
        continue;
      }
      if (field.kind === 'string' && typeof val === 'string' && val.trim() === '') {
        errs[key] = t('schema.required', { label: field.label });
        continue;
      }
    }

    if (val !== undefined && val !== null) {
      if (field.kind === 'integer' && (typeof val !== 'number' || !Number.isInteger(val))) {
        errs[key] = t('schema.mustBeInt');
        continue;
      }
      if (
        (field.kind === 'number' || field.kind === 'integer') &&
        typeof val === 'number'
      ) {
        if (field.minimum !== undefined && val < field.minimum) {
          errs[key] = t('schema.mustBeGte', { min: field.minimum });
          continue;
        }
        if (field.maximum !== undefined && val > field.maximum) {
          errs[key] = t('schema.mustBeLte', { max: field.maximum });
          continue;
        }
      }
      if (field.kind === 'string' && typeof val === 'string') {
        if (field.minLength !== undefined && val.length < field.minLength) {
          errs[key] = t('schema.minLength', { min: field.minLength });
          continue;
        }
        if (field.maxLength !== undefined && val.length > field.maxLength) {
          errs[key] = t('schema.maxLength', { max: field.maxLength });
          continue;
        }
      }
    }
  }

  return errs;
});

function shouldShowError(key: string): boolean {
  return Boolean(
    errors.value[key] &&
      (touched.value[key] ||
        forceShowValidation.value ||
        props.showValidation ||
        jsonParseErrors.value[key] ||
        fieldParseErrors.value[key]),
  );
}

function markTouched(key: string): void {
  if (!touched.value[key]) {
    touched.value = { ...touched.value, [key]: true };
  }
}

function updateField(key: string, value: unknown): void {
  markTouched(key);
  const next: Record<string, unknown> = { ...(props.modelValue ?? {}) };
  if (value === undefined) {
    delete next[key];
  } else {
    next[key] = value;
  }
  emit('update:modelValue', next);
}

function clearFieldParseError(key: string): void {
  if (fieldParseErrors.value[key]) {
    const copy = { ...fieldParseErrors.value };
    delete copy[key];
    fieldParseErrors.value = copy;
  }
}

function handleStringUpdate(field: NormalizedField, val: string): void {
  clearFieldParseError(field.key);
  updateField(field.key, val);
}

function handleNumericUpdate(field: NormalizedField, raw: string): void {
  markTouched(field.key);
  const trimmed = raw.trim();
  if (trimmed === '') {
    clearFieldParseError(field.key);
    updateField(field.key, field.nullable ? null : undefined);
    return;
  }

  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    fieldParseErrors.value = {
      ...fieldParseErrors.value,
      [field.key]: t('schema.mustBeValidNumber'),
    };
    return;
  }

  if (field.kind === 'integer' && !Number.isInteger(parsed)) {
    fieldParseErrors.value = {
      ...fieldParseErrors.value,
      [field.key]: t('schema.mustBeInt'),
    };
    return;
  }

  clearFieldParseError(field.key);
  updateField(field.key, parsed);
}

function getNumericDisplay(key: string): string {
  const val = props.modelValue?.[key];
  if (val === undefined || val === null) return '';
  return String(val);
}

function getEnumIndex(field: NormalizedField): string {
  const current = props.modelValue?.[field.key];
  if (!field.enumValues) return '';
  const idx = field.enumValues.findIndex((item) => item === current);
  return idx >= 0 ? String(idx) : '';
}

function handleEnumUpdate(field: NormalizedField, idxStr: string): void {
  if (!field.enumValues) return;
  if (idxStr.trim() === '') {
    updateField(field.key, field.nullable ? null : undefined);
    return;
  }
  const idx = Number(idxStr);
  if (Number.isInteger(idx) && idx >= 0 && idx < field.enumValues.length) {
    updateField(field.key, field.enumValues[idx]);
  }
}

function handleJsonInput(field: NormalizedField, raw: string): void {
  markTouched(field.key);
  jsonBuffers.value = { ...jsonBuffers.value, [field.key]: raw };

  if (!raw.trim()) {
    const errCopy = { ...jsonParseErrors.value };
    delete errCopy[field.key];
    jsonParseErrors.value = errCopy;
    updateField(field.key, field.nullable ? null : undefined);
    return;
  }

  try {
    const parsed = JSON.parse(raw) as unknown;
    if (field.kind === 'array' && !Array.isArray(parsed)) {
      jsonParseErrors.value = {
        ...jsonParseErrors.value,
        [field.key]: t('schema.mustBeJsonArray'),
      };
      return;
    }
    if (
      field.kind === 'object' &&
      (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed))
    ) {
      jsonParseErrors.value = {
        ...jsonParseErrors.value,
        [field.key]: t('schema.mustBeJsonObject'),
      };
      return;
    }
    const errCopy = { ...jsonParseErrors.value };
    delete errCopy[field.key];
    jsonParseErrors.value = errCopy;
    updateField(field.key, parsed);
  } catch (err) {
    jsonParseErrors.value = {
      ...jsonParseErrors.value,
      [field.key]: err instanceof Error ? err.message : t('schema.invalidJson'),
    };
  }
}

function validate(): boolean {
  forceShowValidation.value = true;
  const valid = Object.keys(errors.value).length === 0;
  emit('validation-change', valid, errors.value);
  return valid;
}

function resetValidation(): void {
  forceShowValidation.value = false;
  touched.value = {};
  fieldParseErrors.value = {};
  jsonParseErrors.value = {};
  emit('validation-change', true, {});
}

defineExpose({
  validate,
  resetValidation,
});
</script>

<template>
  <div class="schema-form" data-testid="schema-form">
    <AhEmptyState
      v-if="fields.length === 0"
      data-testid="schema-form-empty"
      icon="code"
      :title="t('schema.noParamsTitle')"
      :description="t('schema.noParamsDesc')"
      compact
    />

    <div v-else class="schema-form-fields">
      <div
        v-for="field in fields"
        :key="field.key"
        class="schema-field-row"
        :data-testid="`schema-field-${field.key}`"
      >
        <AhSelect
          v-if="field.kind === 'enum'"
          :id="`${idPrefix}-${field.key}`"
          :model-value="getEnumIndex(field)"
          :options="field.enumOptions"
          :label="field.label"
          :placeholder="t('schema.selectOption')"
          :disabled="disabled"
          :required="field.required"
          :hint="field.description"
          :data-testid="`schema-input-${field.key}`"
          @update:model-value="handleEnumUpdate(field, $event)"
        />

        <AhSwitch
          v-else-if="field.kind === 'boolean'"
          :id="`${idPrefix}-${field.key}`"
          :model-value="Boolean(modelValue?.[field.key])"
          :label="field.label"
          :description="field.description"
          :disabled="disabled"
          :data-testid="`schema-input-${field.key}`"
          @update:model-value="updateField(field.key, $event)"
        />

        <AhInput
          v-else-if="field.kind === 'number' || field.kind === 'integer'"
          :id="`${idPrefix}-${field.key}`"
          type="number"
          :step="field.kind === 'integer' ? '1' : 'any'"
          :model-value="getNumericDisplay(field.key)"
          :label="field.label"
          :disabled="disabled"
          :required="field.required"
          :hint="field.description"
          mono
          :data-testid="`schema-input-${field.key}`"
          @update:model-value="handleNumericUpdate(field, $event)"
          @blur="markTouched(field.key)"
        />

        <AhTextarea
          v-else-if="field.kind === 'array' || field.kind === 'object'"
          :id="`${idPrefix}-${field.key}`"
          :model-value="jsonBuffers[field.key] ?? ''"
          :label="t('schema.jsonFieldLabel', { label: field.label, kind: field.kind })"
          :placeholder="field.kind === 'array' ? '[]' : '{}'"
          :rows="3"
          :disabled="disabled"
          :required="field.required"
          :hint="field.description"
          mono
          :data-testid="`schema-input-${field.key}`"
          @update:model-value="handleJsonInput(field, $event)"
        />

        <AhInput
          v-else
          :id="`${idPrefix}-${field.key}`"
          type="text"
          :model-value="typeof modelValue?.[field.key] === 'string' ? (modelValue[field.key] as string) : ''"
          :label="field.label"
          :disabled="disabled"
          :required="field.required"
          :hint="field.description"
          :data-testid="`schema-input-${field.key}`"
          @update:model-value="handleStringUpdate(field, $event)"
          @blur="markTouched(field.key)"
        />

        <p
          v-if="shouldShowError(field.key)"
          class="schema-field-error"
          :data-testid="`schema-error-${field.key}`"
        >
          {{ errors[field.key] }}
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.schema-form {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.schema-form-fields {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.schema-field-row {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.schema-field-error {
  font-size: var(--text-xs);
  color: var(--status-error);
}
</style>
