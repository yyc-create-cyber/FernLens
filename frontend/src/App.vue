<script setup lang="ts">
/** 主布局：macOS 风格顶栏菜单 + （裁剪/图章条）+ 舞台（视口+胶片条）+ 右侧面板 + 状态栏。
 *  右侧面板分 6 个主 Tab：光线（含蒙版）/ 颜色（含取色与分级）/ 效果 / 滤镜 / 曲线 / 历史。
 *  当处于深/浅色玻璃外观且开启「毛玻璃效果增强」时，侧栏浮于视口右侧上方，
 *  图片放大后被侧栏盖住的部分会进行高斯虚化渲染并透出在毛玻璃之后。 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { NDropdown, NConfigProvider } from 'naive-ui'
import TopMenuBar from '@/components/TopMenuBar.vue'
import Viewport from '@/components/Viewport.vue'
import VideoBar from '@/components/VideoBar.vue'
import Filmstrip from '@/components/Filmstrip.vue'
import Histogram from '@/components/Histogram.vue'
import SliderRow from '@/components/SliderRow.vue'
import MiniSlider from '@/components/MiniSlider.vue'
import CurveEditor from '@/components/CurveEditor.vue'
import GradingPanel from '@/components/GradingPanel.vue'
import PickerPanel from '@/components/PickerPanel.vue'
import MaskPanel from '@/components/MaskPanel.vue'
import CropPanel from '@/components/CropPanel.vue'
import DenoisePanel from '@/components/DenoisePanel.vue'
import StampPanel from '@/components/StampPanel.vue'
import HistoryPanel from '@/components/HistoryPanel.vue'
import FilterPanel from '@/components/FilterPanel.vue'
import AiSettings from '@/components/AiSettings.vue'
import AiStudio from '@/components/AiStudio.vue'
import AiChat from '@/components/AiChat.vue'
import PreferencesModal from '@/components/PreferencesModal.vue'
import Icon from '@/components/Icon'
import { HINT } from '@/lib/hints'
import { t, tx } from '@/lib/i18n'
import { naiveTheme, naiveThemeOverrides } from '@/lib/theme'
import {
  useEditor, resetAll, notifyChanged, notifyCommitted,
  saveBrowser, cancelPick, deletePicker,
  targetAdj, setComparing, enterCrop, cancelCrop, applyCrop,
  resetCropBox, setCropAspect, rotate90, flipImage,
  exitMaskEdit, toggleMaskOverlay, maskOverlayVisible, setActiveTab,
  confirmPolygonMask, cancelPolygonDrawing, undoPolygonPoint,
  openFiles, openPaths, openVideoFiles, openVideoPaths,
  createWorkspaceTab, clearToast, showToast,
  initLibrary, initAiConfig,
  rotateLinearMask, activeMaskShape, refreshLocalAI,
  undoHistory, redoHistory,
} from '@/stores/editor'
import type { EditorTab } from '@/stores/editor'
import { native, openDesktop, saveDesktop, saveDesktopToPath } from '@/api/client'

const store = useEditor()
const fileInput = ref<HTMLInputElement | null>(null)
const videoInput = ref<HTMLInputElement | null>(null)
const sideBodyEl = ref<HTMLDivElement | null>(null)
const secLightSliders = ref<HTMLElement | null>(null)
const secLightCurve = ref<HTMLElement | null>(null)
const secColorSliders = ref<HTMLElement | null>(null)
const secColorPicker = ref<HTMLElement | null>(null)
const secColorGrading = ref<HTMLElement | null>(null)

// 折叠分区状态（光线内含「曲线」，颜色内含「取色」与「分级」）
const sections = reactive({
  lightTone: true,
  lightCurve: true,
  colorBasic: true,
  colorPicker: true,
  colorGrading: true,
})

// ---- 右侧面板 Tab（9 组：光线/颜色/裁剪/蒙版/降噪/效果/滤镜/图章/历史）----
type TabKey = EditorTab
const TABS = computed<{ key: TabKey; label: string; disabled?: boolean; title?: string }[]>(() => [
  { key: 'light', label: tx('光线', 'Light') },
  { key: 'color', label: tx('颜色', 'Color') },
  {
    key: 'crop',
    label: t('tab.crop'),
    disabled: store.mediaType === 'video',
    title: store.mediaType === 'video' ? tx('视频编辑时裁剪与旋转不可用', 'Crop & Rotate disabled for video') : undefined,
  },
  {
    key: 'mask',
    label: t('tab.mask'),
    disabled: store.mediaType === 'video',
    title: store.mediaType === 'video' ? tx('视频编辑时蒙版不可用', 'Masks disabled for video') : undefined,
  },
  { key: 'denoise', label: t('tab.denoise') },
  { key: 'effects', label: tx('效果', 'Effects') },
  { key: 'filter', label: t('tab.filters') },
  {
    key: 'stamp',
    label: t('tab.stamp'),
    disabled: store.mediaType === 'video',
  },
  { key: 'history', label: t('tab.history') },
])
const tab = computed<TabKey>({
  get: () => store.activeTab,
  set: (v) => setActiveTab(v),
})

// 顶栏「图片调整」跳转到具体子区时，自动展开并滚动到位
watch(() => store.sidebarSectionSeq, () => {
  const sec = store.sidebarSection
  if (!sec) return
  if (sec === 'light-sliders') sections.lightTone = true
  else if (sec === 'curve') sections.lightCurve = true
  else if (sec === 'color-sliders') sections.colorBasic = true
  else if (sec === 'picker') sections.colorPicker = true
  else if (sec === 'grading') sections.colorGrading = true
  void nextTick(() => {
    const map: Record<string, HTMLElement | null> = {
      'light-sliders': secLightSliders.value,
      'curve': secLightCurve.value,
      'color-sliders': secColorSliders.value,
      'picker': secColorPicker.value,
      'grading': secColorGrading.value,
    }
    map[sec]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  })
})

// ---- 面板目标（选中蒙版 → 局部参数）----
const target = computed(() => targetAdj())
const isMaskTarget = computed(() => store.maskSelected !== null)
const maskName = computed(() => {
  const i = store.maskSelected
  return i === null ? '' : store.adjustments.masks[i]?.name || t('tab.mask')
})

// ---- 打开照片 / 导入视频 / 保存 / 另存为 ----
const lastSavedPaths = new Map<string, string>()

function savedPathKey(id: number | null): string | null {
  return id === null ? null : `${store.activeTabId}:${id}`
}

function onOpenClick(): void {
  if (store.mediaType === 'video') {
    const msg = tx(
      '当前标签页已导入视频，不能再导入照片。请点击上方「+」新建标签页后导入。',
      'Videos are loaded in this tab. Click "+" above to open a new tab for photos.',
    )
    store.status = msg
    showToast(msg, 'warn', 3600)
    return
  }
  if (native) {
    void openDesktop().then((paths) => {
      if (!paths || !paths.length) return
      openPaths(paths).catch((err) => {
        store.status = `打开失败：${err instanceof Error ? err.message : err}`
      })
    })
  } else {
    fileInput.value?.click()
  }
}

function onOpenVideoClick(): void {
  if (store.mediaType === 'photo') {
    const msg = tx(
      '当前标签页已导入照片，不能再导入视频。请点击上方「+」新建标签页后导入。',
      'Photos are loaded in this tab. Click "+" above to open a new tab for videos.',
    )
    store.status = msg
    showToast(msg, 'warn', 3600)
    return
  }
  if (native?.openVideoDialog) {
    void native.openVideoDialog().then((paths) => {
      if (!paths || !paths.length) return
      openVideoPaths(paths).catch((err) => {
        store.status = `视频导入失败：${err instanceof Error ? err.message : err}`
      })
    })
  } else {
    videoInput.value?.click()
  }
}

async function onFileChosen(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const files = [...(input.files ?? [])]
  if (!files.length) return
  try {
    await openFiles(files)
  } catch (err) {
    store.status = `打开失败：${err instanceof Error ? err.message : err}`
  }
  input.value = ''
}

async function onVideoChosen(e: Event): Promise<void> {
  const input = e.target as HTMLInputElement
  const files = [...(input.files ?? [])]
  if (!files.length) return
  try {
    await openVideoFiles(files)
  } catch (err) {
    store.status = `视频导入失败：${err instanceof Error ? err.message : err}`
  }
  input.value = ''
}

async function onSaveDirect(): Promise<void> {
  if (!store.loaded) return
  try {
    if (native) {
      const key = savedPathKey(store.currentImageId)
      const existing = key !== null ? lastSavedPaths.get(key) : undefined
      const path = existing
        ? await saveDesktopToPath(store.adjustments, existing)
        : await saveDesktop(store.adjustments, 'fernlens.png')
      if (path) {
        if (key !== null) lastSavedPaths.set(key, path)
        store.status = `${tx('已保存：', 'Saved: ')}${path}`
      }
    } else {
      await saveBrowser('png')
    }
  } catch (err) {
    store.status = `${tx('保存失败：', 'Save failed: ')}${err instanceof Error ? err.message : err}`
  }
}

async function onSavePick(key: string): Promise<void> {
  if (!store.loaded) return
  try {
    if (native) {
      const path = await saveDesktop(store.adjustments, `fernlens.${key}`)
      if (path) {
        const sk = savedPathKey(store.currentImageId)
        if (sk !== null) lastSavedPaths.set(sk, path)
        store.status = `${tx('已保存：', 'Saved: ')}${path}`
      }
    } else {
      await saveBrowser(key)
    }
  } catch (err) {
    store.status = `${tx('保存失败：', 'Save failed: ')}${err instanceof Error ? err.message : err}`
  }
}

// ---- 工具条状态 ----
const cropActive = computed(() => store.editMode === 'crop')
const stampActive = computed(() => store.editMode === 'stamp')

function exitStamp(): void {
  if (stampActive.value) {
    store.editMode = null
    store.stampPickingSource = false
    store.status = ''
    if (store.activeTab === 'stamp') setActiveTab('light')
  }
}

// ---- 裁剪条 ----
const aspectOptions = computed(() => [
  { label: t('crop.ratioFree'), key: 'free' },
  { label: t('crop.ratioOrig'), key: 'orig' },
  { label: '1:1', key: '1:1' }, { label: '3:2', key: '3:2' },
  { label: '4:3', key: '4:3' }, { label: '16:9', key: '16:9' },
  { label: '2:3', key: '3:2:t' }, { label: '3:4', key: '4:3:t' },
  { label: '9:16', key: '16:9:t' },
])
const aspectLabel = computed(() =>
  aspectOptions.value.find(o => o.key === store.cropAspect)?.label ?? t('crop.ratioFree'))

// ---- 拖放打开 ----
const dragOver = ref(false)
let dragDepth = 0
function onDragEnter(e: DragEvent): void {
  if (!e.dataTransfer?.types.includes('Files')) return
  dragDepth++
  dragOver.value = true
}
function onDragOver(e: DragEvent): void {
  if (!e.dataTransfer?.types.includes('Files')) return
  e.preventDefault()
}
function onDragLeave(): void {
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragOver.value = false
}
async function onDrop(e: DragEvent): Promise<void> {
  const files = [...(e.dataTransfer?.files ?? [])]
  dragDepth = 0
  dragOver.value = false
  if (!files.length) return
  e.preventDefault()
  try {
    await openFiles(files)
  } catch (err) {
    store.status = `打开失败：${err instanceof Error ? err.message : err}`
  }
}

// ---- 快捷键 ----
function onKey(e: KeyboardEvent): void {
  if (e.target instanceof HTMLElement
      && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA'
          || e.target.tagName === 'SELECT' || e.target.isContentEditable)) return
  if (store.aiSettingsOpen || store.aiChatOpen || store.aiStudioOpen || store.prefsOpen) return
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'o') {
    e.preventDefault(); onOpenClick(); return
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 't' && !store.aiChatOpen) {
    e.preventDefault(); void createWorkspaceTab(); return
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    if (e.shiftKey) void onSavePick('png')
    else void onSaveDirect()
    return
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'r') {
    e.preventDefault(); resetAll(); return
  }
  if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
    e.preventDefault()
    if (e.shiftKey) redoHistory(); else undoHistory()
    return
  }
  if ((e.ctrlKey || e.metaKey) && (e.key === 'y' || e.key === 'Y')) {
    e.preventDefault(); redoHistory(); return
  }
  if (e.key === '\\') { setComparing(true); return }
  if (e.key === 'Enter' && store.polyDrawing) {
    e.preventDefault(); confirmPolygonMask(); return
  }
  if (e.key === 'Enter' && cropActive.value) {
    e.preventDefault(); void applyCrop(); return
  }
  if (e.key === 'Backspace' && store.polyDrawing) {
    e.preventDefault(); undoPolygonPoint(); return
  }
  if (e.key === 'Delete') {
    if (store.polyDrawing) { e.preventDefault(); undoPolygonPoint(); return }
    if (store.pickSelected !== null) deletePicker(store.pickSelected)
    return
  }
  if (e.key === 'Escape') {
    if (store.polyDrawing) { cancelPolygonDrawing(); return }
    if (store.pickTarget !== null) { cancelPick(); return }
    if (cropActive.value) { cancelCrop(); return }
    if (stampActive.value) { exitStamp(); return }
    if (store.editMode === 'mask') { exitMaskEdit(); return }
  }
  if ((e.key === 'c' || e.key === 'C') && !e.ctrlKey && !e.metaKey && !e.altKey) {
    if (store.loaded && store.mediaType !== 'video') {
      e.preventDefault()
      if (cropActive.value) cancelCrop()
      else enterCrop()
    }
    return
  }
  if ((e.key === 'o' || e.key === 'O') && !e.ctrlKey && !e.metaKey) {
    if (store.editMode === 'mask') toggleMaskOverlay()
  }
  // Q/E 旋转选中的线性渐变蒙版（主蒙版或子区域；±1°，Shift ±15°）
  if ((e.key === 'q' || e.key === 'Q' || e.key === 'e' || e.key === 'E')
      && !e.ctrlKey && !e.metaKey) {
    const i = store.maskSelected
    const shape = activeMaskShape()
    if (i !== null && shape?.kind === 'linear') {
      e.preventDefault()
      const step = (e.shiftKey ? 15 : 1) * (e.key === 'q' || e.key === 'Q' ? 1 : -1)
      rotateLinearMask(i, step, store.maskSubSelected)
    }
  }
}
function onKeyUp(e: KeyboardEvent): void {
  if (e.key === '\\') setComparing(false)
}
onMounted(() => {
  window.addEventListener('keydown', onKey)
  window.addEventListener('keyup', onKeyUp)
  void initLibrary()
  void initAiConfig()
  void refreshLocalAI()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('keyup', onKeyUp)
})
</script>

<template>
  <NConfigProvider :theme="naiveTheme" :theme-overrides="naiveThemeOverrides" class="provider">
    <div
      class="app"
      @dragenter="onDragEnter"
      @dragover="onDragOver"
      @dragleave="onDragLeave"
      @drop="onDrop"
    >
      <input ref="fileInput" type="file" accept="image/*,.dng,.cr2,.cr3,.nef,.arw,.rw2,.raf,.orf" hidden multiple
             @change="onFileChosen" />
      <input ref="videoInput" type="file" accept="video/*,.mp4,.mov,.mkv,.avi,.webm,.m4v,.flv,.wmv" hidden multiple
             @change="onVideoChosen" />

      <!-- 统一单行顶栏（菜单选项 + 同行简洁矩形标签页） -->
      <TopMenuBar
        @open="onOpenClick"
        @open-video="onOpenVideoClick"
        @save="onSaveDirect"
        @save-as="onSavePick"
      />

      <!-- 浮层提示条（取色无效 / 照片视频互斥 / 视频操作状态等） -->
      <div v-if="store.toastMessage" class="toast-banner" :class="store.toastKind" role="alert" @click="clearToast">
        <span>{{ store.toastMessage }}</span>
        <button type="button" class="toast-x" @click.stop="clearToast">
          <Icon name="close" :size="11" />
        </button>
      </div>

      <!-- 裁剪与旋转条 -->
      <div v-if="cropActive" class="subbar">
        <button type="button" class="btn outline" :disabled="store.cropPending" :title="t('crop.rotateL')" @click="rotate90(false)">
          <Icon name="rotateL" :size="13" /> {{ tx('左转', '90° L') }}
        </button>
        <button type="button" class="btn outline" :disabled="store.cropPending" :title="t('crop.rotateR')" @click="rotate90(true)">
          <Icon name="rotateR" :size="13" /> {{ tx('右转', '90° R') }}
        </button>
        <button type="button" class="btn icon outline" :disabled="store.cropPending" :title="t('crop.flipH')" @click="flipImage(true)">
          <Icon name="flipH" :size="13" />
        </button>
        <button type="button" class="btn icon outline" :disabled="store.cropPending" :title="t('crop.flipV')" @click="flipImage(false)">
          <Icon name="flipV" :size="13" />
        </button>
        <NDropdown :options="aspectOptions" trigger="click"
                   @select="(k: string) => setCropAspect(k)">
          <button type="button" class="btn outline">{{ t('crop.ratio') }} · {{ aspectLabel }} <Icon name="chevron" :size="12" /></button>
        </NDropdown>
        <div class="sub-slider">
          <MiniSlider :label="t('crop.angle')" :hint="HINT.cropAngle" :value="store.cropAngle"
                      :min="-45" :max="45" :step="0.1"
                      :decimals="1" suffix="°" :label-width="52"
                      @update:value="(v: number) => { store.cropAngle = v }" />
        </div>
        <span class="grow" />
        <button type="button" class="btn" :disabled="store.cropPending" @click="resetCropBox">{{ t('crop.reset') }}</button>
        <button type="button" class="btn solid" :disabled="store.cropPending" @click="applyCrop">{{ t('crop.apply') }}</button>
        <button type="button" class="btn" @click="cancelCrop">{{ t('crop.done') }}</button>
      </div>

      <!-- 舞台 + 面板 -->
      <div class="body" :class="`side-${store.sidebarPosition}`">
        <div class="stage">
          <Viewport @open="onOpenClick" />
          <div v-if="store.mediaType === 'video'" class="videobar-wrap">
            <VideoBar />
          </div>
          <div class="filmstrip-wrap">
            <Filmstrip />
          </div>
        </div>

        <aside class="side">
          <nav v-if="store.sidebarPosition === 'bottom'" class="tabs">
            <button
              v-for="item in TABS"
              :key="item.key"
              class="tab"
              :class="{ on: tab === item.key, disabled: item.disabled }"
              :disabled="item.disabled"
              :title="item.title"
              @click="!item.disabled && (tab = item.key)"
            >{{ item.label }}</button>
          </nav>

          <div class="side-dock-main">
            <div v-if="store.showHistogram" class="side-head">
              <Histogram :hist="store.histogram" />
            </div>

            <nav v-if="store.sidebarPosition !== 'bottom'" class="tabs">
              <button
                v-for="item in TABS"
                :key="item.key"
                class="tab"
                :class="{ on: tab === item.key, disabled: item.disabled }"
                :disabled="item.disabled"
                :title="item.title"
                @click="!item.disabled && (tab = item.key)"
              >{{ item.label }}</button>
            </nav>

            <div ref="sideBodyEl" class="side-body">
              <!-- 局部调整提示条 -->
              <div v-if="isMaskTarget" class="banner">
                <span class="banner-dot" />
                <span class="banner-text">{{ maskName }} · {{ tx('局部调整中', 'Local Mask Edit') }}</span>
                <button class="mini square" :class="{ on: maskOverlayVisible() }"
                        :title="`${t('mask.showOverlay')} (O)`" @click="toggleMaskOverlay()">
                  <Icon name="eye" :size="11" />
                </button>
                <button class="mini" @click="exitMaskEdit()">{{ t('crop.done') }}</button>
              </div>

              <template v-if="!store.loaded">
                <div class="pane-empty">
                  <Icon name="image" :size="24" :stroke="1.25" />
                  <p>{{ t('app.noImage') }}</p>
                </div>
              </template>

              <template v-else>
                <!-- 光线（含影调滑块 + 曲线） -->
                <div v-if="tab === 'light'" class="sec-stack">
                  <section ref="secLightSliders" class="acc-sec">
                    <button type="button" class="acc-head" @click="sections.lightTone = !sections.lightTone">
                      <span class="acc-caret" :class="{ open: sections.lightTone }">▸</span>
                      <span class="acc-title">{{ tx('影调与曝光', 'Tone & Exposure') }}</span>
                    </button>
                    <div v-show="sections.lightTone" class="acc-body stack">
                      <SliderRow :label="t('param.exposure')" :hint="HINT.exposure"
                                 :min="-5" :max="5" :step="0.01" :decimals="2" suffix=" EV"
                                 v-model="target.exposure" @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.contrast')" :hint="HINT.contrast" :min="-100" :max="100" v-model="target.contrast"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.highlights')" :hint="HINT.highlights" :min="-100" :max="100" v-model="target.highlights"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.shadows')" :hint="HINT.shadows" :min="-100" :max="100" v-model="target.shadows"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.whites')" :hint="HINT.whites" :min="-100" :max="100" v-model="target.whites"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.blacks')" :hint="HINT.blacks" :min="-100" :max="100" v-model="target.blacks"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                    </div>
                  </section>

                  <section ref="secLightCurve" class="acc-sec">
                    <button type="button" class="acc-head" @click="sections.lightCurve = !sections.lightCurve">
                      <span class="acc-caret" :class="{ open: sections.lightCurve }">▸</span>
                      <span class="acc-title">{{ t('tab.curve') }}</span>
                    </button>
                    <div v-show="sections.lightCurve" class="acc-body">
                      <CurveEditor :curves="target.curves" :hist="store.histogram"
                                   @changed="() => notifyChanged()" @committed="() => notifyCommitted()" />
                    </div>
                  </section>
                </div>

                <!-- 颜色（含白平衡/饱和度 + 取色 + 分级） -->
                <div v-else-if="tab === 'color'" class="sec-stack">
                  <section ref="secColorSliders" class="acc-sec">
                    <button type="button" class="acc-head" @click="sections.colorBasic = !sections.colorBasic">
                      <span class="acc-caret" :class="{ open: sections.colorBasic }">▸</span>
                      <span class="acc-title">{{ tx('白平衡与饱和度', 'White Balance & Saturation') }}</span>
                    </button>
                    <div v-show="sections.colorBasic" class="acc-body stack">
                      <SliderRow :label="t('param.temp')" :hint="HINT.temperature" :min="-100" :max="100" v-model="target.temperature"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.tint')" :hint="HINT.tint" :min="-100" :max="100" v-model="target.tint"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow :label="t('param.saturation')" :hint="HINT.saturation" :min="-100" :max="100" v-model="target.saturation"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                      <SliderRow v-if="!isMaskTarget" :label="t('param.vibrance')" :hint="HINT.vibrance"
                                 :min="-100" :max="100"
                                 v-model="store.adjustments.vibrance"
                                 @input="notifyChanged()" @release="notifyCommitted()" />
                    </div>
                  </section>

                  <section ref="secColorPicker" class="acc-sec">
                    <button type="button" class="acc-head" @click="sections.colorPicker = !sections.colorPicker">
                      <span class="acc-caret" :class="{ open: sections.colorPicker }">▸</span>
                      <span class="acc-title">{{ t('tab.picker') }} · HSL</span>
                      <span v-if="target.pickers.length" class="acc-badge num">{{ target.pickers.length }}</span>
                    </button>
                    <div v-show="sections.colorPicker" class="acc-body">
                      <PickerPanel :pickers="target.pickers" />
                    </div>
                  </section>

                  <section ref="secColorGrading" class="acc-sec">
                    <button type="button" class="acc-head" @click="sections.colorGrading = !sections.colorGrading">
                      <span class="acc-caret" :class="{ open: sections.colorGrading }">▸</span>
                      <span class="acc-title">{{ t('tab.grading') }}</span>
                    </button>
                    <div v-show="sections.colorGrading" class="acc-body">
                      <GradingPanel :adj="target" />
                    </div>
                  </section>
                </div>

                <!-- 裁剪与旋转（视频编辑时不可用） -->
                <CropPanel v-else-if="tab === 'crop'" />

                <!-- 蒙版（视频编辑时不可用） -->
                <MaskPanel v-else-if="tab === 'mask'" />

                <!-- 图片降噪（降噪 / 降噪-杂色 / 增加噪点，支持 GPU 运算） -->
                <DenoisePanel v-else-if="tab === 'denoise'" />

                <div v-else-if="tab === 'effects'" class="stack effects-stack">
                  <SliderRow :label="t('param.clarity')" :hint="HINT.clarity" :min="-100" :max="100" v-model="target.clarity"
                             @input="notifyChanged()" @release="notifyCommitted()" />
                  <SliderRow :label="t('param.sharpness')" :hint="HINT.sharpen" :min="0" :max="100" v-model="target.sharpen"
                             @input="notifyChanged()" @release="notifyCommitted()" />
                  <SliderRow :label="t('param.dehaze')" :hint="HINT.dehaze" :min="-100" :max="100" v-model="target.dehaze"
                             @input="notifyChanged()" @release="notifyCommitted()" />
                </div>

                <FilterPanel v-else-if="tab === 'filter'" />

                <!-- 仿制图章（侧栏与顶栏入口共用） -->
                <StampPanel v-else-if="tab === 'stamp'" />

                <HistoryPanel v-else-if="tab === 'history'" />
              </template>
            </div>
          </div>
        </aside>
      </div>

      <!-- 状态栏 -->
      <footer class="statusbar">
        <span v-if="store.loaded" class="num">{{ store.width }} × {{ store.height }}</span>
        <span v-if="store.meta" class="dim">{{ store.meta.gpu ? tx('GPU 加速', 'GPU Accelerated') : tx('CPU 渲染', 'CPU Render') }}</span>
        <span v-if="cropActive" class="dim">{{ t('crop.title') }}</span>
        <span v-else-if="stampActive" class="dim">{{ t('stamp.title') }}</span>
        <span v-else-if="isMaskTarget" class="dim">{{ tx('蒙版局部编辑', 'Local Mask Edit') }}</span>
        <span v-if="store.busy" class="pulse" />
        <span class="grow" />
        <span class="msg">{{ store.status }}</span>
      </footer>

      <!-- 拖放遮罩 -->
      <div v-if="dragOver" class="dropzone">
        <div class="dropzone-inner">
          <Icon :name="store.mediaType === 'video' ? 'film' : 'image'" :size="30" :stroke="1.2" />
          <span>{{ store.mediaType === 'video'
            ? tx('松开以导入视频片段', 'Drop to import video clips')
            : tx('松开以导入照片或视频', 'Drop to open photos or videos') }}</span>
        </div>
      </div>
    </div>
    <AiSettings />
    <AiStudio />
    <AiChat />
    <PreferencesModal />
  </NConfigProvider>
</template>

<style scoped>
.provider { height: 100%; }

.app {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--bg-window);
  color: var(--ink-primary);
  overflow: hidden;
}

.toast-banner {
  position: fixed;
  top: 48px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 80;
  display: inline-flex;
  align-items: center;
  gap: 10px;
  max-width: min(560px, 90vw);
  padding: 8px 12px 8px 14px;
  border-radius: var(--r-3);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  box-shadow: var(--glass-modal-shadow);
  color: var(--ink-primary);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  animation: slide-down 0.14s var(--ease);
}
.toast-banner.warn {
  background: var(--status-warn-bg);
  border-color: var(--status-warn-ink);
  color: var(--status-warn-ink);
}
.toast-banner.error {
  background: var(--status-err-bg);
  border-color: var(--status-err-ink);
  color: var(--status-err-ink);
}
.toast-x {
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: var(--r-1);
  background: transparent;
  color: currentColor;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  opacity: 0.75;
}
.toast-x:hover { opacity: 1; background: var(--bg-hover); }

.pulse {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent-primary);
  animation: pulse 1.4s var(--ease) infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
}
.grow { flex: 1; min-width: 8px; }

/* ---------- 子条（裁剪 / 图章） ---------- */
.subbar {
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-height: 40px;
  padding: 4px 16px;
  background: var(--bg-surface-subtle);
  border-bottom: 1px solid var(--border-subtle);
  z-index: 3;
  animation: slide-down 0.14s var(--ease);
}
@keyframes slide-down {
  from { opacity: 0; transform: translateY(-4px); }
  to { opacity: 1; transform: none; }
}
.sub-slider { width: 200px; }
.sub-slider.sm { width: 158px; }
.sub-hint { font-size: 11.5px; color: var(--ink-muted); }

