<script setup lang="ts">
import { onBeforeUnmount, useAttrs, watch } from 'vue';
import { t } from '@/i18n';
import AhIcon from './AhIcon.vue';

defineOptions({ inheritAttrs: false });

const props = withDefaults(
  defineProps<{
    open: boolean;
    title?: string;
    subtitle?: string;
    size?: 'sm' | 'md' | 'lg' | 'xl';
    closeOnBackdrop?: boolean;
    closeOnEscape?: boolean;
  }>(),
  {
    size: 'md',
    closeOnBackdrop: true,
    closeOnEscape: true,
  },
);

const emit = defineEmits<{
  close: [];
  'update:open': [value: boolean];
}>();

const attrs = useAttrs();

function closeModal(): void {
  emit('update:open', false);
  emit('close');
}

function handleBackdropClick(event: MouseEvent): void {
  if (props.closeOnBackdrop && event.target === event.currentTarget) {
    closeModal();
  }
}

function handleKeydown(event: KeyboardEvent): void {
  if (props.open && props.closeOnEscape && event.key === 'Escape') {
    closeModal();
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
  <Teleport to="body">
    <div
      v-if="open"
      class="ah-modal-backdrop"
      @click="handleBackdropClick"
    >
      <div
        v-bind="attrs"
        class="ah-modal"
        :class="`ah-modal--${size}`"
        role="dialog"
        aria-modal="true"
        :aria-label="title || t('ui.modal.defaultTitle')"
      >
        <header v-if="title || subtitle || $slots.header" class="ah-modal-header">
          <div class="ah-modal-heading">
            <slot name="header">
              <h3 v-if="title" class="ah-modal-title">{{ title }}</h3>
              <p v-if="subtitle" class="ah-modal-subtitle">{{ subtitle }}</p>
            </slot>
          </div>
          <button
            type="button"
            class="ah-modal-close"
            :aria-label="t('ui.modal.closeAria')"
            @click="closeModal"
          >
            <AhIcon name="close" :size="16" />
          </button>
        </header>

        <div class="ah-modal-body">
          <slot />
        </div>

        <footer v-if="$slots.footer" class="ah-modal-footer">
          <slot name="footer" />
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.ah-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-4);
  background-color: rgba(0, 0, 0, 0.6);
}

.ah-modal {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-height: calc(100dvh - 32px);
  min-width: 0;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  overflow: hidden;
}

.ah-modal--sm {
  max-width: 400px;
}

.ah-modal--md {
  max-width: 560px;
}

.ah-modal--lg {
  max-width: 760px;
}

.ah-modal--xl {
  max-width: 960px;
}

.ah-modal-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}

.ah-modal-heading {
  min-width: 0;
  flex: 1;
}

.ah-modal-title {
  margin: 0;
  font-size: var(--text-lg);
  font-weight: 600;
  color: var(--text-primary);
}

.ah-modal-subtitle {
  margin-top: var(--space-1);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ah-modal-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  flex-shrink: 0;
}

.ah-modal-close:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.ah-modal-body {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: var(--space-4);
}

.ah-modal-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
}
</style>
