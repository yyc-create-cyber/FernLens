<script setup lang="ts">
/** 顶栏同行多标签页条：简洁矩形标签页，每个标签页独立管理照片或视频素材。 */
import Icon from '@/components/Icon'
import { tx } from '@/lib/i18n'
import {
  useEditor, createWorkspaceTab, switchWorkspaceTab, closeWorkspaceTab,
} from '@/stores/editor'
import type { WorkspaceTab } from '@/stores/editor'

const store = useEditor()

function tabLabel(item: WorkspaceTab, index: number): string {
  if (item.title) return item.title
  return tx(`标签页 ${index + 1}`, `Tab ${index + 1}`)
}

function mediaBadge(item: WorkspaceTab): string {
  if (item.mediaType === 'video') return tx('视频', 'VID')
  if (item.mediaType === 'photo') return tx('照片', 'IMG')
  return ''
}
</script>

<template>
  <div class="tabbar" role="tablist" :aria-label="tx('标签页', 'Tabs')">
    <div class="tab-scroll">
      <div
        v-for="(item, idx) in store.tabs"
        :key="item.id"
        class="wtab"
        :class="{ active: item.id === store.activeTabId, [item.mediaType]: true }"
        role="tab"
        tabindex="0"
        :aria-selected="item.id === store.activeTabId"
        :title="tabLabel(item, idx)"
        @click="switchWorkspaceTab(item.id)"
        @keydown.enter.prevent="switchWorkspaceTab(item.id)"
        @keydown.space.prevent="switchWorkspaceTab(item.id)"
      >
        <Icon
          :name="item.mediaType === 'video' ? 'film' : 'image'"
          :size="13"
          :stroke="1.5"
          class="wtab-ico"
        />
        <span class="wtab-title">{{ tabLabel(item, idx) }}</span>
        <span v-if="mediaBadge(item)" class="wtab-badge">{{ mediaBadge(item) }}</span>
        <button
          type="button"
          class="wtab-close"
          :aria-label="store.tabs.length > 1 ? tx('关闭标签页', 'Close Tab') : tx('清空当前标签页', 'Reset Tab')"
          :title="store.tabs.length > 1 ? tx('关闭标签页', 'Close Tab') : tx('清空当前标签页', 'Reset Tab')"
          @click.stop="closeWorkspaceTab(item.id)"
        >
          <Icon name="close" :size="11" />
        </button>
      </div>
    </div>

    <button
      type="button"
      class="wtab-add"
      :aria-label="tx('新建标签页', 'New Tab')"
      :title="tx('新建标签页（Ctrl+T）', 'New Tab (Ctrl+T)')"
      @click="createWorkspaceTab()"
    >
      <Icon name="plus" :size="14" :stroke="1.6" />
    </button>
  </div>
</template>

<style scoped>
.tabbar {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  flex: 0 1 auto;
  height: 100%;
  user-select: none;
}

.tab-scroll {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
}
.tab-scroll::-webkit-scrollbar { display: none; }

.wtab {
  -webkit-app-region: no-drag;
  position: relative;
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-width: 120px;
  max-width: 210px;
  height: 28px;
  padding: 0 8px 0 10px;
  border-radius: 5px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--ink-secondary);
  font-size: 12.5px;
  font-weight: 400;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), color 0.14s var(--ease);
}

.wtab:hover {
  background: var(--bg-hover);
  color: var(--ink-primary);
}

.wtab.active {
  background: var(--bg-active);
  color: var(--ink-primary);
  font-weight: 500;
}

.wtab-ico {
  flex: none;
  color: var(--ink-secondary);
  opacity: 0.85;
}
.wtab.active .wtab-ico {
  color: var(--ink-primary);
  opacity: 0.9;
}
.wtab.video .wtab-ico {
  color: var(--accent-primary);
  opacity: 1;
}

.wtab-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wtab-badge {
  flex: none;
  padding: 0 5px;
  height: 16px;
  line-height: 16px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 500;
  background: var(--surface-2);
  color: var(--ink-secondary);
}

.wtab-close {
  -webkit-app-region: no-drag;
  flex: none;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--ink-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  opacity: 0;
  transition: background-color 0.12s var(--ease), color 0.12s var(--ease), opacity 0.12s var(--ease);
}
.wtab:hover .wtab-close,
.wtab.active .wtab-close,
.wtab:focus-within .wtab-close {
  opacity: 0.85;
}
.wtab-close:hover {
  opacity: 1;
  background: var(--surface-3);
  color: var(--ink-primary);
}

.wtab-add {
  -webkit-app-region: no-drag;
  flex: none;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--ink-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), color 0.14s var(--ease);
}
.wtab-add:hover {
  background: var(--bg-hover);
  color: var(--ink-primary);
}
</style>
