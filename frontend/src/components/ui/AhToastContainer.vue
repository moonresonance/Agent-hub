<script setup lang="ts">
import { t } from '@/i18n';
import { useNotificationStore, type ToastType } from '@/stores/notifications';
import AhIcon, { type IconName } from './AhIcon.vue';

withDefaults(
  defineProps<{
    position?: 'bottom-right' | 'top-right';
  }>(),
  {
    position: 'bottom-right',
  },
);

const store = useNotificationStore();

function iconFor(type: ToastType): IconName {
  switch (type) {
    case 'success':
      return 'success';
    case 'warning':
      return 'warning';
    case 'error':
      return 'error';
    case 'info':
    default:
      return 'info';
  }
}
</script>

<template>
  <div
    class="ah-toast-container"
    :class="`ah-toast-container--${position}`"
    aria-live="polite"
  >
    <div
      v-for="toast in store.toasts"
      :key="toast.id"
      class="ah-toast"
      :class="`ah-toast--${toast.type}`"
      role="status"
    >
      <span class="ah-toast-icon">
        <AhIcon :name="iconFor(toast.type)" :size="16" />
      </span>

      <div class="ah-toast-body">
        <p v-if="toast.title" class="ah-toast-title">{{ toast.title }}</p>
        <p class="ah-toast-message">{{ toast.message }}</p>
      </div>

      <button
        type="button"
        class="ah-toast-dismiss"
        :aria-label="t('ui.toast.dismissAria')"
        @click="store.dismiss(toast.id)"
      >
        <AhIcon name="close" :size="14" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.ah-toast-container {
  position: fixed;
  right: var(--space-4);
  z-index: 90;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  width: min(360px, calc(100vw - 32px));
  pointer-events: none;
}

.ah-toast-container--bottom-right {
  bottom: var(--space-4);
}

.ah-toast-container--top-right {
  top: calc(var(--topbar-height) + var(--space-3));
}

.ah-toast {
  pointer-events: auto;
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
  border-left-width: 3px;
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-md);
}

.ah-toast--success {
  border-left-color: var(--status-success);
}

.ah-toast--success .ah-toast-icon {
  color: var(--status-success);
}

.ah-toast--warning {
  border-left-color: var(--status-warning);
}

.ah-toast--warning .ah-toast-icon {
  color: var(--status-warning);
}

.ah-toast--error {
  border-left-color: var(--status-error);
}

.ah-toast--error .ah-toast-icon {
  color: var(--status-error);
}

.ah-toast--info {
  border-left-color: var(--status-running);
}

.ah-toast--info .ah-toast-icon {
  color: var(--status-running);
}

.ah-toast-icon {
  display: inline-flex;
  padding-top: 2px;
  flex-shrink: 0;
}

.ah-toast-body {
  flex: 1;
  min-width: 0;
}

.ah-toast-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.ah-toast-message {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}

.ah-toast-dismiss {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  flex-shrink: 0;
}

.ah-toast-dismiss:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}
</style>
