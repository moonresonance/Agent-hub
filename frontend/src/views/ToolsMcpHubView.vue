<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { mcpApi, toolsApi } from '@/api/endpoints';
import type {
  McpCallResponse,
  McpReadResourceResponse,
  McpResourceDefinition,
  McpServer,
  McpServerStatus,
  McpServerUpsertRequest,
  McpToolDefinition,
  McpTransport,
  NativeToolDefinition,
} from '@/api/types';
import SchemaForm from '@/components/domain/SchemaForm.vue';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhCard from '@/components/ui/AhCard.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhJsonViewer from '@/components/ui/AhJsonViewer.vue';
import AhModal from '@/components/ui/AhModal.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import AhTabs, { type TabItem } from '@/components/ui/AhTabs.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';
import { t } from '@/i18n';

type HubTab = 'tools' | 'mcp';
type McpSubTab = 'tools' | 'resources';

const route = useRoute();
const router = useRouter();
const systemStore = useSystemStore();
const notify = useNotificationStore();

const activeTab = ref<HubTab>(route.query.tab === 'mcp' ? 'mcp' : 'tools');
const errorBanner = ref<string | null>(null);

// ============================================================================
// Tab A: Local @tool Catalog
// ============================================================================
const tools = ref<NativeToolDefinition[]>([]);
const loadingTools = ref(false);
const toolSearch = ref('');
const selectedToolName = ref<string>('');
const toolSchemaFormRef = ref<InstanceType<typeof SchemaForm> | null>(null);
const toolArgs = ref<Record<string, unknown>>({});
const toolRawJson = ref<string>('{}');
const toolJsonError = ref<string | null>(null);
const invokingTool = ref(false);
const toolOutput = ref<{
  result: unknown;
  latency_ms?: number;
  status: 'ok' | 'error';
  error?: string;
} | null>(null);

const filteredTools = computed(() => {
  const q = toolSearch.value.trim().toLowerCase();
  if (!q) return tools.value;
  return tools.value.filter(
    (t) =>
      t.name.toLowerCase().includes(q) ||
      t.description.toLowerCase().includes(q),
  );
});

const selectedTool = computed(
  () => tools.value.find((t) => t.name === selectedToolName.value) ?? null,
);

// ============================================================================
// Tab B: MCP Servers Registry & Caller
// ============================================================================
const servers = ref<McpServer[]>([]);
const loadingServers = ref(false);
const selectedServerId = ref<string>('');
const connectingServerId = ref<string | null>(null);
const deletingServerId = ref<string | null>(null);

const mcpSubTab = ref<McpSubTab>('tools');
const mcpTools = ref<McpToolDefinition[]>([]);
const mcpResources = ref<McpResourceDefinition[]>([]);
const loadingMcpArtifacts = ref(false);
const loadedWorkspaceServerId = ref<string>('');

const selectedMcpToolName = ref<string>('');
const mcpSchemaFormRef = ref<InstanceType<typeof SchemaForm> | null>(null);
const mcpToolArgs = ref<Record<string, unknown>>({});
const mcpToolRawJson = ref<string>('{}');
const mcpToolJsonError = ref<string | null>(null);
const callingMcpTool = ref(false);
const mcpCallOutput = ref<(McpCallResponse & { error_message?: string }) | null>(null);

const readingResourceUri = ref<string | null>(null);
const mcpResourceOutput = ref<McpReadResourceResponse | null>(null);

// Add/Edit MCP Server Modal
const serverModalOpen = ref(false);
const editingServerId = ref<string | null>(null);
const serverFormName = ref('');
const serverFormTransport = ref<McpTransport>('stdio');
const serverFormCommand = ref('');
const serverFormArgsText = ref('');
const serverFormEnvText = ref('');
const serverFormUrl = ref('');
const serverFormHeadersText = ref('');
const serverFormEnabled = ref(true);
const serverFormError = ref<string | null>(null);
const savingServer = ref(false);

const transportOptions = computed<SelectOption[]>(() => [
  { value: 'stdio', label: t('hub.transportStdio') },
  { value: 'sse', label: t('hub.transportSse') },
  { value: 'streamable_http', label: t('hub.transportStreamable') },
]);

const hubTabs = computed<TabItem[]>(() => [
  { id: 'tools', label: t('hub.tab.tools'), count: tools.value.length, testId: 'hub-tab-tools' },
  { id: 'mcp', label: t('hub.tab.mcp'), count: servers.value.length, testId: 'hub-tab-mcp' },
]);

const mcpWorkspaceTabs = computed<TabItem[]>(() => [
  { id: 'tools', label: t('hub.mcpSubtabTools'), count: mcpTools.value.length, testId: 'mcp-subtab-tools' },
  {
    id: 'resources',
    label: t('hub.mcpSubtabResources'),
    count: mcpResources.value.length,
    testId: 'mcp-subtab-resources',
  },
]);

const selectedServer = computed(
  () => servers.value.find((s) => s.id === selectedServerId.value) ?? null,
);

const selectedMcpTool = computed(
  () => mcpTools.value.find((t) => t.name === selectedMcpToolName.value) ?? null,
);

function getServerStatus(srv: McpServer): McpServerStatus {
  return srv.status ?? srv.last_status ?? 'disconnected';
}

