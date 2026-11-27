<script lang="ts">
export type StatusDotState =
  | 'ok'
  | 'success'
  | 'running'
  | 'warning'
  | 'degraded'
  | 'error'
  | 'offline'
  | 'idle'
  | 'local_only'
  | 'synced';
</script>

<script setup lang="ts">
import { computed } from 'vue';

const props = withDefaults(
  defineProps<{
    status: StatusDotState;
    label?: string;
    pulse?: boolean;
    size?: 'sm' | 'md';
  }>(),
  {
    pulse: false,
    size: 'sm',
  },
);

const toneClass = computed(() => {
  switch (props.status) {
    case 'ok':
    case 'success':
    case 'synced':
      return 'is-success';
    case 'running':
      return 'is-running';
    case 'warning':
    case 'degraded':
      return 'is-warning';
    case 'error':
    case 'offline':
      return 'is-error';
    case 'local_only':
      return 'is-local';
    case 'idle':
    default:
      return 'is-idle';
  }
});

const shouldPulse = computed(() => props.pulse || props.status === 'running');
</script>

<template>
  <span class="ah-status-dot-wrap" :class="`ah-status-dot-wrap--${size}`">
    <span
      class="ah-status-dot"
      :class="[toneClass, { 'is-pulsing': shouldPulse }]"
      aria-hidden="true"
    />
    <span v-if="label" class="ah-status-dot-label">{{ label }}</span>
  </span>
</template>

<style scoped>
.ah-status-dot-wrap {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.ah-status-dot {
  display: inline-block;
  border-radius: 50%;
  flex-shrink: 0;
}

.ah-status-dot-wrap--sm .ah-status-dot {
  width: 8px;
  height: 8px;
}

.ah-status-dot-wrap--md .ah-status-dot {
  width: 10px;
  height: 10px;
}

.ah-status-dot.is-success {
  background-color: var(--status-success);
}

.ah-status-dot.is-running {
  background-color: var(--status-running);
}

.ah-status-dot.is-warning {
  background-color: var(--status-warning);
}

.ah-status-dot.is-error {
  background-color: var(--status-error);
}

.ah-status-dot.is-local {
  background-color: var(--accent-primary);
}

.ah-status-dot.is-idle {
  background-color: var(--text-muted);
}

.ah-status-dot.is-pulsing {
  animation: ah-dot-pulse 1.6s ease-in-out infinite;
}

.ah-status-dot-label {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  white-space: nowrap;
}

@keyframes ah-dot-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.45;
    transform: scale(0.85);
  }
}
</style>
