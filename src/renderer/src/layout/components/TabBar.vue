<template>
  <div ref="containerRef" class="tab-bar">
    <div
      v-for="(tab, index) in tabs"
      v-show="index < visibleCount"
      :key="tab.key"
      :class="['tab-item', { active: activeTab === tab.key }]"
      @click="handleTabClick(tab.key)"
    >
      <svg-icon :name="tab.icon" :size="20" />
      <span>{{ tab.label }}</span>
    </div>

    <el-dropdown v-if="overflowTabs.length > 0" trigger="hover" @command="handleTabClick">
      <div :class="['tab-item', 'more-tab', { active: isOverflowActive }]">
        <el-icon :size="16">
          <More />
        </el-icon>
      </div>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item v-for="tab in overflowTabs" :key="tab.key" :command="tab.key">
            <div class="overflow-item">
              <svg-icon :name="tab.icon" :size="16" />
              <span>{{ tab.label }}</span>
            </div>
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </div>

  <div ref="measureContainerRef" class="tab-measure" aria-hidden="true">
    <div
      v-for="(tab, index) in tabs"
      :key="tab.key"
      :ref="(el) => setMeasureRef(el, index)"
      class="tab-item"
    >
      <svg-icon :name="tab.icon" :size="20" />
      <span>{{ tab.label }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, computed, onMounted, onUnmounted, type ComponentPublicInstance } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { SvgIcon } from '@renderer/components'
import { useI18n } from 'vue-i18n'
import { More } from '@element-plus/icons-vue'

const GAP = 4
const MORE_BUTTON_WIDTH = 44
const MAX_MEASURE_RETRIES = 6

const { t, locale } = useI18n()

interface Tab {
  key: string
  label: string
  icon: any
  path: string
}

const router = useRouter()

const route = useRoute()
const tabs = computed<Tab[]>(() => [
  { key: 'cloud', label: t('layout.cloud'), icon: 'phone', path: '/cloud' },
  { key: 'host', label: t('layout.host'), icon: 'host', path: '/host' },
  { key: 'image', label: t('layout.image'), icon: 'image', path: '/image' },
  { key: 'proxy', label: t('layout.proxy'), icon: 'proxy', path: '/proxy' },
  { key: 'automation', label: t('layout.automation'), icon: 'automation', path: '/automation' },
  { key: 'aiAgent', label: t('layout.aiAgent'), icon: 'aiworkflow', path: '/ai-agent' }
])

const activeTab = ref('cloud')

// 监听路由变化
watch(
  () => route.path,
  (newPath: string) => {
    const tab = tabs.value.find((t) => newPath === t.path || newPath.startsWith(`${t.path}/`))
    activeTab.value = tab?.key ?? ''
  },
  { immediate: true }
)

const handleTabClick = (key: string) => {
  const tab = tabs.value.find((t) => t.key === key)
  if (tab) {
    router.push(tab.path)
  }
}

const containerRef = ref<HTMLElement>()
const measureContainerRef = ref<HTMLElement>()
const measureRefs: Array<HTMLElement | undefined> = []
const visibleCount = ref(tabs.value.length)

const setMeasureRef = (el: Element | ComponentPublicInstance | null, index: number) => {
  measureRefs[index] = el instanceof HTMLElement ? el : undefined
}

const readTabWidths = () =>
  tabs.value.map((_tab, index) => {
    const element = measureRefs[index]
    return element ? element.offsetWidth + GAP : 0
  })

const computeVisible = () => {
  const containerWidth = containerRef.value?.offsetWidth ?? 0
  const tabWidths = readTabWidths()

  if (
    containerWidth <= 0 ||
    tabWidths.length < tabs.value.length ||
    tabWidths.some((width) => width <= 0)
  ) {
    return false
  }

  const totalWidth = tabWidths.reduce((sum, width) => sum + width, 0)
  if (totalWidth <= containerWidth) {
    visibleCount.value = tabs.value.length
    return true
  }

  const availableWidth = containerWidth - MORE_BUTTON_WIDTH
  let usedWidth = 0
  let nextVisibleCount = 0

  for (const width of tabWidths) {
    if (usedWidth + width > availableWidth) {
      break
    }
    usedWidth += width
    nextVisibleCount += 1
  }

  visibleCount.value = Math.max(1, nextVisibleCount)
  return true
}

let animationFrameId: number | null = null

const scheduleComputeVisible = (attempt = 0) => {
  if (animationFrameId !== null) {
    cancelAnimationFrame(animationFrameId)
  }

  animationFrameId = requestAnimationFrame(() => {
    animationFrameId = null
    if (!computeVisible() && attempt < MAX_MEASURE_RETRIES) {
      scheduleComputeVisible(attempt + 1)
    }
  })
}

let resizeObserver: ResizeObserver | null = null
let mutationObserver: MutationObserver | null = null

onMounted(() => {
  if (containerRef.value) {
    resizeObserver = new ResizeObserver(() => scheduleComputeVisible())
    resizeObserver.observe(containerRef.value)
  }

  if (measureContainerRef.value) {
    mutationObserver = new MutationObserver(() => scheduleComputeVisible())
    mutationObserver.observe(measureContainerRef.value, {
      childList: true,
      subtree: true,
      characterData: true
    })
  }

  scheduleComputeVisible()
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  mutationObserver?.disconnect()

  if (animationFrameId !== null) {
    cancelAnimationFrame(animationFrameId)
  }
})

watch(locale, () => scheduleComputeVisible(), { flush: 'post' })

const overflowTabs = computed(() => tabs.value.slice(visibleCount.value))
const isOverflowActive = computed(() =>
  overflowTabs.value.some((tab) => tab.key === activeTab.value)
)
</script>

<style scoped>
.tab-bar {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 8px;
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.tab-measure {
  display: flex;
  position: fixed;
  top: -9999px;
  left: -9999px;
  visibility: hidden;
  pointer-events: none;
  gap: 4px;
}

.tab-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  cursor: pointer;
  border-radius: 4px;
  transition: all 0.3s;
  color: var(--el-text-color-regular);
  font-size: 14px;
  position: relative;
  white-space: nowrap;
  flex-shrink: 0;
}

.more-tab {
  padding: 8px 10px;
}

.overflow-item {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tab-item:hover {
  background-color: var(--el-bg-color-page);
  color: var(--el-color-primary);
}

.tab-item.active {
  color: var(--el-color-primary);
  font-weight: 500;
}

.tab-item.active::after {
  content: '';
  position: absolute;
  bottom: 0;
  left: 20%;
  right: 20%;
  height: 2px;
  background-color: var(--el-color-primary);
  border-radius: 2px 2px 0 0;
}

.tab-icon {
  font-size: 16px;
}
</style>
