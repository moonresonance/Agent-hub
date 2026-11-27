<script setup lang="ts">
import AhIcon, { type IconName } from './AhIcon.vue';

withDefaults(
  defineProps<{
    icon?: IconName;
    title: string;
    description?: string;
    compact?: boolean;
  }>(),
  {
    compact: false,
  },
);
</script>

<template>
  <div class="ah-empty-state" :class="{ 'is-compact': compact }">
    <div v-if="$slots.icon || icon" class="ah-empty-icon">
      <slot name="icon">
        <AhIcon v-if="icon" :name="icon" :size="compact ? 22 : 28" />
      </slot>
    </div>
    <h4 class="ah-empty-title">{{ title }}</h4>
    <p v-if="description" class="ah-empty-desc">{{ description }}</p>
    <div v-if="$slots.default" class="ah-empty-extra">
      <slot />
    </div>
    <div v-if="$slots.actions" class="ah-empty-actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.ah-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: var(--space-2);
  padding: var(--space-8) var(--space-4);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  background-color: var(--bg-surface);
  min-width: 0;
}

.ah-empty-state.is-compact {
  padding: var(--space-4) var(--space-3);
}

.ah-empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  margin-bottom: var(--space-1);
}

.ah-empty-state.is-compact .ah-empty-icon {
  width: 34px;
  height: 34px;
}

.ah-empty-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
}

.ah-empty-state.is-compact .ah-empty-title {
  font-size: var(--text-sm);
}

.ah-empty-desc {
  max-width: 460px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ah-empty-extra,
.ah-empty-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
</style>
