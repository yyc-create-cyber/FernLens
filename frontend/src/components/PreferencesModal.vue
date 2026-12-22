<script setup lang="ts">
import { NModal, NButton } from 'naive-ui'
import { useEditor, closePrefs } from '@/stores/editor'
import {
  THEME_LIST, themeId, setTheme, type ThemeMeta,
} from '@/lib/theme'
import { lang, setLang, t, type Lang } from '@/lib/i18n'
import Icon from '@/components/Icon'

const store = useEditor()

const LANGS: { id: Lang; labelKey: 'prefs.lang.zh' | 'prefs.lang.en'; badge: string }[] = [
  { id: 'zh', labelKey: 'prefs.lang.zh', badge: '中' },
  { id: 'en', labelKey: 'prefs.lang.en', badge: 'EN' },
]

function themeName(item: ThemeMeta): string {
  return lang.value === 'en' ? item.nameEn : item.nameZh
}
</script>

<template>
  <NModal :show="store.prefsOpen" @update:show="(v: boolean) => store.prefsOpen = v">
    <div class="prefs-modal glass-modal-surface" role="dialog" aria-modal="true">
      <header class="prefs-head">
        <h3>{{ t('prefs.title') }}</h3>
        <button type="button" class="mini square" :aria-label="t('prefs.close')" :title="t('prefs.close')" @click="closePrefs">
          <Icon name="close" :size="12" />
        </button>
      </header>
      <p class="prefs-sub">{{ t('prefs.subtitle') }}</p>

      <div class="prefs-section">
        <div class="block-title">{{ t('prefs.themeLabel') }}</div>
        <div class="theme-grid">
          <button
            v-for="item in THEME_LIST"
            :key="item.id"
            type="button"
            class="theme-card"
            :class="{ active: themeId === item.id }"
            @click="setTheme(item.id)"
          >
            <div
              class="theme-preview"
              :style="{ background: item.preview.canvas, color: item.preview.textColor }"
            >
              <div class="pv-top" :style="{ background: item.preview.bar }">
                <span class="pv-dot" :style="{ background: item.preview.accent }" />
                <span class="pv-tab" :style="{ background: item.preview.tabActive }" />
              </div>
              <div class="pv-body">
                <div class="pv-canvas" />
                <div class="pv-side" :style="{ background: item.preview.surface }">
                  <span class="pv-line" :style="{ background: item.preview.accent }" />
                  <span class="pv-line short" :style="{ background: item.preview.textColor }" />
                </div>
              </div>
            </div>
            <div class="theme-meta">
              <div class="theme-name">
                <span>{{ themeName(item) }}</span>
                <Icon v-if="themeId === item.id" name="check" :size="13" class="theme-check" />
              </div>
              <div class="theme-desc">{{ t(`prefs.theme.${item.id}.desc` as any) }}</div>
            </div>
          </button>
        </div>
      </div>

      <div class="prefs-section">
        <div class="block-title">{{ t('prefs.langLabel') }}</div>
        <div class="lang-row">
          <button
            v-for="item in LANGS"
            :key="item.id"
            type="button"
            class="lang-btn"
            :class="{ active: lang === item.id }"
            @click="setLang(item.id)"
          >
            <span class="lang-badge num">{{ item.badge }}</span>
            <span>{{ t(item.labelKey) }}</span>
          </button>
        </div>
      </div>

      <div class="prefs-footer">
        <NButton type="primary" size="small" @click="closePrefs">{{ t('prefs.close') }}</NButton>
      </div>
    </div>
  </NModal>
</template>

<style scoped>
.prefs-modal {
  width: min(640px, 94vw);
  max-height: 88vh;
  overflow-y: auto;
  border-radius: var(--r-3);
  padding: 18px 20px 16px;
}
.prefs-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}
.prefs-head h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--ink-primary);
}
.prefs-sub {
  margin: 0 0 16px;
  font-size: 12px;
  color: var(--ink-secondary);
}
.prefs-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
}
.theme-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.theme-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: var(--r-2);
  border: 1px solid var(--border-default);
  background: var(--bg-surface-subtle);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.14s var(--ease), background-color 0.14s var(--ease);
}
.theme-card:hover {
  border-color: var(--accent-line);
  background: var(--bg-hover);
}
.theme-card.active {
  border-color: var(--accent-primary);
  background: var(--accent-soft);
}
.theme-preview {
  height: 62px;
  border-radius: var(--r-1);
  overflow: hidden;
  border: 1px solid var(--border-default);
  display: flex;
  flex-direction: column;
}
.pv-top {
  height: 15px;
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 0 6px;
  border-bottom: 1px solid rgba(128, 128, 128, 0.18);
}
.pv-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
}
.pv-tab {
  width: 34px;
  height: 9px;
  border-radius: 2px;
}
.pv-body {
  flex: 1;
  display: flex;
}
.pv-canvas {
  flex: 1;
}
.pv-side {
  width: 40px;
  padding: 7px 6px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  border-left: 1px solid rgba(128, 128, 128, 0.18);
}
.pv-line {
  height: 3px;
  border-radius: 2px;
  opacity: 0.85;
}
.pv-line.short {
  width: 65%;
  opacity: 0.35;
}
.theme-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.theme-name {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink-primary);
}
.theme-check {
  color: var(--accent-primary);
}
.theme-desc {
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--ink-secondary);
}
.lang-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.lang-btn {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border-radius: var(--r-2);
  border: 1px solid var(--border-default);
  background: var(--bg-surface-subtle);
  color: var(--ink-secondary);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.14s var(--ease), background-color 0.14s var(--ease), color 0.14s var(--ease);
}
.lang-btn:hover {
  border-color: var(--accent-line);
  color: var(--ink-primary);
}
.lang-btn.active {
  border-color: var(--accent-primary);
  background: var(--accent-soft);
  color: var(--ink-primary);
}
.lang-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 20px;
  border-radius: var(--r-1);
  background: var(--bg-active);
  color: var(--ink-primary);
  font-size: 11px;
  font-weight: 600;
}
.prefs-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  padding-top: 12px;
  border-top: 1px solid var(--border-subtle);
}
</style>
