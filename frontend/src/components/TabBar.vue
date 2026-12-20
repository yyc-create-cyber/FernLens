<script setup lang="ts">
/** 顶栏上方的多标签页条：每个标签页独立管理各自的照片或视频素材，互相不打扰。 */
import Icon from '@/components/Icon'
import { tx } from '@/lib/i18n'
import {
  useEditor, createWorkspaceTab, switchWorkspaceTab, closeWorkspaceTab,
} from '@/stores/editor'
import type { WorkspaceTab } from '@/stores/editor'

const store = useEditor()

function tabLabel(item: WorkspaceTab, index: number): string {
  if (item.title) return item.title
  return tx(`工作区 ${index + 1}`, `Workspace ${index + 1}`)
}

function mediaBadge(item: WorkspaceTab): string {
  if (item.mediaType === 'video') return tx('视频', 'VID')
  if (item.mediaType === 'photo') return tx('照片', 'IMG')
  return ''
}
</script>

<template>
  <div class="tabbar" role="tablist" :aria-label="tx('工作区标签页', 'Workspace Tabs')">
    <div class="tab-scroll">
      <div
        v-for="(item, idx) in store.tabs"
        :key="item.id"
        class="wtab"
        :class="{ active: item.id === store.activeTabId, [item.mediaType]: true }"
        role="tab"
        :aria-selected="item.id === store.activeTabId"
        :title="tabLabel(item, idx)"
        @click="switchWorkspaceTab(item.id)"
      >
        <Icon
          :name="item.mediaType === 'video' ? 'film' : 'image'"
          :size="12"
          class="wtab-ico"
        />
        <span v-if="mediaBadge(item)" class="wtab-badge">{{ mediaBadge(item) }}</span>
        <span class="wtab-title">{{ tabLabel(item, idx) }}</span>
        <button
          type="button"
          class="wtab-close"
          :title="store.tabs.length > 1 ? tx('关闭标签页', 'Close Tab') : tx('清空当前标签页', 'Reset Tab')"
          @click.stop="closeWorkspaceTab(item.id)"
        >
          <Icon name="close" :size="10" />
        </button>
      </div>

      <button
        type="button"
        class="wtab-add"
        :title="tx('新建标签页（可独立导入照片或视频）', 'New Tab (independent photo or video workspace)')"
        @click="createWorkspaceTab()"
      >
        <Icon name="plus" :size="12" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.tabbar {
  flex: none;
  display: flex;
  align-items: flex-end;
  height: 31px;
  padding: 3px 8px 0;
  background: var(--panel-2);
  border-bottom: 1px solid var(--line);
  user-select: none;
  z-index: 42;
}

.tab-scroll {
  display: flex;
  align-items: flex-end;
  gap: 3px;
  min-width: 0;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
}
.tab-scroll::-webkit-scrollbar { display: none; }

.wtab {
  position: relative;
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 196px;
  min-width: 108px;
  height: 27px;
  padding: 0 7px 0 9px;
  border-radius: 7px 7px 0 0;
  border: 1px solid transparent;
  border-bottom: 0;
  background: var(--surface-1);
  color: var(--text-3);
  font-size: 11.5px;
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease), border-color 0.14s var(--ease);
}

.wtab:hover {
  background: var(--surface-2);
  color: var(--text-2);
}

.wtab.active {
  background: var(--glass-bg);
  color: var(--text);
  font-weight: 500;
  border-color: var(--glass-border);
  box-shadow: inset 0 2px 0 var(--accent);
}

.wtab-ico {
  opacity: 0.75;
  flex: none;
}
.wtab.video .wtab-ico {
  color: var(--accent);
  opacity: 1;
}

.wtab-badge {
  flex: none;
  padding: 0 4px;
  height: 15px;
  line-height: 15px;
  border-radius: 4px;
  font-size: 9.5px;
  font-weight: 600;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.wtab-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wtab-close {
  flex: none;
  width: 16px;
  height: 16px;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-3);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  opacity: 0.65;
  transition: background 0.12s var(--ease), color 0.12s var(--ease), opacity 0.12s var(--ease);
}
.wtab:hover .wtab-close,
.wtab.active .wtab-close {
  opacity: 1;
}
.wtab-close:hover {
  background: rgba(248, 113, 113, 0.18);
  color: var(--danger);
}

.wtab-add {
  flex: none;
  width: 24px;
  height: 24px;
  margin-bottom: 2px;
  margin-left: 2px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-3);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background 0.12s var(--ease), color 0.12s var(--ease);
}
.wtab-add:hover {
  background: var(--surface-2);
  color: var(--text);
}
</style>