function statusDotForServer(srv: McpServer): 'ok' | 'error' | 'idle' {
  const s = getServerStatus(srv);
  if (s === 'connected') return 'ok';
  if (s === 'error') return 'error';
  return 'idle';
}

function isBuiltinDemo(srv: McpServer): boolean {
  return Boolean(srv.is_builtin_demo || srv.id === 'mcp-demo-stdio');
}

function paramCount(schema: Record<string, unknown>): number {
  const props = schema?.properties;
  return props && typeof props === 'object' ? Object.keys(props).length : 0;
}

function seedDefaultsFromSchema(schema: Record<string, unknown>): Record<string, unknown> {
  const props = (schema?.properties ?? {}) as Record<string, Record<string, unknown>>;
  const seeded: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(props)) {
    if (prop && 'default' in prop && prop.default !== undefined) {
      seeded[key] = JSON.parse(JSON.stringify(prop.default));
    }
  }
  return seeded;
}

// ============================================================================
// URL ?tab=tools|mcp Bidirectional Sync
// ============================================================================
watch(
  () => route.query.tab,
  (next) => {
    const normalized: HubTab = next === 'mcp' ? 'mcp' : 'tools';
    if (activeTab.value !== normalized) {
      activeTab.value = normalized;
    }
  },
);

function handleHubTabChange(next: string): void {
  const tab: HubTab = next === 'mcp' ? 'mcp' : 'tools';
  activeTab.value = tab;
  if (route.query.tab !== tab) {
    void router.replace({ query: { ...route.query, tab } });
  }
}

// ============================================================================
// Local @tool Actions
// ============================================================================
function selectTool(tool: NativeToolDefinition): void {
  selectedToolName.value = tool.name;
  const seeded = seedDefaultsFromSchema(tool.input_schema);
  toolArgs.value = seeded;
  toolRawJson.value = JSON.stringify(seeded, null, 2);
  toolJsonError.value = null;
  toolOutput.value = null;
  toolSchemaFormRef.value?.resetValidation();
}

function handleToolFormUpdate(val: Record<string, unknown>): void {
  toolArgs.value = val;
  toolJsonError.value = null;
  toolRawJson.value = JSON.stringify(val, null, 2);
}

function handleToolRawJsonInput(raw: string): void {
  toolRawJson.value = raw;
  const trimmed = raw.trim();
  if (!trimmed) {
    toolJsonError.value = t('hub.err.jsonEmpty');
    return;
  }
  try {
    const parsed = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      toolJsonError.value = t('hub.err.argsObject');
      return;
    }
    toolJsonError.value = null;
    toolArgs.value = parsed as Record<string, unknown>;
  } catch (err) {
    toolJsonError.value = err instanceof Error ? err.message : t('hub.err.invalidJson');
  }
}

async function loadTools(): Promise<void> {
  loadingTools.value = true;
  try {
    const list = await toolsApi.list();
    tools.value = list;
    if (list.length > 0 && !list.some((t) => t.name === selectedToolName.value)) {
      selectTool(list[0]);
    }
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('hub.err.loadTools');
  } finally {
    loadingTools.value = false;
  }
}

async function handleInvokeTool(): Promise<void> {
  if (!selectedTool.value || invokingTool.value) return;
  if (toolJsonError.value) return;

  let payloadArgs: Record<string, unknown> = toolArgs.value;
  try {
    const parsed = JSON.parse(toolRawJson.value.trim() || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      toolJsonError.value = t('hub.err.argsObject');
      return;
    }
    payloadArgs = parsed as Record<string, unknown>;
  } catch (err) {
    toolJsonError.value = err instanceof Error ? err.message : t('hub.err.invalidJson');
    return;
  }

  if (toolSchemaFormRef.value && !toolSchemaFormRef.value.validate()) {
    return;
  }

  invokingTool.value = true;
  toolOutput.value = null;
  try {
    const res = await toolsApi.invoke(selectedTool.value.name, payloadArgs);
    toolOutput.value = {
      result: res.result,
      latency_ms: res.latency_ms,
      status: 'ok',
    };
  } catch (err) {
    const msg = err instanceof Error ? err.message : t('hub.err.invokeFailed');
    toolOutput.value = {
      result: { error: msg },
      status: 'error',
      error: msg,
    };
  } finally {
    invokingTool.value = false;
  }
}

// ============================================================================
// MCP Server & Workspace Actions
// ============================================================================
function resetMcpToolWorkspaceState(): void {
  selectedMcpToolName.value = '';
  mcpToolArgs.value = {};
  mcpToolRawJson.value = '{}';
  mcpToolJsonError.value = null;
  mcpCallOutput.value = null;
  mcpResourceOutput.value = null;
  mcpSchemaFormRef.value?.resetValidation();
}

let mcpWorkspaceSeq = 0;

