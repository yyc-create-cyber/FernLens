<script setup lang="ts">
/** 统一单行顶栏：左侧菜单选项（应用 / 文件 / 视图 / 图片调整 / AI功能）+ 同行简洁矩形工作区标签页 + 右侧外观入口。
 *  支持点击展开、展开状态下悬停无缝切换菜单、二级子菜单与 Esc/外部点击关闭。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from '@/components/Icon'
import TabBar from '@/components/TabBar.vue'
import { lang, setLang, t, tx } from '@/lib/i18n'
import {
  THEME_LIST, themeId, currentThemeMeta, setTheme, type ThemeMeta,
} from '@/lib/theme'
import { openExternalUrl } from '@/api/client'
import {
  useEditor, aiConfigured, openAiChat, openAiSettings, openAiStudio,
  openPrefs, openSidebarSection, setShowHistogram, setSidebarPosition, toggleBlackwhite,
  triggerZoom, createWorkspaceTab, exportBurnedVideo,
  enterCrop, rotate90, rotate180, flipImage, type SidebarPosition,
} from '@/stores/editor'

const emit = defineEmits<{
  open: []
  openVideo: []
  save: []
  saveAs: [format: 'png' | 'jpg' | 'webp']
}>()

const store = useEditor()
const barEl = ref<HTMLElement | null>(null)

type MenuKey = 'app' | 'file' | 'view' | 'adjust' | 'ai'
const openMenu = ref<MenuKey | null>(null)
const openSub = ref<string | null>(null)

const blackwhite = computed(() => store.adjustments.blackwhite > 0)
const isVideo = computed(() => store.mediaType === 'video')
const isPhoto = computed(() => store.mediaType === 'photo')

const SIDEBAR_POSITIONS: { id: SidebarPosition; zh: string; en: string }[] = [
  { id: 'left', zh: '左侧', en: 'Left' },
  { id: 'right', zh: '右侧', en: 'Right' },
  { id: 'bottom', zh: '下部', en: 'Bottom' },
]

function sidebarPosLabel(pos: SidebarPosition): string {
  const hit = SIDEBAR_POSITIONS.find((p) => p.id === pos)
  return hit ? tx(hit.zh, hit.en) : tx('右侧', 'Right')
}

function themeLabel(meta: ThemeMeta): string {
  return lang.value === 'en' ? meta.nameEn : meta.nameZh
}

function toggleMenu(key: MenuKey): void {
  if (openMenu.value === key) {
    closeAll()
  } else {
    openMenu.value = key
    openSub.value = null
  }
}

function onMenuHover(key: MenuKey): void {
  if (openMenu.value && openMenu.value !== key) {
    openMenu.value = key
    openSub.value = null
  }
}

function closeAll(): void {
  openMenu.value = null
  openSub.value = null
}

function runAndClose(fn: () => void): void {
  closeAll()
  fn()
}

function openGithub(): void {
  runAndClose(() => openExternalUrl('https://github.com/yyc-create-cyber/FernLens'))
}

function onDocPointerDown(e: PointerEvent): void {
  if (!openMenu.value) return
  const target = e.target as Node | null
  if (barEl.value && target && !barEl.value.contains(target)) {
    closeAll()
  }
}

function onDocKeyDown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && openMenu.value) {
    e.stopPropagation()
    closeAll()
  }
}

onMounted(() => {
  window.addEventListener('pointerdown', onDocPointerDown, true)
  window.addEventListener('keydown', onDocKeyDown, true)
})

onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', onDocPointerDown, true)
  window.removeEventListener('keydown', onDocKeyDown, true)
})
</script>

<template>
  <header ref="barEl" class="topbar" role="menubar">
    <div class="menu-group">
      <!-- 1. 应用 -->
      <div class="menu-root" :class="{ open: openMenu === 'app' }">
        <button
          type="button"
          class="menu-trigger app-trigger"
          :aria-expanded="openMenu === 'app'"
          @click="toggleMenu('app')"
          @mouseenter="onMenuHover('app')"
        >
          <svg class="app-mark" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.6" />
            <path d="M12 3v9M20.4 7.5 12 12M20.4 16.5 12 12M12 21v-9M3.6 16.5 12 12M3.6 7.5 12 12"
                  stroke="currentColor" stroke-width="1.25" stroke-linecap="round" />
          </svg>
          <span>{{ tx('应用', 'App') }}</span>
        </button>

        <div v-if="openMenu === 'app'" class="menu-popup" role="menu">
          <div
            class="menu-item has-sub"
            @mouseenter="openSub = 'app-theme'"
            @click.stop="openSub = openSub === 'app-theme' ? null : 'app-theme'"
          >
            <span class="mi-check" />
            <span class="mi-label">{{ tx('主题风格', 'Theme') }}</span>
            <span class="mi-sub-val">{{ themeLabel(currentThemeMeta) }}</span>
            <span class="mi-arrow">›</span>

            <!-- 四套主题切换子菜单 -->
            <div v-if="openSub === 'app-theme'" class="menu-subpopup theme-popup" role="menu" @click.stop>
              <button
                v-for="item in THEME_LIST"
                :key="item.id"
                type="button"
                class="menu-item"
                @click="runAndClose(() => setTheme(item.id))"
              >
                <span class="mi-check">{{ themeId === item.id ? '✓' : '' }}</span>
                <span
                  class="theme-swatch"
                  :style="{ background: item.preview.canvas, borderColor: item.preview.accent }"
                />
                <span class="mi-label">{{ themeLabel(item) }}</span>
              </button>

              <div class="menu-sep" />

              <button type="button" class="menu-item" @click="runAndClose(() => openPrefs())">
                <span class="mi-check" />
                <span class="mi-label">{{ tx('主题预览窗口…', 'Theme Preview…') }}</span>
              </button>
            </div>
          </div>

          <div
            class="menu-item has-sub"
            @mouseenter="openSub = 'app-lang'"
            @click.stop="openSub = openSub === 'app-lang' ? null : 'app-lang'"
          >
            <span class="mi-check" />
            <span class="mi-label">{{ tx('语言', 'Language') }}</span>
            <span class="mi-sub-val">{{ lang === 'zh' ? '简体中文' : 'English' }}</span>
            <span class="mi-arrow">›</span>

            <div v-if="openSub === 'app-lang'" class="menu-subpopup" role="menu">
              <button type="button" class="menu-item" @click="runAndClose(() => setLang('zh'))">
                <span class="mi-check">{{ lang === 'zh' ? '✓' : '' }}</span>
                <span class="mi-label">简体中文</span>
              </button>
              <button type="button" class="menu-item" @click="runAndClose(() => setLang('en'))">
                <span class="mi-check">{{ lang === 'en' ? '✓' : '' }}</span>
                <span class="mi-label">English</span>
              </button>
            </div>
          </div>

          <button type="button" class="menu-item" @click="runAndClose(() => openPrefs())">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('外观与偏好设置…', 'Appearance & Preferences…') }}</span>
          </button>

          <div class="menu-sep" />

          <button type="button" class="menu-item" @click="openGithub">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('前往 GitHub 仓库', 'GitHub Repository') }}</span>
            <span class="mi-kbd">↗</span>
          </button>
        </div>
      </div>

      <!-- 2. 文件 -->
      <div class="menu-root" :class="{ open: openMenu === 'file' }">
        <button
          type="button"
          class="menu-trigger"
          :aria-expanded="openMenu === 'file'"
          @click="toggleMenu('file')"
          @mouseenter="onMenuHover('file')"
        >
          {{ tx('文件', 'File') }}
        </button>

        <div v-if="openMenu === 'file'" class="menu-popup" role="menu">
          <button type="button" class="menu-item" @click="runAndClose(() => void createWorkspaceTab())">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('新建标签页', 'New Tab') }}</span>
            <span class="mi-kbd">Ctrl+T</span>
          </button>

          <div class="menu-sep" />

          <button
            type="button"
            class="menu-item"
            :disabled="isVideo"
            :title="isVideo ? tx('当前标签页已导入视频，请新建标签页后再导入照片', 'Tab has videos; open a new tab for photos') : ''"
            @click="runAndClose(() => emit('open'))"
          >
            <span class="mi-check" />
            <span class="mi-label">{{ tx('导入照片…', 'Import Photos…') }}</span>
            <span class="mi-kbd">Ctrl+O</span>
          </button>

          <button
            type="button"
            class="menu-item"
            :disabled="isPhoto"
            :title="isPhoto ? tx('当前标签页已导入照片，请新建标签页后再导入视频', 'Tab has photos; open a new tab for videos') : ''"
            @click="runAndClose(() => emit('openVideo'))"
          >
            <span class="mi-check" />
            <span class="mi-label">{{ tx('导入视频…', 'Import Video…') }}</span>
          </button>

          <div class="menu-sep" />

          <template v-if="isVideo">
            <button
              type="button"
              class="menu-item"
              :disabled="!store.loaded || store.videoExporting"
              @click="runAndClose(() => void exportBurnedVideo())"
            >
              <span class="mi-check" />
              <span class="mi-label">{{ tx('烧入 LUT 并导出视频…', 'Burn LUT & Export Video…') }}</span>
            </button>
          </template>
          <template v-else>
            <button
              type="button"
              class="menu-item"
              :disabled="!store.loaded"
              @click="runAndClose(() => emit('save'))"
            >
              <span class="mi-check" />
              <span class="mi-label">{{ tx('保存', 'Save') }}</span>
              <span class="mi-kbd">Ctrl+S</span>
            </button>

            <div
              class="menu-item has-sub"
              :class="{ disabled: !store.loaded }"
              @mouseenter="store.loaded && (openSub = 'file-saveas')"
              @click.stop="store.loaded && (openSub = openSub === 'file-saveas' ? null : 'file-saveas')"
            >
              <span class="mi-check" />
              <span class="mi-label">{{ tx('另存为', 'Save As') }}</span>
              <span class="mi-arrow">›</span>

              <div v-if="store.loaded && openSub === 'file-saveas'" class="menu-subpopup" role="menu">
                <button type="button" class="menu-item" @click="runAndClose(() => emit('saveAs', 'png'))">
                  <span class="mi-check" />
                  <span class="mi-label">{{ tx('PNG（无损）', 'PNG (Lossless)') }}</span>
                </button>
                <button type="button" class="menu-item" @click="runAndClose(() => emit('saveAs', 'jpg'))">
                  <span class="mi-check" />
                  <span class="mi-label">{{ tx('JPEG（质量 95）', 'JPEG (95%)') }}</span>
                </button>
                <button type="button" class="menu-item" @click="runAndClose(() => emit('saveAs', 'webp'))">
                  <span class="mi-check" />
                  <span class="mi-label">WebP</span>
                </button>
              </div>
            </div>
          </template>
        </div>
      </div>

      <!-- 3. 视图 -->
      <div class="menu-root" :class="{ open: openMenu === 'view' }">
        <button
          type="button"
          class="menu-trigger"
          :aria-expanded="openMenu === 'view'"
          @click="toggleMenu('view')"
          @mouseenter="onMenuHover('view')"
        >
          {{ tx('视图', 'View') }}
        </button>

        <div v-if="openMenu === 'view'" class="menu-popup" role="menu">
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('fit'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('适应窗口', 'Fit to Window') }}</span>
            <span class="mi-kbd">0</span>
          </button>
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('one'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('实际大小 (100%)', 'Actual Size (100%)') }}</span>
            <span class="mi-kbd">1</span>
          </button>
          <div class="menu-sep" />
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('in'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('放大', 'Zoom In') }}</span>
            <span class="mi-kbd">+</span>
          </button>
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('out'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('缩小', 'Zoom Out') }}</span>
            <span class="mi-kbd">-</span>
          </button>
          <div class="menu-sep" />
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('pct', 50))">
            <span class="mi-check" />
            <span class="mi-label">50%</span>
          </button>
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('pct', 100))">
            <span class="mi-check" />
            <span class="mi-label">100%</span>
          </button>
          <button type="button" class="menu-item" :disabled="!store.loaded" @click="runAndClose(() => triggerZoom('pct', 200))">
            <span class="mi-check" />
            <span class="mi-label">200%</span>
          </button>
          <div class="menu-sep" />
          <button
            type="button"
            class="menu-item"
            @click="runAndClose(() => setShowHistogram(!store.showHistogram))"
          >
            <span class="mi-check">{{ store.showHistogram ? '✓' : '' }}</span>
            <span class="mi-label">{{ tx('显示直方图', 'Show Histogram') }}</span>
          </button>

          <div
            class="menu-item has-sub"
            @mouseenter="openSub = 'view-sidebar-pos'"
            @click.stop="openSub = openSub === 'view-sidebar-pos' ? null : 'view-sidebar-pos'"
          >
            <span class="mi-check" />
            <span class="mi-label">{{ tx('边栏位置', 'Panel Position') }}</span>
            <span class="mi-sub-val">{{ sidebarPosLabel(store.sidebarPosition) }}</span>
            <span class="mi-arrow">›</span>

            <div v-if="openSub === 'view-sidebar-pos'" class="menu-subpopup" role="menu" @click.stop>
              <button
                v-for="pos in SIDEBAR_POSITIONS"
                :key="pos.id"
                type="button"
                class="menu-item"
                @click="runAndClose(() => setSidebarPosition(pos.id))"
              >
                <span class="mi-check">{{ store.sidebarPosition === pos.id ? '✓' : '' }}</span>
                <span class="mi-label">{{ tx(pos.zh, pos.en) }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- 4. 图片调整 -->
      <div class="menu-root" :class="{ open: openMenu === 'adjust' }">
        <button
          type="button"
          class="menu-trigger"
          :aria-expanded="openMenu === 'adjust'"
          @click="toggleMenu('adjust')"
          @mouseenter="onMenuHover('adjust')"
        >
          {{ tx('图片调整', 'Adjustments') }}
        </button>

        <div v-if="openMenu === 'adjust'" class="menu-popup" role="menu">
          <button
            type="button"
            class="menu-item"
            :disabled="!store.loaded || isVideo"
            :title="isVideo ? tx('视频编辑时裁剪不可用', 'Crop is unavailable in video mode') : ''"
            @click="runAndClose(() => enterCrop())"
          >
            <span class="mi-check">{{ store.editMode === 'crop' ? '✓' : '' }}</span>
            <span class="mi-label">{{ tx('裁切与拉直…', 'Crop & Straighten…') }}</span>
            <span class="mi-kbd">C</span>
          </button>

          <div
            class="menu-item has-sub"
            :class="{ disabled: !store.loaded || isVideo }"
            @mouseenter="store.loaded && !isVideo && (openSub = 'adjust-rotate')"
            @click.stop="store.loaded && !isVideo && (openSub = openSub === 'adjust-rotate' ? null : 'adjust-rotate')"
          >
            <span class="mi-check" />
            <span class="mi-label">{{ tx('旋转与翻转', 'Rotate & Flip') }}</span>
            <span class="mi-arrow">›</span>

            <div v-if="store.loaded && !isVideo && openSub === 'adjust-rotate'" class="menu-subpopup" role="menu">
              <button type="button" class="menu-item" @click="runAndClose(() => void rotate90(false))">
                <span class="mi-check" />
                <span class="mi-label">{{ tx('向左旋转 90°', 'Rotate 90° Left') }}</span>
              </button>
              <button type="button" class="menu-item" @click="runAndClose(() => void rotate90(true))">
                <span class="mi-check" />
                <span class="mi-label">{{ tx('向右旋转 90°', 'Rotate 90° Right') }}</span>
              </button>
              <button type="button" class="menu-item" @click="runAndClose(() => void rotate180())">
                <span class="mi-check" />
                <span class="mi-label">{{ tx('旋转 180°', 'Rotate 180°') }}</span>
              </button>
              <div class="menu-sep" />
              <button type="button" class="menu-item" @click="runAndClose(() => void flipImage(true))">
                <span class="mi-check" />
                <span class="mi-label">{{ tx('水平翻转', 'Flip Horizontal') }}</span>
              </button>
              <button type="button" class="menu-item" @click="runAndClose(() => void flipImage(false))">
                <span class="mi-check" />
                <span class="mi-label">{{ tx('垂直翻转', 'Flip Vertical') }}</span>
              </button>
            </div>
          </div>

          <div class="menu-sep" />

          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('light', 'light-sliders'))">
            <span class="mi-check">{{ store.activeTab === 'light' ? '•' : '' }}</span>
            <span class="mi-label">{{ tx('光线', 'Light') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('light', 'curve'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('光线 · 曲线', 'Light · Curves') }}</span>
          </button>

          <div class="menu-sep" />

          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('color', 'color-sliders'))">
            <span class="mi-check">{{ store.activeTab === 'color' ? '•' : '' }}</span>
            <span class="mi-label">{{ tx('颜色', 'Color') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('color', 'picker'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('颜色 · 取色 (HSL)', 'Color · Picker') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('color', 'grading'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('颜色 · 分级', 'Color · Grading') }}</span>
          </button>

          <div class="menu-sep" />

          <button
            type="button"
            class="menu-item"
            :disabled="isVideo"
            :title="isVideo ? tx('视频编辑时蒙版不可用', 'Masks are unavailable in video mode') : ''"
            @click="runAndClose(() => openSidebarSection('mask'))"
          >
            <span class="mi-check">{{ store.activeTab === 'mask' ? '•' : '' }}</span>
            <span class="mi-label">{{ t('tab.mask') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('denoise'))">
            <span class="mi-check">{{ store.activeTab === 'denoise' ? '•' : '' }}</span>
            <span class="mi-label">{{ tx('图片降噪', 'Denoise & Grain') }}</span>
          </button>
          <button type="button" class="menu-item" :disabled="isVideo" @click="runAndClose(() => openSidebarSection('stamp'))">
            <span class="mi-check">{{ store.activeTab === 'stamp' ? '•' : '' }}</span>
            <span class="mi-label">{{ tx('仿制图章', 'Clone Stamp') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('filter'))">
            <span class="mi-check">{{ store.activeTab === 'filter' ? '•' : '' }}</span>
            <span class="mi-label">{{ t('tab.filters') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('effects'))">
            <span class="mi-check">{{ store.activeTab === 'effects' ? '•' : '' }}</span>
            <span class="mi-label">{{ tx('效果', 'Effects') }}</span>
          </button>

          <div class="menu-sep" />

          <button
            type="button"
            class="menu-item"
            :disabled="!store.loaded"
            @click="runAndClose(() => toggleBlackwhite())"
          >
            <span class="mi-check">{{ blackwhite ? '✓' : '' }}</span>
            <span class="mi-label">{{ tx('黑白模式', 'Black & White') }}</span>
          </button>
        </div>
      </div>

      <!-- 5. AI功能 -->
      <div class="menu-root" :class="{ open: openMenu === 'ai' }">
        <button
          type="button"
          class="menu-trigger"
          :aria-expanded="openMenu === 'ai'"
          @click="toggleMenu('ai')"
          @mouseenter="onMenuHover('ai')"
        >
          {{ tx('AI功能', 'AI') }}
          <span v-if="!aiConfigured()" class="menu-dot" />
        </button>

        <div v-if="openMenu === 'ai'" class="menu-popup" role="menu">
          <button type="button" class="menu-item" @click="runAndClose(() => openAiSettings('hub', 'providers'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('接口设置', 'API Settings') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openAiSettings('hub', 'prefs'))">
            <span class="mi-check" />
            <span class="mi-label">{{ tx('模型设置', 'Model Settings') }}</span>
          </button>

          <div class="menu-sep" />

          <button type="button" class="menu-item" :disabled="isVideo" @click="runAndClose(() => openAiStudio())">
            <span class="mi-check">{{ store.aiStudioOpen ? '✓' : '' }}</span>
            <span class="mi-label">{{ tx('景深与仿色', 'DOF & Color Match') }}</span>
          </button>
          <button type="button" class="menu-item" @click="runAndClose(() => openAiChat('chat'))">
            <span class="mi-check">{{ store.aiChatOpen ? '✓' : '' }}</span>
            <span class="mi-label">{{ tx('对话', 'AI Chat & Adjust') }}</span>
          </button>
        </div>
      </div>
    </div>

    <span class="topbar-sep" aria-hidden="true" />

    <!-- 同行简洁矩形标签页 -->
    <TabBar />

    <span class="topbar-drag-spacer" aria-hidden="true" />

    <!-- 右侧克制主题设置快捷入口 -->
    <button
      type="button"
      class="topbar-action"
      :aria-label="t('app.prefs')"
      :title="`${t('app.prefs')} · ${themeLabel(currentThemeMeta)}`"
      @click="openPrefs()"
    >
      <Icon name="palette" :size="15" :stroke="1.5" />
    </button>
  </header>
</template>

<style scoped>
.topbar {
  -webkit-app-region: drag;
  flex: none;
  position: relative;
  display: flex;
  align-items: center;
  gap: 4px;
  height: 38px;
  padding: 0 12px;
  background: var(--bg-titlebar);
  border-bottom: 1px solid var(--border-subtle);
  z-index: 40;
  user-select: none;
}

.menu-group {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
}

.topbar-sep {
  flex: none;
  width: 1px;
  height: 16px;
  margin: 0 6px;
  background: var(--border-default);
}

.topbar-drag-spacer {
  flex: 1 1 16px;
  min-width: 12px;
  height: 100%;
}

.topbar-action {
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
.topbar-action:hover {
  background: var(--bg-hover);
  color: var(--ink-primary);
}

.menu-root {
  -webkit-app-region: no-drag;
  position: relative;
}

.menu-trigger {
  -webkit-app-region: no-drag;
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 9px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--ink-secondary);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.14s var(--ease), color 0.14s var(--ease);
}

.menu-trigger.app-trigger {
  color: var(--ink-primary);
  font-weight: 600;
}

.app-mark {
  width: 15px;
  height: 15px;
  color: var(--accent-primary);
  flex: none;
}

.menu-trigger:hover,
.menu-root.open > .menu-trigger {
  background: var(--bg-hover);
  color: var(--ink-primary);
}
.menu-root.open > .menu-trigger {
  background: var(--bg-active);
}

.menu-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--warn);
}

.menu-popup,
.menu-subpopup {
  -webkit-app-region: no-drag;
  position: absolute;
  min-width: 210px;
  padding: 4px;
  border-radius: var(--r-3);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  box-shadow: var(--glass-modal-shadow);
  display: flex;
  flex-direction: column;
  gap: 1px;
  z-index: 60;
}

.menu-popup {
  top: calc(100% + 5px);
  left: 0;
}

.menu-subpopup {
  top: -5px;
  left: calc(100% + 4px);
  min-width: 186px;
}

.menu-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 28px;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--r-1);
  background: transparent;
  color: var(--ink-primary);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.12s var(--ease), color 0.12s var(--ease);
}

.menu-item:hover:not(:disabled):not(.disabled) {
  background: var(--accent-primary);
  color: var(--accent-on-primary);
}

.menu-item:hover:not(:disabled):not(.disabled) .mi-kbd,
.menu-item:hover:not(:disabled):not(.disabled) .mi-sub-val,
.menu-item:hover:not(:disabled):not(.disabled) .mi-arrow {
  color: var(--accent-on-primary);
  opacity: 0.85;
}

.menu-item:disabled,
.menu-item.disabled {
  opacity: 0.38;
  pointer-events: none;
}

.theme-swatch {
  width: 11px;
  height: 11px;
  border-radius: 3px;
  border: 1.5px solid;
  flex: none;
}

.mi-check {
  width: 14px;
  flex: none;
  text-align: center;
  font-size: 11px;
  font-weight: 600;
}

.mi-label {
  flex: 1;
  min-width: 0;
}

.mi-sub-val {
  font-size: 11.5px;
  color: var(--ink-muted);
}

.mi-kbd {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink-muted);
  margin-left: 12px;
}

.mi-arrow {
  font-size: 13px;
  line-height: 1;
  color: var(--ink-muted);
  margin-left: 4px;
}

.menu-sep {
  height: 1px;
  margin: 4px 6px;
  background: var(--border-subtle);
}
</style>
