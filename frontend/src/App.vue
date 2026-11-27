<script setup lang="ts">
import { onMounted } from 'vue';
import AppShell from '@/components/layout/AppShell.vue';
import { useSystemStore } from '@/stores/system';

const systemStore = useSystemStore();

onMounted(() => {
  void systemStore.fetchAll();
});
</script>

<template>
  <div class="app-root">
    <AppShell>
      <router-view />
    </AppShell>
  </div>
</template>