async function loadMcpWorkspace(serverId: string): Promise<void> {
  const seq = ++mcpWorkspaceSeq;
  const serverChanged = loadedWorkspaceServerId.value !== serverId;
  if (serverChanged) {
    resetMcpToolWorkspaceState();
  }
  if (!serverId) {
    loadedWorkspaceServerId.value = '';
    mcpTools.value = [];
    mcpResources.value = [];
    resetMcpToolWorkspaceState();
    loadingMcpArtifacts.value = false;
    return;
  }
  const srv = servers.value.find((s) => s.id === serverId);
  if (!srv || getServerStatus(srv) !== 'connected') {
    loadedWorkspaceServerId.value = serverId;
    mcpTools.value = [];
    mcpResources.value = [];
    resetMcpToolWorkspaceState();
    loadingMcpArtifacts.value = false;
    return;
  }

  loadingMcpArtifacts.value = true;
  try {
    const [toolsList, resourcesList] = await Promise.all([
      mcpApi.listTools(serverId),
      mcpApi.listResources(serverId),
    ]);
    if (seq !== mcpWorkspaceSeq || selectedServerId.value !== serverId) {
      return;
    }
    loadedWorkspaceServerId.value = serverId;
    mcpTools.value = toolsList;
    mcpResources.value = resourcesList;
    if (toolsList.length > 0) {
      const preserveSelection =
        !serverChanged && toolsList.some((t) => t.name === selectedMcpToolName.value);
      if (!preserveSelection) {
        selectMcpTool(toolsList[0]);
      }
    } else {
      resetMcpToolWorkspaceState();
    }
  } catch (err) {
    if (seq === mcpWorkspaceSeq && selectedServerId.value === serverId) {
      errorBanner.value =
        err instanceof Error ? err.message : t('hub.err.loadMcpArtifacts');
    }
  } finally {
    if (seq === mcpWorkspaceSeq) {
      loadingMcpArtifacts.value = false;
    }
  }
}

async function loadServers(): Promise<void> {
  loadingServers.value = true;
  try {
    const list = await mcpApi.listServers();
    servers.value = list;
    if (list.length > 0) {
      const currentStillExists = list.some((s) => s.id === selectedServerId.value);
      if (!currentStillExists) {
        const connected = list.find((s) => getServerStatus(s) === 'connected');
        selectedServerId.value = connected ? connected.id : list[0].id;
      }
      await loadMcpWorkspace(selectedServerId.value);
    } else {
      selectedServerId.value = '';
      mcpTools.value = [];
      mcpResources.value = [];
    }
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('hub.err.loadServers');
  } finally {
    loadingServers.value = false;
  }
}

async function handleSelectServer(srv: McpServer): Promise<void> {
  const serverChanged = selectedServerId.value !== srv.id;
  selectedServerId.value = srv.id;
  if (serverChanged) {
    errorBanner.value = null;
    mcpTools.value = [];
    mcpResources.value = [];
    resetMcpToolWorkspaceState();
  } else {
    mcpCallOutput.value = null;
    mcpResourceOutput.value = null;
  }
  await loadMcpWorkspace(srv.id);
}

async function handleConnectServer(srv: McpServer): Promise<void> {
  connectingServerId.value = srv.id;
  errorBanner.value = null;
  try {
    const updated = await mcpApi.connect(srv.id);
    servers.value = servers.value.map((s) => (s.id === updated.id ? updated : s));
    selectedServerId.value = updated.id;
    await Promise.all([loadMcpWorkspace(updated.id), systemStore.fetchAll()]);
    notify.success(t('hub.notify.connected', { name: updated.name }));
  } catch (err) {
    const msg =
      err instanceof Error ? err.message : t('hub.err.connectFailed', { name: srv.name });
    errorBanner.value = msg;
    servers.value = servers.value.map((s) =>
      s.id === srv.id ? { ...s, status: 'error', last_status: 'error', last_error: msg } : s,
    );
  } finally {
    connectingServerId.value = null;
  }
}

async function handleDisconnectServer(srv: McpServer): Promise<void> {
  connectingServerId.value = srv.id;
  errorBanner.value = null;
  try {
    const updated = await mcpApi.disconnect(srv.id);
    servers.value = servers.value.map((s) => (s.id === updated.id ? updated : s));
    if (selectedServerId.value === updated.id) {
      mcpWorkspaceSeq += 1;
      loadingMcpArtifacts.value = false;
      mcpTools.value = [];
      mcpResources.value = [];
      resetMcpToolWorkspaceState();
    }
    await systemStore.fetchAll();
    notify.info(t('hub.notify.disconnected', { name: updated.name }));
  } catch (err) {
    errorBanner.value =
      err instanceof Error ? err.message : t('hub.err.disconnectFailed', { name: srv.name });
  } finally {
    connectingServerId.value = null;
  }
}

async function handleDeleteServer(srv: McpServer): Promise<void> {
  deletingServerId.value = srv.id;
  errorBanner.value = null;
  try {
    await mcpApi.deleteServer(srv.id);
    servers.value = servers.value.filter((s) => s.id !== srv.id);
    if (selectedServerId.value === srv.id) {
      selectedServerId.value = servers.value[0]?.id ?? '';
      await loadMcpWorkspace(selectedServerId.value);
    }
    await systemStore.fetchAll();
    notify.success(t('hub.notify.deletedServer', { name: srv.name }));
  } catch (err) {
    errorBanner.value =
      err instanceof Error ? err.message : t('hub.err.deleteServerFailed', { name: srv.name });
  } finally {
    deletingServerId.value = null;
  }
}

