import { defineStore } from 'pinia';
import { ref } from 'vue';

export type ToastType = 'success' | 'error' | 'warning' | 'info';

export interface ToastItem {
  id: string;
  type: ToastType;
  title?: string;
  message: string;
  durationMs: number;
}

export interface PushToastInput {
  type: ToastType;
  message: string;
  title?: string;
  durationMs?: number;
}

let nextToastSeq = 0;

export const useNotificationStore = defineStore('notifications', () => {
  const toasts = ref<ToastItem[]>([]);
  const timers = new Map<string, ReturnType<typeof setTimeout>>();

  function clearTimer(id: string): void {
    const timer = timers.get(id);
    if (timer !== undefined) {
      clearTimeout(timer);
      timers.delete(id);
    }
  }

  function dismiss(id: string): void {
    clearTimer(id);
    toasts.value = toasts.value.filter((item) => item.id !== id);
  }

  function push(input: PushToastInput): string {
    const id = `toast-${++nextToastSeq}-${Date.now()}`;
    const defaultDuration = input.type === 'error' ? 6500 : 4500;
    const durationMs = input.durationMs ?? defaultDuration;

    const item: ToastItem = {
      id,
      type: input.type,
      title: input.title,
      message: input.message,
      durationMs,
    };

    toasts.value = [...toasts.value, item];

    if (durationMs > 0) {
      const timer = setTimeout(() => {
        dismiss(id);
      }, durationMs);
      timers.set(id, timer);
    }

    return id;
  }

  function success(message: string, title?: string, durationMs?: number): string {
    return push({ type: 'success', message, title, durationMs });
  }

  function error(message: string, title?: string, durationMs?: number): string {
    return push({ type: 'error', message, title, durationMs });
  }

  function warning(message: string, title?: string, durationMs?: number): string {
    return push({ type: 'warning', message, title, durationMs });
  }

  function info(message: string, title?: string, durationMs?: number): string {
    return push({ type: 'info', message, title, durationMs });
  }

  function clear(): void {
    for (const id of timers.keys()) {
      clearTimer(id);
    }
    toasts.value = [];
  }

  return {
    toasts,
    push,
    success,
    error,
    warning,
    info,
    dismiss,
    clear,
  };
});
