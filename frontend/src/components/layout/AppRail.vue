<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';
import { t, type MessageKey } from '@/i18n';
import { routes, type NavGroup } from '@/router';
import { useSystemStore } from '@/stores/system';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhIcon, { type IconName } from '@/components/ui/AhIcon.vue';

const props = withDefaults(
  defineProps<{
    collapsed: boolean;
    mobileOpen?: boolean;
    isMobile?: boolean;
    isCompact?: boolean;
  }>(),
  {
    mobileOpen: false,
    isMobile: false,
    isCompact: false,
  },
);

const emit = defineEmits<{
  'close-mobile': [];
}>();

const route = useRoute();
const router = useRouter();
const systemStore = useSystemStore();

interface NavItem {
  path: string;
  navLabel: string;
  navGroup: NavGroup;
  shortcut: string;
  testId: string;
  icon: IconName;
}

const GROUP_ORDER: NavGroup[] = ['RUNTIME', 'KNOWLEDGE', 'CAPABILITIES', 'SYSTEM'];

const GROUP_LABEL_KEYS: Record<NavGroup, MessageKey> = {
  RUNTIME: 'nav.group.RUNTIME',
  KNOWLEDGE: 'nav.group.KNOWLEDGE',
  CAPABILITIES: 'nav.group.CAPABILITIES',
  SYSTEM: 'nav.group.SYSTEM',
};

const ICON_MAP: Record<string, IconName> = {
  chat: 'chat',
  workflows: 'workflow',
  context: 'context',
  wiki: 'wiki',
  ocr: 'ocr',
  'tools-mcp': 'tools',
  monitoring: 'monitoring',
  settings: 'settings',
};

const navItems = computed<NavItem[]>(() =>
  routes
    .filter((r) => Boolean(r.meta?.navLabel && r.meta?.navGroup && r.meta?.testId))
    .map((r) => ({
      path: r.path,
      navLabel: r.meta?.navLabelKey
        ? t(r.meta.navLabelKey)
        : String(r.meta?.navLabel ?? ''),
      navGroup: r.meta?.navGroup as NavGroup,
      shortcut: String(r.meta?.shortcut ?? ''),
      testId: String(r.meta?.testId ?? ''),
      icon: ICON_MAP[String(r.name ?? '')] ?? 'chat',
    })),
);

const groupedNav = computed(() =>
  GROUP_ORDER.map((groupKey) => ({
    key: groupKey,
    label: t(GROUP_LABEL_KEYS[groupKey]),
    items: navItems.value.filter((item) => item.navGroup === groupKey),
  })).filter((g) => g.items.length > 0),
);

const shortcutMap = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {};
  for (const item of navItems.value) {
    const match = /^Alt\+([1-8])$/.exec(item.shortcut);
    if (match?.[1]) {
      map[match[1]] = item.path;
    }
  }
  return map;
});

function isRouteActive(path: string): boolean {
  return route.path === path || route.path.startsWith(`${path}/`);
}

function handleShortcut(event: KeyboardEvent): void {
  if (event.isComposing || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) {
    return;
  }
  const target = event.target;
  if (
    target instanceof HTMLElement &&
    (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
  ) {
    return;
  }

  const digit = /^[1-8]$/.test(event.key)
    ? event.key
    : /^Digit([1-8])$/.exec(event.code)?.[1];

  if (!digit) return;

  const targetPath = shortcutMap.value[digit];
  if (targetPath) {
    event.preventDefault();
    void router.push(targetPath);
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', handleShortcut);
  }
});

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleShortcut);
  }
});
</script>