function openAddServerModal(): void {
  editingServerId.value = null;
  serverFormName.value = '';
  serverFormTransport.value = 'stdio';
  serverFormCommand.value = '';
  serverFormArgsText.value = '';
  serverFormEnvText.value = '';
  serverFormUrl.value = '';
  serverFormHeadersText.value = '';
  serverFormEnabled.value = true;
  serverFormError.value = null;
  serverModalOpen.value = true;
}

function openEditServerModal(srv: McpServer): void {
  editingServerId.value = srv.id;
  serverFormName.value = srv.name;
  serverFormTransport.value = srv.transport;
  serverFormCommand.value = srv.command ?? '';
  serverFormArgsText.value = (srv.args ?? []).join('\n');
  serverFormEnvText.value = Object.entries(srv.env ?? {})
    .map(([k, v]) => `${k}=${v}`)
    .join('\n');
  serverFormUrl.value = srv.url ?? '';
  serverFormHeadersText.value = Object.entries(srv.headers ?? {})
    .map(([k, v]) => `${k}: ${v}`)
    .join('\n');
  serverFormEnabled.value = srv.enabled;
  serverFormError.value = null;
  serverModalOpen.value = true;
}

function parseArgsInput(raw: string): string[] {
  const trimmed = raw.trim();
  if (!trimmed) return [];
  if (trimmed.startsWith('[')) {
    const parsed = JSON.parse(trimmed);
    if (!Array.isArray(parsed)) {
      throw new Error(t('hub.err.argsArray'));
    }
    return parsed.map((item) => String(item));
  }
  return trimmed
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function parseKeyValueInput(raw: string, separator: '=' | ':'): Record<string, string> {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  if (trimmed.startsWith('{')) {
    const parsed = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error(t('hub.err.mustBeJsonObject'));
    }
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
      out[k] = String(v ?? '');
    }
    return out;
  }
  const out: Record<string, string> = {};
  for (const line of trimmed.split(/\r?\n/)) {
    const clean = line.trim();
    if (!clean) continue;
    const idx = clean.indexOf(separator);
    if (idx <= 0) {
      throw new Error(t('hub.err.invalidKvEntry', { line: clean, sep: separator }));
    }
    const k = clean.slice(0, idx).trim();
    const v = clean.slice(idx + 1).trim();
    out[k] = v;
  }
  return out;
}

async function handleSaveServer(): Promise<void> {
  serverFormError.value = null;
  const name = serverFormName.value.trim();
  if (!name) {
    serverFormError.value = t('hub.err.serverNameRequired');
    return;
  }

  let payload: McpServerUpsertRequest;
  try {
    if (serverFormTransport.value === 'stdio') {
      const command = serverFormCommand.value.trim();
      if (!command) {
        serverFormError.value = t('hub.err.commandRequired');
        return;
      }
      payload = {
        name,
        transport: 'stdio',
        command,
        args: parseArgsInput(serverFormArgsText.value),
        env: parseKeyValueInput(serverFormEnvText.value, '='),
        url: null,
        headers: {},
        enabled: serverFormEnabled.value,
      };
    } else {
      const url = serverFormUrl.value.trim();
      if (!/^https?:\/\/.+/i.test(url)) {
        serverFormError.value = t('hub.err.validUrlRequired');
        return;
      }
      payload = {
        name,
        transport: serverFormTransport.value,
        command: null,
        args: [],
        env: {},
        url,
        headers: parseKeyValueInput(serverFormHeadersText.value, ':'),
        enabled: serverFormEnabled.value,
      };
    }
  } catch (err) {
    serverFormError.value = err instanceof Error ? err.message : t('hub.err.invalidConfig');
    return;
  }

  savingServer.value = true;
  try {
    let saved: McpServer;
    if (editingServerId.value) {
      saved = await mcpApi.updateServer(editingServerId.value, payload);
      servers.value = servers.value.map((s) => (s.id === saved.id ? saved : s));
      notify.success(t('hub.notify.updatedServer', { name: saved.name }));
    } else {
      saved = await mcpApi.createServer(payload);
      servers.value = [...servers.value, saved];
      selectedServerId.value = saved.id;
      notify.success(t('hub.notify.addedServer', { name: saved.name }));
    }
    serverModalOpen.value = false;
    await Promise.all([
      selectedServerId.value === saved.id ? loadMcpWorkspace(saved.id) : Promise.resolve(),
      systemStore.fetchAll(),
    ]);
  } catch (err) {
    serverFormError.value = err instanceof Error ? err.message : t('hub.err.saveServerFailed');
  } finally {
    savingServer.value = false;
  }
}

function selectMcpTool(tool: McpToolDefinition): void {
  selectedMcpToolName.value = tool.name;
  const seeded = seedDefaultsFromSchema(tool.input_schema);
  mcpToolArgs.value = seeded;
  mcpToolRawJson.value = JSON.stringify(seeded, null, 2);
  mcpToolJsonError.value = null;
  mcpCallOutput.value = null;
  mcpSchemaFormRef.value?.resetValidation();
}

function handleMcpToolFormUpdate(val: Record<string, unknown>): void {
  mcpToolArgs.value = val;
  mcpToolJsonError.value = null;
  mcpToolRawJson.value = JSON.stringify(val, null, 2);
}

