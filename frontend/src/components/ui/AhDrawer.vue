<script setup lang="ts">
import { onBeforeUnmount, useAttrs, watch } from 'vue';
import { t } from '@/i18n';
import AhIcon from './AhIcon.vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(
  defineProps<{
    open: boolean;
    title?: string;
    side?: 'right' | 'left';
    width?: string;
    mode?: 'overlay' | 'inline';
    closeOnBackdrop?: boolean;
    closeOnEscape?: boolean;
  }>(),
  {
    side: 'right',
    width: '360px',
    mode: 'overlay',
    closeOnBackdrop: true,
    closeOnEscape: true,
  },
);

const emit = defineEmits<{
  close: [];
  'update:open': [value: boolean];
}>();

const attrs = useAttrs();

function closeDrawer(): void {
  emit('update:open', false);
  emit('close');
}

function handleBackdropClick(): void {
  if (props.closeOnBackdrop) {
    closeDrawer();
  }
}

function handleKeydown(event: KeyboardEvent): void {
  if (props.open && props.closeOnEscape && event.key === 'Escape') {
    closeDrawer();
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (typeof window === 'undefined') return;
    if (isOpen) {
      window.addEventListener('keydown', handleKeydown);
    } else {
      window.removeEventListener('keydown', handleKeydown);
    }
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleKeydown);
  }
});
</script>

<template>
  <Teleport v-if="mode === 'overlay'" to="body">
    <div
      v-if="open"
      class="ah-drawer-backdrop"
      @click.self="handleBackdropClick"
    >
      <aside
        v-bind="attrs"
        class="ah-drawer-panel ah-drawer-panel--overlay"
        :class="`ah-drawer-panel--${side}`"
        :style="{ '--ah-drawer-width': width }"
        role="dialog"
        aria-modal="true"
        :aria-label="title || t('ui.drawer.defaultTitle')"
      >
        <header v-if="title || $slots.header" class="ah-drawer-header">
          <div class="ah-drawer-title-wrap">
            <slot name="header">
              <h3 class="ah-drawer-title">{{ title }}</h3>
            </slot>
          </div>
          <button
            type="button"
            class="ah-drawer-close"
            :aria-label="t('ui.drawer.closeAria')"
            @click="closeDrawer"
          >
            <AhIcon name="close" :size="16" />
          </button>
        </header>

        <div class="ah-drawer-body">
          <slot />
        </div>

        <footer v-if="$slots.footer" class="ah-drawer-footer">
          <slot name="footer" />
        </footer>
      </aside>
    </div>
  </Teleport>

  <aside
    v-else-if="open"
    v-bind="attrs"
    class="ah-drawer-panel ah-drawer-panel--inline"
    :class="`ah-drawer-panel--${side}`"
    :style="{ '--ah-drawer-width': width }"
  >
    <header v-if="title || $slots.header" class="ah-drawer-header">
      <div class="ah-drawer-title-wrap">
        <slot name="header">
          <h3 class="ah-drawer-title">{{ title }}</h3>
        </slot>
      </div>
      <button
        type="button"
        class="ah-drawer-close"
        :aria-label="t('ui.drawer.closeAria')"
        @click="closeDrawer"
      >
        <AhIcon name="close" :size="16" />
      </button>
    </header>

    <div class="ah-drawer-body">
      <slot />
    </div>

    <footer v-if="$slots.footer" class="ah-drawer-footer">
      <slot name="footer" />
    </footer>
  </aside>
</template>

<style scoped>
.ah-drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  background-color: rgba(0, 0, 0, 0.55);
}

.ah-drawer-panel {
  display: flex;
  flex-direction: column;
  width: min(100vw, var(--ah-drawer-width, 360px));
  max-width: 100%;
  min-width: 0;
  min-height: 0;
  background-color: var(--bg-surface);
  border-color: var(--border-subtle);
}

.ah-drawer-panel--overlay {
  position: fixed;
  top: 0;
  bottom: 0;
  box-shadow: var(--shadow-md);
}

.ah-drawer-panel--overlay.ah-drawer-panel--right {
  right: 0;
  border-left: 1px solid var(--border-subtle);
}

.ah-drawer-panel--overlay.ah-drawer-panel--left {
  left: 0;
  border-right: 1px solid var(--border-subtle);
}

.ah-drawer-panel--inline {
  height: 100%;
  flex-shrink: 0;
}

.ah-drawer-panel--inline.ah-drawer-panel--right {
  border-left: 1px solid var(--border-subtle);
}

.ah-drawer-panel--inline.ah-drawer-panel--left {
  border-right: 1px solid var(--border-subtle);
}

.ah-drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}

.ah-drawer-title-wrap {
  min-width: 0;
  flex: 1;
}

.ah-drawer-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
}

.ah-drawer-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
}

.ah-drawer-close:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.ah-drawer-body {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-4);
}

.ah-drawer-footer {
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
</style>
