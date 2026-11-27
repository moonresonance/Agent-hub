<script setup lang="ts">
withDefaults(
  defineProps<{
    title?: string;
    subtitle?: string;
    padding?: 'none' | 'sm' | 'md' | 'lg';
    elevated?: boolean;
    interactive?: boolean;
  }>(),
  {
    padding: 'md',
    elevated: false,
    interactive: false,
  },
);
</script>

<template>
  <section
    class="ah-card"
    :class="[
      `ah-card--pad-${padding}`,
      { 'is-elevated': elevated, 'is-interactive': interactive },
    ]"
  >
    <header
      v-if="title || subtitle || $slots.header || $slots.actions"
      class="ah-card-header"
    >
      <div class="ah-card-heading">
        <slot name="header">
          <h3 v-if="title" class="ah-card-title">{{ title }}</h3>
          <p v-if="subtitle" class="ah-card-subtitle">{{ subtitle }}</p>
        </slot>
      </div>
      <div v-if="$slots.actions" class="ah-card-actions">
        <slot name="actions" />
      </div>
    </header>

    <div class="ah-card-body">
      <slot />
    </div>

    <footer v-if="$slots.footer" class="ah-card-footer">
      <slot name="footer" />
    </footer>
  </section>
</template>

<style scoped>
.ah-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-sm);
}

.ah-card.is-elevated {
  background-color: var(--bg-elevated);
  border-color: var(--border-default);
}

.ah-card.is-interactive {
  transition: border-color 0.16s ease, background-color 0.16s ease, box-shadow 0.16s ease;
}

.ah-card.is-interactive:hover {
  border-color: var(--border-strong);
}

.ah-card-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}

.ah-card-heading {
  min-width: 0;
  flex: 1 1 140px;
}

.ah-card-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  letter-spacing: -0.012em;
  color: var(--text-primary);
}

.ah-card-subtitle {
  margin-top: var(--space-1);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ah-card-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 1;
  min-width: 0;
  max-width: 100%;
}

.ah-card-body {
  min-width: 0;
  flex: 1;
}

.ah-card-footer {
  border-top: 1px solid var(--border-subtle);
}

.ah-card--pad-none .ah-card-header,
.ah-card--pad-none .ah-card-footer {
  padding: var(--space-3) var(--space-4);
}

.ah-card--pad-none .ah-card-body {
  padding: 0;
}

.ah-card--pad-sm .ah-card-header,
.ah-card--pad-sm .ah-card-body,
.ah-card--pad-sm .ah-card-footer {
  padding: var(--space-3);
}

.ah-card--pad-md .ah-card-header,
.ah-card--pad-md .ah-card-body,
.ah-card--pad-md .ah-card-footer {
  padding: var(--space-4);
}

.ah-card--pad-lg .ah-card-header,
.ah-card--pad-lg .ah-card-body,
.ah-card--pad-lg .ah-card-footer {
  padding: var(--space-6);
}
</style>