function handleMcpRawJsonInput(raw: string): void {
  mcpToolRawJson.value = raw;
  const trimmed = raw.trim();
  if (!trimmed) {
    mcpToolJsonError.value = t('hub.err.jsonEmpty');
    return;
  }
  try {
    const parsed = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      mcpToolJsonError.value = t('hub.err.argsObject');
      return;
    }
    mcpToolJsonError.value = null;
    mcpToolArgs.value = parsed as Record<string, unknown>;
  } catch (err) {
    mcpToolJsonError.value = err instanceof Error ? err.message : t('hub.err.invalidJson');
  }
}

async function handleCallMcpTool(): Promise<void> {
  if (!selectedServer.value || !selectedMcpTool.value || callingMcpTool.value) return;
  if (mcpToolJsonError.value) return;

  let payloadArgs: Record<string, unknown> = mcpToolArgs.value;
  try {
    const parsed = JSON.parse(mcpToolRawJson.value.trim() || '{}');
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      mcpToolJsonError.value = t('hub.err.argsObject');
      return;
    }
    payloadArgs = parsed as Record<string, unknown>;
  } catch (err) {
    mcpToolJsonError.value = err instanceof Error ? err.message : t('hub.err.invalidJson');
    return;
  }

  if (mcpSchemaFormRef.value && !mcpSchemaFormRef.value.validate()) {
    return;
  }

  callingMcpTool.value = true;
  mcpCallOutput.value = null;
  try {
    const res = await mcpApi.callTool(selectedServer.value.id, {
      tool_name: selectedMcpTool.value.name,
      arguments: payloadArgs,
    });
    mcpCallOutput.value = res;
    if (res.is_error) {
      notify.warning(t('hub.notify.mcpIsError', { name: selectedMcpTool.value.name }));
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : t('hub.err.mcpCallFailed');
    mcpCallOutput.value = {
      result: { error: msg },
      latency_ms: 0,
      is_error: true,
      error_message: msg,
    };
  } finally {
    callingMcpTool.value = false;
  }
}

async function handleReadResource(resource: McpResourceDefinition): Promise<void> {
  if (!selectedServer.value || readingResourceUri.value) return;
  readingResourceUri.value = resource.uri;
  errorBanner.value = null;
  try {
    mcpResourceOutput.value = await mcpApi.readResource(selectedServer.value.id, {
      uri: resource.uri,
    });
  } catch (err) {
    errorBanner.value =
      err instanceof Error ? err.message : t('hub.err.readResourceFailed', { uri: resource.uri });
  } finally {
    readingResourceUri.value = null;
  }
}

onMounted(() => {
  void Promise.all([loadTools(), loadServers()]);
});
</script>

