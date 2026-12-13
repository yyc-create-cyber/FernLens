<script setup lang="ts">
/** macOS 风格顶栏菜单：仅包含「应用 / 文件 / 视图 / 图片调整 / AI功能」五组菜单。
 *  支持点击展开、展开状态下悬停无缝切换菜单、二级子菜单与 Esc/外部点击关闭。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { lang, setLang, t, tx } from '@/lib/i18n'
import { applyTheme, themeId } from '@/lib/theme'
import { openExternalUrl } from '@/api/client'
import {
  useEditor, aiConfigured, openAiChat, openAiSettings, openAiStudio,
  openSidebarSection, setEnhancedGlass, toggleBlackwhite, triggerZoom,
} from '@/stores/editor'

const emit = defineEmits<{
  open: []
  save: []
  saveAs: [format: 'png' | 'jpg' | 'webp']
}>()

const store = useEditor()
const barEl = ref<HTMLElement | null>(null)

type MenuKey = 'app' | 'file' | 'view' | 'adjust' | 'ai'
const openMenu = ref<MenuKey | null>(null)
const openSub = ref<string | null>(null)

const blackwhite = computed(() => store.adjustments.blackwhite > 0)
const isGlassTheme = computed(() => themeId.value === 'light' || themeId.value === 'dark')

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
  <header ref="barEl" class="mac-menubar" role="menubar">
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
        <button type="button" class="menu-item" @click="runAndClose(() => emit('open'))">
          <span class="mi-check" />
          <span class="mi-label">{{ tx('打开…', 'Open…') }}</span>
          <span class="mi-kbd">Ctrl+O</span>
        </button>

        <div class="menu-sep" />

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
        <div
          class="menu-item has-sub"
          @mouseenter="openSub = 'view-theme'"
          @click.stop="openSub = openSub === 'view-theme' ? null : 'view-theme'"
        >
          <span class="mi-check" />
          <span class="mi-label">{{ tx('应用外观', 'Appearance') }}</span>
          <span class="mi-sub-val">{{ t(`prefs.theme.${themeId}.name` as any) }}</span>
          <span class="mi-arrow">›</span>

          <div v-if="openSub === 'view-theme'" class="menu-subpopup" role="menu">
            <button type="button" class="menu-item" @click="runAndClose(() => applyTheme('light'))">
              <span class="mi-check">{{ themeId === 'light' ? '✓' : '' }}</span>
              <span class="mi-label">{{ t('prefs.theme.light.name') }}</span>
            </button>
            <button type="button" class="menu-item" @click="runAndClose(() => applyTheme('dark'))">
              <span class="mi-check">{{ themeId === 'dark' ? '✓' : '' }}</span>
              <span class="mi-label">{{ t('prefs.theme.dark.name') }}</span>
            </button>
            <button type="button" class="menu-item" @click="runAndClose(() => applyTheme('art'))">
              <span class="mi-check">{{ themeId === 'art' ? '✓' : '' }}</span>
              <span class="mi-label">{{ t('prefs.theme.art.name') }}</span>
            </button>
          </div>
        </div>

        <div
          class="menu-item has-sub"
          :class="{ disabled: !store.loaded }"
          @mouseenter="store.loaded && (openSub = 'view-zoom')"
          @click.stop="store.loaded && (openSub = openSub === 'view-zoom' ? null : 'view-zoom')"
        >
          <span class="mi-check" />
          <span class="mi-label">{{ tx('图片大小', 'Image Size') }}</span>
          <span class="mi-arrow">›</span>

          <div v-if="store.loaded && openSub === 'view-zoom'" class="menu-subpopup" role="menu">
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('fit'))">
              <span class="mi-check" />
              <span class="mi-label">{{ tx('适应窗口', 'Fit to Window') }}</span>
              <span class="mi-kbd">0</span>
            </button>
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('one'))">
              <span class="mi-check" />
              <span class="mi-label">{{ tx('实际大小 (100%)', 'Actual Size (100%)') }}</span>
              <span class="mi-kbd">1</span>
            </button>
            <div class="menu-sep" />
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('in'))">
              <span class="mi-check" />
              <span class="mi-label">{{ tx('放大', 'Zoom In') }}</span>
              <span class="mi-kbd">+</span>
            </button>
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('out'))">
              <span class="mi-check" />
              <span class="mi-label">{{ tx('缩小', 'Zoom Out') }}</span>
              <span class="mi-kbd">-</span>
            </button>
            <div class="menu-sep" />
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('pct', 50))">
              <span class="mi-check" />
              <span class="mi-label">50%</span>
            </button>
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('pct', 100))">
              <span class="mi-check" />
              <span class="mi-label">100%</span>
            </button>
            <button type="button" class="menu-item" @click="runAndClose(() => triggerZoom('pct', 200))">
              <span class="mi-check" />
              <span class="mi-label">200%</span>
            </button>
          </div>
        </div>

        <div class="menu-sep" />

        <button
          type="button"
          class="menu-item"
          :disabled="!isGlassTheme"
          :title="tx('图片放大且为深/浅色玻璃外观时，在侧栏后方显示高斯虚化处理过的被盖住图片部分', 'Show Gaussian-blurred photo area under sidebar when zoomed in (Light/Dark Glass themes)')"
          @click="runAndClose(() => setEnhancedGlass(!store.enhancedGlass))"
        >
          <span class="mi-check">{{ store.enhancedGlass && isGlassTheme ? '✓' : '' }}</span>
          <span class="mi-label">{{ tx('毛玻璃效果增强', 'Enhanced Frosted Glass') }}</span>
        </button>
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

        <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('mask'))">
          <span class="mi-check">{{ store.activeTab === 'mask' ? '•' : '' }}</span>
          <span class="mi-label">{{ t('tab.mask') }}</span>
        </button>
        <button type="button" class="menu-item" @click="runAndClose(() => openSidebarSection('stamp'))">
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

        <button type="button" class="menu-item" @click="runAndClose(() => openAiStudio())">
          <span class="mi-check">{{ store.aiStudioOpen ? '✓' : '' }}</span>
          <span class="mi-label">{{ tx('景深与仿色', 'DOF & Color Match') }}</span>
        </button>
        <button type="button" class="menu-item" @click="runAndClose(() => openAiChat('chat'))">
          <span class="mi-check">{{ store.aiChatOpen ? '✓' : '' }}</span>
          <span class="mi-label">{{ tx('对话', 'AI Chat & Adjust') }}</span>
        </button>
      </div>
    </div>
  </header>
</template>

<style scoped>
.mac-menubar {
  flex: none;
  position: relative;
  display: flex;
  align-items: center;
  gap: 2px;
  height: 32px;
  padding: 0 10px;
  background: var(--glass-bg);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border-bottom: 1px solid var(--glass-border);
  box-shadow: var(--glass-shadow);
  z-index: 40;
  user-select: none;
}

.menu-root {
  position: relative;
}

.menu-trigger {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 24px;
  padding: 0 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.01em;
  cursor: default;
  transition: background 0.12s var(--ease);
}

.menu-trigger.app-trigger {
  font-weight: 600;
}

.app-mark {
  width: 14px;
  height: 14px;
  color: var(--accent);
  flex: none;
}

.menu-trigger:hover,
.menu-root.open > .menu-trigger {
  background: var(--surface-2);
}

.menu-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--warn);
}

.menu-popup,
.menu-subpopup {
  position: absolute;
  min-width: 212px;
  padding: 5px;
  border-radius: 10px;
  background: var(--glass-popover);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-border);
  box-shadow: var(--glass-modal-shadow);
  display: flex;
  flex-direction: column;
  gap: 1px;
  z-index: 60;
}

.menu-popup {
  top: calc(100% + 4px);
  left: 0;
}

.menu-subpopup {
  top: -5px;
  left: calc(100% + 4px);
  min-width: 184px;
}

.menu-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 26px;
  padding: 4px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  font-size: 12px;
  text-align: left;
  cursor: default;
  white-space: nowrap;
  transition: background 0.1s var(--ease), color 0.1s var(--ease);
}

.menu-item:hover:not(:disabled):not(.disabled) {
  background: var(--accent);
  color: #ffffff;
}

.menu-item:hover:not(:disabled):not(.disabled) .mi-kbd,
.menu-item:hover:not(:disabled):not(.disabled) .mi-sub-val,
.menu-item:hover:not(:disabled):not(.disabled) .mi-arrow {
  color: rgba(255, 255, 255, 0.85);
}

.menu-item:disabled,
.menu-item.disabled {
  opacity: 0.38;
  pointer-events: none;
}

.mi-check {
  width: 14px;
  flex: none;
  text-align: center;
  font-size: 11px;
  font-weight: 700;
}

.mi-label {
  flex: 1;
  min-width: 0;
}

.mi-sub-val {
  font-size: 11px;
  color: var(--text-3);
}

.mi-kbd {
  font-family: var(--font-display);
  font-size: 10.5px;
  color: var(--text-3);
  margin-left: 12px;
}

.mi-arrow {
  font-size: 13px;
  line-height: 1;
  color: var(--text-3);
  margin-left: 4px;
}

.menu-sep {
  height: 1px;
  margin: 4px 8px;
  background: var(--line);
}
</style>
