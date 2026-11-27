<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { t } from '@/i18n';
import { useSystemStore } from '@/stores/system';
import AhToastContainer from '@/components/ui/AhToastContainer.vue';
import AppRail from './AppRail.vue';
import AppTopbar from './AppTopbar.vue';

const route = useRoute();
const systemStore = useSystemStore();

const isCompactDesktop = ref(false);
const isMobileViewport = ref(false);
const mobileRailOpen = ref(false);

let compactMql: MediaQueryList | null = null;
let mobileMql: MediaQueryList | null = null;

function syncFromInnerWidth(): void {
  if (typeof window === 'undefined' || typeof window.innerWidth !== 'number') return;
  isCompactDesktop.value = window.innerWidth >= 1024 && window.innerWidth <= 1279;
  isMobileViewport.value = window.innerWidth < 1024;
  if (!isMobileViewport.value) {
    mobileRailOpen.value = false;
  }
}

function syncFromMediaQueries(): void {
  if (compactMql && mobileMql) {
    isCompactDesktop.value = compactMql.matches;
    isMobileViewport.value = mobileMql.matches;
    if (!isMobileViewport.value) {
      mobileRailOpen.value = false;
    }
    return;
  }
  syncFromInnerWidth();
}

const isDesktopCollapsed = computed(
  () => !isMobileViewport.value && (isCompactDesktop.value || systemStore.railCollapsed),
);

const effectiveRailCollapsed = computed(
  () => !isMobileViewport.value && (isCompactDesktop.value || systemStore.railCollapsed),
);

watch(
  () => route.fullPath,
  () => {
    mobileRailOpen.value = false;
  },
);

function handleWindowKeydown(event: KeyboardEvent): void {
  if (mobileRailOpen.value && event.key === 'Escape') {
    mobileRailOpen.value = false;
  }
}

onMounted(() => {
  if (typeof window === 'undefined') return;

  if (typeof window.matchMedia === 'function') {
    compactMql = window.matchMedia('(min-width: 1024px) and (max-width: 1279px)');
    mobileMql = window.matchMedia('(max-width: 1023px)');
    compactMql.addEventListener?.('change', syncFromMediaQueries);
    mobileMql.addEventListener?.('change', syncFromMediaQueries);
  }

  if (typeof window.innerWidth === 'number' && window.innerWidth > 0) {
    syncFromInnerWidth();
  } else {
    syncFromMediaQueries();
  }
  window.addEventListener('resize', syncFromInnerWidth);
  window.addEventListener('keydown', handleWindowKeydown);
});

onBeforeUnmount(() => {
  compactMql?.removeEventListener?.('change', syncFromMediaQueries);
  mobileMql?.removeEventListener?.('change', syncFromMediaQueries);
  if (typeof window !== 'undefined') {
    window.removeEventListener('resize', syncFromInnerWidth);
    window.removeEventListener('keydown', handleWindowKeydown);
  }
});
</script>

<template>
  <div
    class="app-shell"
    :class="{
      'is-rail-collapsed': isDesktopCollapsed,
      'is-mobile-rail-open': mobileRailOpen,
    }"
    data-testid="app-shell"
  >
    <AppRail
      :collapsed="effectiveRailCollapsed"
      :mobile-open="mobileRailOpen"
      :is-mobile="isMobileViewport"
      :is-compact="isCompactDesktop"
      @close-mobile="mobileRailOpen = false"
    />

    <button
      v-if="isMobileViewport && mobileRailOpen"
      type="button"
      class="mobile-rail-backdrop"
      :aria-label="t('nav.closeNav')"
      @click="mobileRailOpen = false"
    />

    <AppTopbar
      :show-mobile-menu="isMobileViewport"
      :mobile-rail-open="mobileRailOpen"
      @toggle-mobile-rail="mobileRailOpen = !mobileRailOpen"
    />

    <main class="app-main">
      <slot>
        <router-view />
      </slot>
    </main>

    <AhToastContainer />
  </div>
</template>
