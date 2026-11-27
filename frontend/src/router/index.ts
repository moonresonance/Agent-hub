import {
  createMemoryHistory,
  createRouter,
  createWebHistory,
  type RouteRecordRaw,
  type Router,
  type RouterHistory,
} from 'vue-router';
import type { MessageKey } from '@/i18n';

export type NavGroup = 'RUNTIME' | 'KNOWLEDGE' | 'CAPABILITIES' | 'SYSTEM';

declare module 'vue-router' {
  interface RouteMeta {
    title?: string;
    titleKey?: MessageKey;
    navLabel?: string;
    navLabelKey?: MessageKey;
    navGroup?: NavGroup;
    shortcut?: string;
    testId?: string;
  }
}

export const routes: RouteRecordRaw[] = [
  {
    path: '/',
    redirect: '/chat',
  },
  {
    path: '/chat',
    name: 'chat',
    component: () => import('@/views/ChatStudioView.vue'),
    meta: {
      title: 'Chat & Agent Studio',
      titleKey: 'nav.chat.title',
      navLabel: 'Chat Studio',
      navLabelKey: 'nav.chat.label',
      navGroup: 'RUNTIME' satisfies NavGroup,
      shortcut: 'Alt+1',
      testId: 'nav-link-chat',
    },
  },
  {
    path: '/workflows',
    name: 'workflows',
    component: () => import('@/views/WorkflowStudioView.vue'),
    meta: {
      title: 'Workflow Studio',
      titleKey: 'nav.workflows.title',
      navLabel: 'Workflows',
      navLabelKey: 'nav.workflows.label',
      navGroup: 'RUNTIME' satisfies NavGroup,
      shortcut: 'Alt+2',
      testId: 'nav-link-workflows',
    },
  },
  {
    path: '/context',
    name: 'context',
    component: () => import('@/views/ContextManagerView.vue'),
    meta: {
      title: 'Context Manager',
      titleKey: 'nav.context.title',
      navLabel: 'Context',
      navLabelKey: 'nav.context.label',
      navGroup: 'RUNTIME' satisfies NavGroup,
      shortcut: 'Alt+3',
      testId: 'nav-link-context',
    },
  },
  {
    path: '/wiki',
    name: 'wiki',
    component: () => import('@/views/WikiKnowledgeView.vue'),
    meta: {
      title: 'Wiki Knowledge Base',
      titleKey: 'nav.wiki.title',
      navLabel: 'Wiki KB',
      navLabelKey: 'nav.wiki.label',
      navGroup: 'KNOWLEDGE' satisfies NavGroup,
      shortcut: 'Alt+4',
      testId: 'nav-link-wiki',
    },
  },
  {
    path: '/ocr',
    name: 'ocr',
    component: () => import('@/views/OcrWorkbenchView.vue'),
    meta: {
      title: 'OCR Workbench',
      titleKey: 'nav.ocr.title',
      navLabel: 'OCR Workbench',
      navLabelKey: 'nav.ocr.label',
      navGroup: 'KNOWLEDGE' satisfies NavGroup,
      shortcut: 'Alt+5',
      testId: 'nav-link-ocr',
    },
  },
  {
    path: '/tools-mcp',
    name: 'tools-mcp',
    component: () => import('@/views/ToolsMcpHubView.vue'),
    meta: {
      title: 'MCP & Tool Hub',
      titleKey: 'nav.toolsMcp.title',
      navLabel: 'MCP & Tools',
      navLabelKey: 'nav.toolsMcp.label',
      navGroup: 'CAPABILITIES' satisfies NavGroup,
      shortcut: 'Alt+6',
      testId: 'nav-link-tools-mcp',
    },
  },
  {
    path: '/monitoring',
    name: 'monitoring',
    component: () => import('@/views/MonitoringView.vue'),
    meta: {
      title: 'Usage & Trace Monitor',
      titleKey: 'nav.monitoring.title',
      navLabel: 'Monitoring',
      navLabelKey: 'nav.monitoring.label',
      navGroup: 'SYSTEM' satisfies NavGroup,
      shortcut: 'Alt+7',
      testId: 'nav-link-monitoring',
    },
  },
  {
    path: '/settings',
    name: 'settings',
    component: () => import('@/views/SettingsView.vue'),
    meta: {
      title: 'Models & Providers Settings',
      titleKey: 'nav.settings.title',
      navLabel: 'Settings',
      navLabelKey: 'nav.settings.label',
      navGroup: 'SYSTEM' satisfies NavGroup,
      shortcut: 'Alt+8',
      testId: 'nav-link-settings',
    },
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/chat',
  },
];

export function createAppRouter(history?: RouterHistory): Router {
  const resolvedHistory =
    history ??
    (typeof window !== 'undefined'
      ? createWebHistory(import.meta.env.BASE_URL)
      : createMemoryHistory());

  return createRouter({
    history: resolvedHistory,
    routes,
  });
}

const router = createAppRouter();

export default router;