/* ---------- 主体 ---------- */
.body {
  position: relative;
  flex: 1;
  display: flex;
  min-height: 0;
  min-width: 0;
}
.body.side-left {
  flex-direction: row-reverse;
}
.body.side-bottom {
  flex-direction: column;
}
.stage {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.stage > :first-child { flex: 1; min-height: 0; }
.videobar-wrap,
.filmstrip-wrap {
  flex: none;
  min-width: 0;
}

/* ---------- 调色面板（右侧 / 左侧 / 下部） ---------- */
.side {
  flex: none;
  width: 360px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-subtle);
  z-index: 6;
}
.body.side-left .side {
  border-left: 0;
  border-right: 1px solid var(--border-subtle);
}
.body.side-bottom .side {
  width: 100%;
  height: 276px;
  min-height: 204px;
  max-height: 46vh;
  border-left: 0;
  border-top: 1px solid var(--border-subtle);
}

.side-dock-main {
  flex: 1;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.body.side-bottom .side-dock-main {
  flex-direction: row;
}

.side-head {
  flex: none;
  padding: 12px 16px 10px;
  border-bottom: 1px solid var(--border-subtle);
}
.body.side-bottom .side-head {
  width: 224px;
  padding: 12px 14px;
  border-bottom: 0;
  border-right: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  justify-content: center;
}

.tabs {
  flex: none;
  display: flex;
  align-items: center;
  gap: 0;
  padding: 0 6px;
  border-bottom: 1px solid var(--border-subtle);
  overflow-x: auto;
  scrollbar-width: none;
}
.tabs::-webkit-scrollbar { display: none; }
.body.side-bottom .tabs {
  gap: 4px;
  padding: 0 12px;
}
.tab {
  position: relative;
  flex: 1 0 auto;
  height: 34px;
  padding: 0 4px;
  border: 0;
  background: transparent;
  color: var(--ink-muted);
  font-size: 11.5px;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.14s var(--ease), opacity 0.14s var(--ease);
}
.body.side-bottom .tab {
  flex: 0 0 auto;
  padding: 0 12px;
}
.tab:hover:not(:disabled) { color: var(--ink-primary); }
.tab.on { color: var(--ink-primary); font-weight: 600; }
.tab.disabled,
.tab:disabled {
  opacity: 0.36;
  cursor: not-allowed;
}
.tab.on::after {
  content: "";
  position: absolute;
  left: 6px;
  right: 6px;
  bottom: 0;
  height: 2px;
  border-radius: 1px;
  background: var(--accent-primary);
}
.side-body {
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow-y: auto;
  padding: 14px 16px 24px;
}
.body.side-bottom .side-body {
  padding: 12px 18px 16px;
}
.body.side-bottom .sec-stack {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 16px 24px;
  align-items: start;
}
.body.side-bottom .acc-sec {
  padding-bottom: 0;
  border-bottom: 0;
}
.body.side-bottom .effects-stack {
  max-width: 420px;
}

.stack { display: flex; flex-direction: column; }

/* 侧栏折叠分区 */
.sec-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.acc-sec {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-subtle);
}
.acc-sec:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}
.acc-head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 4px 2px;
  border: 0;
  background: transparent;
  color: var(--ink-primary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
  transition: color 0.14s var(--ease);
}
.acc-head:hover { color: var(--accent-primary); }
.acc-caret {
  display: inline-block;
  font-size: 10px;
  color: var(--ink-muted);
  transition: transform 0.14s var(--ease);
}
.acc-caret.open { transform: rotate(90deg); }
.acc-title { flex: 1; }
.acc-badge {
  padding: 0 6px;
  height: 18px;
  line-height: 18px;
  border-radius: var(--r-1);
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 11px;
}
.acc-body {
  display: flex;
  flex-direction: column;
}