<template>
  <aside
    class="app-rail"
    :class="{ 'is-collapsed': collapsed, 'is-mobile-open': mobileOpen }"
    data-testid="app-rail"
    :aria-label="t('nav.primaryAria')"
  >
    <div class="rail-brand" :class="{ 'is-collapsed': collapsed }">
      <RouterLink to="/chat" class="rail-brand-link" @click="emit('close-mobile')">
        <span class="rail-brand-mark">
          <AhIcon name="brand" :size="20" />
        </span>
        <template v-if="!collapsed">
          <span class="rail-brand-title">{{ t('common.brandName') }}</span>
          <AhBadge variant="primary" size="sm" mono>{{ t('common.version') }}</AhBadge>
        </template>
      </RouterLink>
    </div>

    <nav class="rail-nav">
      <div v-for="group in groupedNav" :key="group.key" class="rail-group">
        <div v-if="!collapsed" class="rail-group-label">
          {{ group.label }}
        </div>
        <div v-else class="rail-group-divider" aria-hidden="true" />

        <ul class="rail-list">
          <li v-for="item in group.items" :key="item.path">
            <RouterLink
              :to="item.path"
              :data-testid="item.testId"
              :title="collapsed ? `${item.navLabel} (${item.shortcut})` : undefined"
              class="rail-link"
              :class="{ 'is-active': isRouteActive(item.path), 'is-collapsed': collapsed }"
              @click="emit('close-mobile')"
            >
              <AhIcon :name="item.icon" :size="17" class="rail-link-icon" />
              <span v-if="!collapsed" class="rail-link-label">{{ item.navLabel }}</span>
              <kbd v-if="!collapsed && item.shortcut" class="rail-link-shortcut">
                {{ item.shortcut }}
              </kbd>
            </RouterLink>
          </li>
        </ul>
      </div>
    </nav>

    <div v-if="!isMobile" class="rail-footer">
      <button
        type="button"
        class="rail-collapse-btn"
        :class="{ 'is-collapsed': collapsed }"
        data-testid="rail-collapse-btn"
        :disabled="isCompact"
        :aria-expanded="!collapsed"
        :title="collapsed ? t('nav.expandSidebar') : t('nav.collapseSidebar')"
        @click="systemStore.toggleRail()"
      >
        <AhIcon :name="collapsed ? 'chevron-right' : 'chevron-left'" :size="16" />
        <span v-if="!collapsed">{{ t('nav.collapse') }}</span>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.rail-brand {
  height: var(--topbar-height);
  display: flex;
  align-items: center;
  padding: 0 var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.rail-brand.is-collapsed {
  justify-content: center;
  padding: 0 var(--space-2);
}

.rail-brand-link {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  color: var(--text-primary);
}

.rail-brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: var(--radius-md);
  background-color: var(--accent-primary-soft);
  color: var(--accent-primary-hover);
  flex-shrink: 0;
}

.rail-brand-title {
  font-size: var(--text-md);
  font-weight: 700;
  letter-spacing: -0.01em;
  white-space: nowrap;
}

.rail-nav {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-3) var(--space-2);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.rail-group {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.rail-group-label {
  padding: 0 var(--space-2);
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--text-muted);
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rail-group-divider {
  height: 1px;
  margin: var(--space-1) var(--space-2);
  background-color: var(--border-subtle);
}

.rail-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.rail-link {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 10px;
  border-radius: var(--radius-md);
  color: var(--text-secondary);
  font-size: var(--text-sm);
  font-weight: 500;
  transition: background-color 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
  min-width: 0;
}

.rail-link.is-collapsed {
  justify-content: center;
  padding: var(--space-2);
}

.rail-link:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.rail-link.is-active {
  background-color: var(--bg-elevated);
  box-shadow: inset 0 0 0 1px var(--border-subtle);
  color: var(--text-primary);
}

.rail-link.is-active .rail-link-icon {
  color: var(--accent-primary-hover);
}

.rail-link-icon {
  flex-shrink: 0;
}

.rail-link-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rail-link-shortcut {
  font-size: 0.6875rem;
  color: var(--text-muted);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: 1px 5px;
  flex-shrink: 0;
}

.rail-footer {
  padding: var(--space-2);
  border-top: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.rail-collapse-btn {
  width: 100%;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
}

.rail-collapse-btn.is-collapsed {
  justify-content: center;
  padding: var(--space-2);
}

.rail-collapse-btn:hover:not(:disabled) {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.rail-collapse-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
</style>