<template>
  <div class="hub-view">
    <div v-if="errorBanner" class="hub-error-banner" role="alert">
      <div class="hub-error-copy">
        <AhIcon name="warning" :size="16" />
        <span class="wrap-anywhere">{{ errorBanner }}</span>
      </div>
      <AhButton size="sm" variant="ghost" :aria-label="t('common.dismissError')" @click="errorBanner = null">
        <AhIcon name="close" :size="14" />
      </AhButton>
    </div>

    <AhTabs
      :model-value="activeTab"
      :tabs="hubTabs"
      variant="underline"
      @update:model-value="handleHubTabChange"
    />

    <!-- Tab A: Local @tool Catalog -->
    <div v-if="activeTab === 'tools'" class="pane-split hub-tools-split">
      <AhCard :title="t('hub.nativeCatalogTitle')" :subtitle="t('hub.nativeCatalogSubtitle')">
        <template #actions>
          <AhButton size="sm" variant="ghost" :loading="loadingTools" @click="loadTools">
            <AhIcon name="refresh" :size="14" />
          </AhButton>
        </template>

        <div class="hub-list-panel">
          <AhInput
            v-model="toolSearch"
            :placeholder="t('hub.filterPlaceholder')"
            :aria-label="t('hub.filterAria')"
          >
            <template #prefix>
              <AhIcon name="search" :size="14" />
            </template>
          </AhInput>

          <div data-testid="tool-list" class="hub-item-list">
            <button
              v-for="tool in filteredTools"
              :key="tool.name"
              type="button"
              :data-testid="`tool-item-${tool.name}`"
              class="hub-list-card"
              :class="{ 'is-active': selectedToolName === tool.name }"
              @click="selectTool(tool)"
            >
              <div class="hub-list-card-head">
                <strong class="font-mono wrap-anywhere">{{ tool.name }}</strong>
                <AhBadge variant="tool" mono>
                  {{ t('hub.paramsCount', { count: paramCount(tool.input_schema) }) }}
                </AhBadge>
              </div>
              <p class="hub-list-card-desc wrap-anywhere">{{ tool.description }}</p>
            </button>

            <AhEmptyState
              v-if="!loadingTools && filteredTools.length === 0"
              icon="tools"
              :title="t('hub.noToolsTitle')"
              :description="t('hub.noToolsDesc')"
            />
          </div>
        </div>
      </AhCard>

      <AhCard
        :title="
          selectedTool
            ? t('hub.runnerTitleSelected', { name: selectedTool.name })
            : t('hub.runnerTitle')
        "
        :subtitle="selectedTool?.description"
      >
        <div v-if="selectedTool" class="hub-runner-stack">
          <div class="hub-runner-section">
            <h4 class="hub-section-title">{{ t('hub.schemaForm') }}</h4>
            <SchemaForm
              ref="toolSchemaFormRef"
              :schema="selectedTool.input_schema"
              :model-value="toolArgs"
              id-prefix="local-tool"
              @update:model-value="handleToolFormUpdate"
            />
          </div>

          <div class="hub-runner-section">
            <AhTextarea
              :model-value="toolRawJson"
              data-testid="tool-runner-json-input"
              :label="t('hub.rawJsonArgs')"
              :rows="5"
              mono
              :error="toolJsonError ?? undefined"
              @update:model-value="handleToolRawJsonInput"
            />
          </div>

          <AhJsonViewer
            :label="t('hub.schemaDefLabel')"
            :value="selectedTool.input_schema"
            :collapsed="true"
          />

          <div class="hub-invoke-row">
            <AhButton
              data-testid="tool-invoke-btn"
              variant="primary"
              :loading="invokingTool"
              :disabled="Boolean(toolJsonError)"
              @click="handleInvokeTool"
            >
              <template #icon-left>
                <AhIcon name="play" :size="14" />
              </template>
              {{ invokingTool ? t('hub.invoking') : t('hub.invokeTool') }}
            </AhButton>
          </div>

          <div v-if="toolOutput" data-testid="tool-output" class="hub-output-box">
            <div class="hub-output-meta">
              <AhBadge :variant="toolOutput.status === 'ok' ? 'success' : 'error'">
                {{ toolOutput.status === 'ok' ? t('common.success') : t('common.failed') }}
              </AhBadge>
              <AhBadge v-if="toolOutput.latency_ms !== undefined" variant="neutral" mono>
                {{ Math.round(toolOutput.latency_ms) }} ms
              </AhBadge>
            </div>
            <AhJsonViewer :label="t('hub.toolResultLabel')" :value="toolOutput.result" />
          </div>
        </div>

        <AhEmptyState
          v-else
          icon="tools"
          :title="t('hub.selectToolTitle')"
          :description="t('hub.selectToolDesc')"
        />
      </AhCard>
    </div>

    <!-- Tab B: MCP Servers -->
    <div v-else class="pane-split hub-mcp-split">
      <AhCard :title="t('hub.mcpRegistryTitle')" :subtitle="t('hub.mcpRegistrySubtitle')">
        <template #actions>
          <AhButton
            data-testid="mcp-add-server-btn"
            size="sm"
            variant="primary"
            @click="openAddServerModal"
          >
            <template #icon-left>
              <AhIcon name="plus" :size="14" />
            </template>
            {{ t('hub.addServer') }}
          </AhButton>
        </template>

        <div data-testid="mcp-server-list" class="hub-item-list">
          <div
            v-for="srv in servers"
            :key="srv.id"
            :data-testid="`mcp-server-item-${srv.id}`"
            class="mcp-server-card"
            :class="{ 'is-active': selectedServerId === srv.id }"
            @click="handleSelectServer(srv)"
          >
            <div class="mcp-server-head">
              <div class="mcp-server-title-row">
                <AhStatusDot :status="statusDotForServer(srv)" />
                <strong class="wrap-anywhere">{{ srv.name }}</strong>
              </div>
              <div class="mcp-server-badges">
                <AhBadge v-if="isBuiltinDemo(srv)" variant="mcp">{{ t('hub.builtinDemo') }}</AhBadge>
                <AhBadge variant="neutral" mono>{{ srv.transport }}</AhBadge>
              </div>
            </div>

            <div class="mcp-server-target font-mono wrap-anywhere">
              {{ srv.transport === 'stdio' ? `${srv.command || ''} ${(srv.args || []).join(' ')}` : srv.url }}
            </div>

            <div v-if="getServerStatus(srv) === 'error' && srv.last_error" class="mcp-server-error">
              <span class="wrap-anywhere">{{ srv.last_error }}</span>
            </div>

            <div class="mcp-server-actions" @click.stop>
              <AhButton
                v-if="getServerStatus(srv) !== 'connected'"
                :data-testid="`mcp-connect-btn-${srv.id}`"
                size="sm"
                variant="primary"
                :loading="connectingServerId === srv.id"
                @click="handleConnectServer(srv)"
              >
                {{
                  getServerStatus(srv) === 'error'
                    ? t('common.reconnect')
                    : t('common.connect')
                }}
              </AhButton>
              <AhButton
                v-else
                :data-testid="`mcp-disconnect-btn-${srv.id}`"
                size="sm"
                variant="secondary"
                :loading="connectingServerId === srv.id"
                @click="handleDisconnectServer(srv)"
              >
                {{ t('common.disconnect') }}
              </AhButton>

              <AhButton
                :data-testid="`mcp-edit-btn-${srv.id}`"
                size="sm"
                variant="ghost"
                @click="openEditServerModal(srv)"
              >
                {{ t('common.edit') }}
              </AhButton>

              <AhButton
                :data-testid="`mcp-delete-btn-${srv.id}`"
                size="sm"
                variant="danger"
                :loading="deletingServerId === srv.id"
                @click="handleDeleteServer(srv)"
              >
                {{ t('common.delete') }}
              </AhButton>
            </div>
          </div>

          <AhEmptyState
            v-if="!loadingServers && servers.length === 0"
            icon="server"
            :title="t('hub.noServersTitle')"
            :description="t('hub.noServersDesc')"
          />
        </div>
      </AhCard>

      <AhCard
        :title="
          selectedServer
            ? t('hub.mcpWorkspaceTitleSelected', { name: selectedServer.name })
            : t('hub.mcpWorkspaceTitle')
        "
        :subtitle="
          selectedServer
            ? t('hub.mcpStatus', { status: getServerStatus(selectedServer) })
            : undefined
        "
      >
        <template v-if="selectedServer && getServerStatus(selectedServer) === 'connected'">
          <AhTabs
            v-model="mcpSubTab"
            :tabs="mcpWorkspaceTabs"
            variant="pill"
          />

          <!-- Subtab 1: Discovered MCP Tools (v-show keeps both mounted) -->
          <div v-show="mcpSubTab === 'tools'" data-testid="mcp-discovered-tools" class="mcp-subpane">
            <div v-if="mcpTools.length > 0" class="mcp-tools-grid">
              <div class="mcp-discovered-list">
                <button
                  v-for="mTool in mcpTools"
                  :key="mTool.name"
                  type="button"
                  :data-testid="`mcp-tool-item-${mTool.name}`"
                  class="hub-list-card"
                  :class="{ 'is-active': selectedMcpToolName === mTool.name }"
                  @click="selectMcpTool(mTool)"
                >
                  <div class="hub-list-card-head">
                    <strong class="font-mono wrap-anywhere">{{ mTool.name }}</strong>
                    <AhBadge variant="mcp" mono>
                      {{ t('hub.paramsCount', { count: paramCount(mTool.input_schema) }) }}
                    </AhBadge>
                  </div>
                  <p v-if="mTool.description" class="hub-list-card-desc wrap-anywhere">
                    {{ mTool.description }}
                  </p>
                </button>
              </div>

              <div v-if="selectedMcpTool" class="hub-runner-stack">
                <h4 class="hub-section-title font-mono">
                  {{ t('hub.callToolTitle', { name: selectedMcpTool.name }) }}
                </h4>
                <SchemaForm
                  ref="mcpSchemaFormRef"
                  :schema="selectedMcpTool.input_schema"
                  :model-value="mcpToolArgs"
                  id-prefix="mcp-tool"
                  @update:model-value="handleMcpToolFormUpdate"
                />

                <AhTextarea
                  :model-value="mcpToolRawJson"
                  :label="t('hub.mcpArgsLabel')"
                  :rows="4"
                  mono
                  :error="mcpToolJsonError ?? undefined"
                  @update:model-value="handleMcpRawJsonInput"
                />

                <div class="hub-invoke-row">
                  <AhButton
                    data-testid="mcp-call-btn"
                    variant="primary"
                    :loading="callingMcpTool"
                    :disabled="Boolean(mcpToolJsonError)"
                    @click="handleCallMcpTool"
                  >
                    <template #icon-left>
                      <AhIcon name="play" :size="14" />
                    </template>
                    {{ callingMcpTool ? t('hub.calling') : t('hub.callToolBtn') }}
                  </AhButton>
                </div>

                <div v-if="mcpCallOutput" data-testid="mcp-call-output" class="hub-output-box">
                  <div class="hub-output-meta">
                    <AhBadge :variant="mcpCallOutput.is_error ? 'error' : 'success'">
                      {{ mcpCallOutput.is_error ? t('hub.mcpErrorBadge') : t('common.success') }}
                    </AhBadge>
                    <AhBadge variant="neutral" mono>
                      {{ Math.round(mcpCallOutput.latency_ms) }} ms
                    </AhBadge>
                  </div>
                  <AhJsonViewer :label="t('hub.mcpCallOutput')" :value="mcpCallOutput.result" />
                </div>
              </div>
            </div>

            <AhEmptyState
              v-else-if="!loadingMcpArtifacts"
              icon="tools"
              :title="t('hub.noMcpToolsTitle')"
              :description="t('hub.noMcpToolsDesc')"
            />
          </div>

          <!-- Subtab 2: Discovered MCP Resources -->
          <div v-show="mcpSubTab === 'resources'" data-testid="mcp-discovered-resources" class="mcp-subpane">
            <div v-if="mcpResources.length > 0" class="mcp-resource-list">
              <div
                v-for="(res, idx) in mcpResources"
                :key="res.uri"
                :data-testid="`mcp-resource-item-${idx}`"
                class="mcp-resource-card"
              >
                <div class="mcp-resource-info">
                  <strong class="font-mono wrap-anywhere">{{ res.uri }}</strong>
                  <span v-if="res.name" class="mcp-resource-name">{{ res.name }}</span>
                  <AhBadge v-if="res.mime_type" variant="neutral" mono>{{ res.mime_type }}</AhBadge>
                </div>
                <AhButton
                  data-testid="mcp-read-resource-btn"
                  size="sm"
                  variant="secondary"
                  :loading="readingResourceUri === res.uri"
                  @click="handleReadResource(res)"
                >
                  {{ t('hub.readResource') }}
                </AhButton>
              </div>
            </div>

            <AhEmptyState
              v-else-if="!loadingMcpArtifacts"
              icon="database"
              :title="t('hub.noMcpResourcesTitle')"
              :description="t('hub.noMcpResourcesDesc')"
            />

            <div v-if="mcpResourceOutput" data-testid="mcp-resource-output" class="hub-output-box">
              <div class="hub-output-meta">
                <AhBadge variant="mcp" mono>{{ mcpResourceOutput.uri }}</AhBadge>
                <AhBadge v-if="mcpResourceOutput.mime_type" variant="neutral" mono>
                  {{ mcpResourceOutput.mime_type }}
                </AhBadge>
              </div>
              <AhJsonViewer :label="t('hub.resourceContents')" :value="mcpResourceOutput.contents" />
            </div>
          </div>
        </template>

        <AhEmptyState
          v-else
          icon="server"
          :title="t('hub.connectServerTitle')"
          :description="t('hub.connectServerDesc')"
        />
      </AhCard>
    </div>

    <!-- Add/Edit MCP Server Modal -->
    <AhModal
      v-model:open="serverModalOpen"
      :title="editingServerId ? t('hub.modalEditTitle') : t('hub.modalAddTitle')"
      :subtitle="t('hub.modalSubtitle')"
      size="md"
    >
      <form data-testid="mcp-server-form" class="mcp-modal-form" @submit.prevent="handleSaveServer">
        <div v-if="serverFormError" class="mcp-form-error" role="alert">
          {{ serverFormError }}
        </div>

        <AhInput
          v-model="serverFormName"
          :label="t('hub.serverName')"
          :placeholder="t('hub.serverNamePlaceholder')"
          required
        />

        <AhSelect
          v-model="serverFormTransport"
          :label="t('hub.transport')"
          :options="transportOptions"
        />

        <template v-if="serverFormTransport === 'stdio'">
          <AhInput
            v-model="serverFormCommand"
            :label="t('hub.command')"
            :placeholder="t('hub.commandPlaceholder')"
            mono
            required
          />
          <AhTextarea
            v-model="serverFormArgsText"
            :label="t('hub.argsLabel')"
            placeholder="-m&#10;app.tools.demo_mcp_server"
            :rows="3"
            mono
          />
          <AhTextarea
            v-model="serverFormEnvText"
            :label="t('hub.envLabel')"
            placeholder="LOG_LEVEL=INFO"
            :rows="2"
            mono
          />
        </template>

        <template v-else>
          <AhInput
            v-model="serverFormUrl"
            :label="t('hub.endpointUrl')"
            placeholder="http://127.0.0.1:8000/mcp"
            mono
            required
          />
          <AhTextarea
            v-model="serverFormHeadersText"
            :label="t('hub.headersLabel')"
            placeholder="Authorization: Bearer ***"
            :rows="2"
            mono
          />
        </template>

        <AhSwitch v-model="serverFormEnabled" :label="t('common.enabled')" />

        <div class="mcp-modal-actions">
          <AhButton variant="ghost" @click="serverModalOpen = false">{{ t('common.cancel') }}</AhButton>
          <AhButton
            data-testid="mcp-server-save-btn"
            type="submit"
            variant="primary"
            :loading="savingServer"
          >
            {{ editingServerId ? t('hub.saveChanges') : t('hub.createServer') }}
          </AhButton>
        </div>
      </form>
    </AhModal>
  </div>