/* 局部调整提示条 */
.banner {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  padding: 8px 10px;
  border-radius: var(--r-2);
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
}
.banner-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent-primary);
  flex: none;
}
.banner-text {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  color: var(--accent-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 空态 / 提示 */
.pane-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 56px 12px;
  color: var(--ink-muted);
  text-align: center;
}
.pane-empty p { margin: 6px 0 0; font-size: 13px; font-weight: 500; color: var(--ink-primary); }
.pane-empty span { font-size: 12px; color: var(--ink-secondary); }
.pane-tip {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--ink-secondary);
}

/* ---------- 状态栏 ---------- */
.statusbar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 14px;
  height: 28px;
  padding: 0 16px;
  background: var(--bg-titlebar);
  border-top: 1px solid var(--border-subtle);
  font-size: 11.5px;
  color: var(--ink-secondary);
  z-index: 8;
}
.dim { color: var(--ink-muted); }
.msg { color: var(--ink-secondary); }

/* ---------- 拖放遮罩 ---------- */
.dropzone {
  position: absolute;
  inset: 0;
  z-index: 50;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(24, 24, 24, 0.32);
  pointer-events: none;
}
.dropzone-inner {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 32px 44px;
  border-radius: var(--r-3);
  border: 1.5px dashed var(--accent-primary);
  background: var(--bg-surface);
  color: var(--ink-primary);
  font-size: 13.5px;
  font-weight: 500;
  box-shadow: var(--glass-modal-shadow);
}
</style>
