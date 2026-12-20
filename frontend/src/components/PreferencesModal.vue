<script setup lang="ts">
import { NModal, NButton } from 'naive-ui'
import { useEditor, closePrefs } from '@/stores/editor'
import {
  THEME_LIST, themeFamily, effectiveMode, supportsModeSwitch,
  setThemeFamily, setThemeMode, type ThemeMeta,
} from '@/lib/theme'
import { lang, setLang, t, tx, type Lang } from '@/lib/i18n'
import Icon from '@/components/Icon'

const store = useEditor()

const LANGS: { id: Lang; labelKey: 'prefs.lang.zh' | 'prefs.lang.en'; badge: string }[] = [
  { id: 'zh', labelKey: 'prefs.lang.zh', badge: '中' },
  { id: 'en', labelKey: 'prefs.lang.en', badge: 'EN' },
]

function previewOf(item: ThemeMeta) {
  const mode = item.supportsModes ? effectiveMode.value : (item.fixedMode ?? 'dark')
  return item.preview[mode]
}
</script>

<template>
  <NModal :show="store.prefsOpen" @update:show="(v: boolean) => store.prefsOpen = v">
    <div class="prefs-modal glass-modal-surface" role="dialog" aria-modal="true">
      <header class="prefs-head">
        <h3>{{ t('prefs.title') }}</h3>
        <button type="button" class="mini square" :title="t('prefs.close')" @click="closePrefs">
          <Icon name="close" :size="12" />
        </button>
      </header>
      <p class="prefs-sub">{{ t('prefs.subtitle') }}</p>

      <div class="prefs-section">
        <div class="block-title">{{ t('prefs.themeLabel') }}</div>
        <div class="theme-grid">
          <button
            v-for="item in THEME_LIST"
            :key="item.family"
            type="button"
            class="theme-card"
            :class="{ active: themeFamily === item.family }"
            @click="setThemeFamily(item.family)"
          >
            <div
              class="theme-preview"
              :style="{ background: previewOf(item).canvas, color: previewOf(item).textColor }"
            >
              <div
                class="pv-top"
                :style="{ background: previewOf(item).bar, backdropFilter: previewOf(item).blur ? 'blur(8px)' : 'none' }"
              >
                <span class="pv-dot" :style="{ background: previewOf(item).accent }" />
                <span class="pv-pill" :style="{ background: previewOf(item).textColor }" />
              </div>
              <div class="pv-body">
                <div class="pv-canvas" />
                <div
                  class="pv-side"
                  :style="{ background: previewOf(item).bar, backdropFilter: previewOf(item).blur ? 'blur(8px)' : 'none' }"
                >
                  <span class="pv-line" :style="{ background: previewOf(item).accent }" />
                  <span class="pv-line short" :style="{ background: previewOf(item).textColor }" />
                </div>
              </div>
            </div>
            <div class="theme-meta">
              <div class="theme-name">
                <Icon v-if="themeFamily === item.family" name="ai" :size="12" />
                <span>{{ item.name }}</span>
                <span v-if="item.supportsModes" class="mode-tag">D/L</span>
              </div>
              <div class="theme-desc">{{ t(`prefs.theme.${item.family}.desc` as any) }}</div>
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

      <!-- 主题弹窗底部：深浅色调节入口（若当前主题不支持深浅色则显示为灰色禁用） -->
      <div class="prefs-footer">
        <div
          class="mode-switch-box"
          :class="{ disabled: !supportsModeSwitch }"
          :title="supportsModeSwitch ? t('prefs.modeLabel') : t('prefs.modeUnsupported')"
        >
          <span class="mode-label">{{ t('prefs.modeLabel') }}</span>
          <div class="mode-seg">
            <button
              type="button"
              class="mode-btn"
              :class="{ on: supportsModeSwitch && effectiveMode === 'dark' }"
              :disabled="!supportsModeSwitch"
              @click="setThemeMode('dark')"
            >
              <Icon name="moon" :size="12" />
              <span>{{ tx('深色', 'Dark') }}</span>
            </button>
            <button
              type="button"
              class="mode-btn"
              :class="{ on: supportsModeSwitch && effectiveMode === 'light' }"
              :disabled="!supportsModeSwitch"
              @click="setThemeMode('light')"
            >
              <Icon name="sun" :size="12" />
              <span>{{ tx('浅色', 'Light') }}</span>
            </button>
          </div>
        </div>
        <NButton type="primary" size="small" @click="closePrefs">{{ t('prefs.close') }}</NButton>
      </div>
    </div>
  </NModal>
</template>

<style scoped>
.prefs-modal {
  width: min(620px, 94vw);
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
  margin-bottom: 6px;
}
.prefs-head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.prefs-sub {
  margin: 0 0 14px;
  font-size: 11.5px;
  color: var(--text-3);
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
  gap: 9px;
}
.theme-card {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 8px;
  border-radius: 10px;
  border: 1.5px solid var(--line-2);
  background: var(--surface-1);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s var(--ease), transform 0.16s var(--ease), background 0.16s var(--ease);
}
.theme-card:hover {
  border-color: var(--accent-line);
  background: var(--surface-2);
}
.theme-card.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: 0 0 0 1px var(--accent-line);
}
.theme-preview {
  height: 58px;
  border-radius: 7px;
  overflow: hidden;
  border: 1px solid var(--line-2);
  display: flex;
  flex-direction: column;
}
.pv-top {
  height: 13px;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 6px;
  border-bottom: 1px solid rgba(128, 128, 128, 0.22);
}
.pv-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
}
.pv-pill {
  width: 24px;
  height: 3px;
  border-radius: 99px;
  opacity: 0.45;
}
.pv-body {
  flex: 1;
  display: flex;
}
.pv-canvas {
  flex: 1;
}
.pv-side {
  width: 32px;
  padding: 6px 5px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  border-left: 1px solid rgba(128, 128, 128, 0.22);
}
.pv-line {
  height: 3px;
  border-radius: 99px;
  opacity: 0.8;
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
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}
.mode-tag {
  margin-left: auto;
  padding: 0 5px;
  height: 15px;
  line-height: 15px;
  border-radius: 4px;
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 9px;
  font-weight: 600;
}
.theme-desc {
  font-size: 10px;
  line-height: 1.35;
  color: var(--text-3);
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
  padding: 9px 12px;
  border-radius: 9px;
  border: 1.5px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.16s var(--ease);
}
.lang-btn:hover {
  border-color: var(--accent-line);
  color: var(--text);
}
.lang-btn.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--text);
}
.lang-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 22px;
  border-radius: 5px;
  background: var(--surface-3);
  color: var(--text);
  font-size: 11px;
  font-weight: 700;
}
.prefs-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.mode-switch-box {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.mode-switch-box.disabled {
  opacity: 0.42;
  filter: grayscale(1);
}
.mode-label {
  font-size: 11.5px;
  font-weight: 500;
  color: var(--text-2);
}
.mode-switch-box.disabled .mode-label {
  color: var(--text-3);
}
.mode-seg {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border-radius: 7px;
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--line-2);
}
.mode-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 10px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-3);
  font-size: 11px;
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}
.mode-btn:hover:not(:disabled) {
  color: var(--text);
  background: var(--surface-2);
}
.mode-btn.on {
  background: var(--accent);
  color: #ffffff;
  font-weight: 600;
}
.mode-btn:disabled {
  cursor: not-allowed;
  color: var(--text-3);
}
</style>