</template>

<style scoped>
.hub-view {
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
  max-width: 100%;
}

.hub-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
}

.hub-error-copy {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--status-error);
  min-width: 0;
}

.hub-tools-split {
  grid-template-columns: 320px minmax(0, 1fr);
  align-items: start;
}

.hub-mcp-split {
  grid-template-columns: 340px minmax(0, 1fr);
  align-items: start;
}

.hub-list-panel,
.hub-item-list,
.hub-runner-stack,
.hub-runner-section,
.mcp-subpane,
.mcp-discovered-list,
.mcp-resource-list,
.mcp-modal-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.hub-list-card,
.mcp-server-card,
.mcp-resource-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  text-align: left;
  transition: border-color 0.15s ease, background-color 0.15s ease;
  min-width: 0;
}

.mcp-server-card {
  cursor: pointer;
}

.hub-list-card:hover,
.mcp-server-card:hover {
  border-color: var(--border-strong);
  background-color: var(--bg-hover);
}

.hub-list-card.is-active,
.mcp-server-card.is-active {
  border-color: var(--accent-primary);
  background-color: var(--accent-primary-soft);
}

.hub-list-card-head,
.mcp-server-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.hub-list-card-desc {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.hub-section-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.hub-invoke-row {
  display: flex;
  justify-content: flex-start;
  gap: var(--space-2);
}

.hub-output-box {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.hub-output-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.mcp-server-title-row,
.mcp-server-badges,
.mcp-server-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.mcp-server-target {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.mcp-server-error,
.mcp-form-error {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
  color: var(--status-error);
  font-size: var(--text-xs);
}

.mcp-subpane {
  margin-top: var(--space-3);
}

.mcp-tools-grid {
  display: grid;
  grid-template-columns: minmax(0, 260px) minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.mcp-resource-card {
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
}

.mcp-resource-info {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  min-width: 0;
}

.mcp-resource-name {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.mcp-modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  padding-top: var(--space-2);
}

@media (max-width: 1023px) {
  .mcp-tools-grid {
    grid-template-columns: 1fr;
  }
}
</style>
