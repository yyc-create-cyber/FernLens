<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NButton, NSwitch } from 'naive-ui'
import {
  useEditor, closeAiStudio, runDepthRelight, runColorMatch, jumpToHistory,
  applyDof, clearDof, setDofPicking, refreshLocalAI,
} from '@/stores/editor'
import type { DepthRelightPreset, ColorMatchResult } from '@/api/client'
import MiniSlider from '@/components/MiniSlider.vue'
import Icon from '@/components/Icon'
import { t } from '@/lib/i18n'

const store = useEditor()

const tab = ref<'dof' | 'depth' | 'match'>('dof')

// ---- Tab 0: Depth of Field ----
const dofBusy = ref(false)
const dofErr = ref('')

watch(() => store.aiStudioOpen, (open) => {
  if (open && !store.localAI) void refreshLocalAI()
})

async function runApplyDof(): Promise<void> {
  if (!store.loaded || dofBusy.value) return
  dofBusy.value = true
  dofErr.value = ''
  try {
    await applyDof()
  } catch (err) {
    dofErr.value = err instanceof Error ? err.message : String(err)
  } finally {
    dofBusy.value = false
  }
}

async function runClearDof(): Promise<void> {
  if (!store.loaded || dofBusy.value) return
  dofBusy.value = true
  dofErr.value = ''
  try {
    await clearDof()
  } catch (err) {
    dofErr.value = err instanceof Error ? err.message : String(err)
  } finally {
    dofBusy.value = false
  }
}

function onDofSliderRelease(): void {
  if (store.dofActive && store.loaded && !dofBusy.value) {
    void runApplyDof()
  }
}

// ---- Tab 1: Depth Relight ----
const depthPreset = ref<DepthRelightPreset>('studio')
const depthStrength = ref(85)     // 10..150 (%)
const depthBias = ref(0)          // -40..40 (%)
const depthBusy = ref(false)
const depthErr = ref('')
const depthPreviewPng = ref('')

const PRESETS: { id: DepthRelightPreset; nameKey: 'studio.preset.studio' | 'studio.preset.atmosphere' | 'studio.preset.warm_cool' | 'studio.preset.cinematic' }[] = [
  { id: 'studio',     nameKey: 'studio.preset.studio' },
  { id: 'atmosphere', nameKey: 'studio.preset.atmosphere' },
  { id: 'warm_cool',  nameKey: 'studio.preset.warm_cool' },
  { id: 'cinematic',  nameKey: 'studio.preset.cinematic' },
]

async function applyDepth(masksOnly = false): Promise<void> {
  if (!store.loaded || depthBusy.value) return
  depthBusy.value = true
  depthErr.value = ''
  try {
    const res = await runDepthRelight({
      preset: depthPreset.value,
      strength: depthStrength.value / 100,
      nearBias: depthBias.value / 100,
      masksOnly,
    })
    if (res?.depth_preview_png) {
      depthPreviewPng.value = `data:image/png;base64,${res.depth_preview_png}`
    }
  } catch (err) {
    depthErr.value = err instanceof Error ? err.message : String(err)
  } finally {
    depthBusy.value = false
  }
}

// ---- Tab 2: Reference Color Match ----
const matchFile = ref<File | null>(null)
const matchFileUrl = ref('')
const matchLibId = ref<number | null>(null)
const matchStrength = ref(75)     // 10..100 (%)
const matchProtect = ref(false)
const matchBusy = ref(false)
const matchErr = ref('')
const matchRes = ref<ColorMatchResult | null>(null)
const matchPrevHistoryIdx = ref<number | null>(null)

const otherImages = computed(() =>
  store.library.filter((im) => im.id !== store.currentImageId),
)

watch(() => store.currentImageId, () => {
  depthPreviewPng.value = ''
  matchRes.value = null
  matchPrevHistoryIdx.value = null
  if (matchLibId.value === store.currentImageId) matchLibId.value = null
})

onBeforeUnmount(() => {
  if (matchFileUrl.value) {
    URL.revokeObjectURL(matchFileUrl.value)
    matchFileUrl.value = ''
  }
})

function onPickRefFile(ev: Event): void {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0]
  input.value = ''
  if (!f) return
  if (matchFileUrl.value) URL.revokeObjectURL(matchFileUrl.value)
  matchFile.value = f
  matchFileUrl.value = URL.createObjectURL(f)
  matchLibId.value = null
  matchRes.value = null
}

function selectLibRef(id: number): void {
  if (matchFileUrl.value) {
    URL.revokeObjectURL(matchFileUrl.value)
    matchFileUrl.value = ''
  }
  matchFile.value = null
  matchLibId.value = id
  matchRes.value = null
}

async function applyMatch(): Promise<void> {
  if (!store.loaded || matchBusy.value) return
  if (!matchFile.value && matchLibId.value == null) return
  matchBusy.value = true
  matchErr.value = ''
  const beforeIdx = store.historyIndex
  try {
    const res = await runColorMatch({
      file: matchFile.value ?? undefined,
      refId: matchLibId.value ?? undefined,
      strength: matchStrength.value / 100,
      protectSubject: matchProtect.value,
    })
    if (res) {
      matchRes.value = res
      matchPrevHistoryIdx.value = beforeIdx
    }
  } catch (err) {
    matchErr.value = err instanceof Error ? err.message : String(err)
  } finally {
    matchBusy.value = false
  }
}

function undoMatch(): void {
  if (matchPrevHistoryIdx.value !== null && matchPrevHistoryIdx.value >= 0) {
    jumpToHistory(matchPrevHistoryIdx.value)
    matchPrevHistoryIdx.value = null
    matchRes.value = null
  }
}
</script>

<template>
  <aside
    v-if="store.aiStudioOpen"
    class="studio-drawer glass-modal-surface"
    :class="`dock-${store.sidebarPosition}`"
    role="dialog"
  >
    <header class="studio-head">
      <div class="studio-title-wrap">
        <Icon name="layers" :size="15" />
        <div class="studio-title">{{ t('studio.title') }}</div>
      </div>
      <button type="button" class="btn icon" @click="closeAiStudio">
        <Icon name="close" :size="14" />
      </button>
    </header>

    <div class="studio-tabs">
      <button type="button" :class="{ on: tab === 'dof' }" @click="tab = 'dof'">
        {{ t('studio.tabDof') }}
      </button>
      <button type="button" :class="{ on: tab === 'depth' }" @click="tab = 'depth'">
        {{ t('studio.tabDepth') }}
      </button>
      <button type="button" :class="{ on: tab === 'match' }" @click="tab = 'match'">
        {{ t('studio.tabMatch') }}
      </button>
    </div>

    <div class="studio-body">
      <!-- Tab 0: Depth of Field -->
      <template v-if="tab === 'dof'">
        <div class="dof-pick-row">
          <NButton
            size="small"
            :type="store.dofPicking ? 'primary' : 'default'"
            :disabled="!store.loaded || dofBusy"
            @click="setDofPicking(!store.dofPicking)"
          >
            {{ store.dofPicking ? t('studio.dofPicking') : t('studio.dofPickBtn') }}
          </NButton>
          <span v-if="store.dofActive" class="status-tag">
            {{ t('studio.dofActiveBadge') }}
          </span>
        </div>

        <MiniSlider
          :label="t('studio.dofFocus')"
          :label-width="104"
          :value="Math.round(store.dofFocus * 100)"
          :min="0"
          :max="100"
          :step="1"
          suffix="%"
          @update:value="(v: number) => (store.dofFocus = v / 100)"
          @release="onDofSliderRelease"
        />
        <MiniSlider
          :label="t('studio.dofAperture')"
          :label-width="104"
          :value="store.dofAperture"
          :min="0"
          :max="100"
          :step="1"
          suffix="%"
          @update:value="(v: number) => (store.dofAperture = v)"
          @release="onDofSliderRelease"
        />
        <MiniSlider
          :label="t('studio.dofRange')"
          :label-width="104"
          :value="store.dofRange"
          :min="0"
          :max="60"
          :step="1"
          suffix="%"
          @update:value="(v: number) => (store.dofRange = v)"
          @release="onDofSliderRelease"
        />
        <MiniSlider
          :label="t('studio.dofBokeh')"
          :label-width="104"
          :value="store.dofBokeh"
          :min="0"
          :max="100"
          :step="2"
          suffix="%"
          @update:value="(v: number) => (store.dofBokeh = v)"
          @release="onDofSliderRelease"
        />

        <div class="action-row">
          <NButton
            type="primary"
            size="small"
            :loading="dofBusy"
            :disabled="!store.loaded"
            @click="runApplyDof"
          >
            {{ dofBusy ? t('studio.working') : t('studio.dofApply') }}
          </NButton>
          <NButton
            size="small"
            :disabled="!store.loaded || (!store.dofActive && !store.dofFocusPt)"
            @click="runClearDof"
          >
            {{ t('studio.dofClear') }}
          </NButton>
        </div>

        <p v-if="dofErr" class="err">{{ dofErr }}</p>

        <div v-if="store.dofPreviewPng" class="depth-preview-box">
          <div class="block-title">{{ t('studio.dofFocusPreview') }}</div>
          <img
            :src="`data:image/png;base64,${store.dofPreviewPng}`"
            class="depth-img"
            alt="Focal plane preview"
          />
        </div>
      </template>

      <!-- Tab 1: Depth Relight -->
      <template v-else-if="tab === 'depth'">
        <div class="block-title">{{ t('studio.depthPreset') }}</div>
        <div class="preset-grid">
          <button
            v-for="p in PRESETS"
            :key="p.id"
            type="button"
            class="preset-btn"
            :class="{ on: depthPreset === p.id }"
            @click="depthPreset = p.id"
          >
            {{ t(p.nameKey) }}
          </button>
        </div>

        <MiniSlider
          :label="t('studio.strength')"
          :value="depthStrength"
          :min="10"
          :max="150"
          :step="5"
          suffix="%"
          @update:value="(v: number) => (depthStrength = v)"
        />
        <MiniSlider
          :label="t('studio.nearBias')"
          :value="depthBias"
          :min="-40"
          :max="40"
          :step="2"
          suffix="%"
          @update:value="(v: number) => (depthBias = v)"
        />

        <div class="action-row">
          <NButton
            type="primary"
            size="small"
            :loading="depthBusy"
            :disabled="!store.loaded"
            @click="applyDepth(false)"
          >
            {{ depthBusy ? t('studio.working') : t('studio.applyDepth') }}
          </NButton>
          <NButton
            size="small"
            :loading="depthBusy"
            :disabled="!store.loaded"
            @click="applyDepth(true)"
          >
            {{ t('studio.masksOnlyBtn') }}
          </NButton>
        </div>

        <p v-if="depthErr" class="err">{{ depthErr }}</p>

        <div v-if="depthPreviewPng" class="depth-preview-box">
          <div class="block-title">{{ t('studio.depthPreview') }}</div>
          <img :src="depthPreviewPng" class="depth-img" alt="Depth preview" />
        </div>
      </template>

      <!-- Tab 2: Reference Color Match -->
      <template v-else>
        <label class="upload-box">
          <input type="file" accept="image/*" hidden @change="onPickRefFile" />
          <Icon name="upload" :size="15" />
          <span>{{ matchFile ? matchFile.name : t('studio.matchUpload') }}</span>
        </label>

        <img v-if="matchFileUrl" :src="matchFileUrl" class="ref-thumb" alt="Reference" />

        <div v-if="otherImages.length" class="lib-section">
          <div class="block-title">{{ t('studio.matchLibrary') }}</div>
          <div class="lib-chips">
            <button
              v-for="im in otherImages"
              :key="im.id"
              type="button"
              class="mini"
              :class="{ on: matchLibId === im.id }"
              @click="selectLibRef(im.id)"
            >
              {{ im.name }}
            </button>
          </div>
        </div>

        <MiniSlider
          :label="t('studio.strength')"
          :value="matchStrength"
          :min="10"
          :max="100"
          :step="5"
          suffix="%"
          @update:value="(v: number) => (matchStrength = v)"
        />

        <label class="protect-row">
          <span>{{ t('studio.matchProtect') }}</span>
          <NSwitch v-model:value="matchProtect" size="small" />
        </label>

        <div class="action-row">
          <NButton
            type="primary"
            size="small"
            :loading="matchBusy"
            :disabled="!store.loaded || (!matchFile && matchLibId === null)"
            @click="applyMatch"
          >
            {{ matchBusy ? t('studio.working') : t('studio.matchApply') }}
          </NButton>
          <NButton
            v-if="matchPrevHistoryIdx !== null"
            size="small"
            @click="undoMatch"
          >
            {{ t('studio.matchUndo') }}
          </NButton>
        </div>

        <p v-if="matchErr" class="err">{{ matchErr }}</p>

        <div v-if="matchRes" class="palette-section">
          <div class="palette-group">
            <span class="block-title">{{ t('studio.refPalette') }}</span>
            <div class="swatches">
              <span
                v-for="(hex, i) in matchRes.ref_palette"
                :key="'r' + i"
                class="swatch"
                :style="{ background: hex }"
                :title="hex"
              />
            </div>
          </div>
          <div class="palette-group">
            <span class="block-title">{{ t('studio.srcPalette') }}</span>
            <div class="swatches">
              <span
                v-for="(hex, i) in matchRes.src_palette"
                :key="'s' + i"
                class="swatch"
                :style="{ background: hex }"
                :title="hex"
              />
            </div>
          </div>
        </div>
      </template>
    </div>
  </aside>
</template>

<style scoped>
.studio-drawer {
  position: fixed;
  right: 372px;
  bottom: 38px;
  z-index: 32;
  width: min(376px, calc(100vw - 388px));
  max-height: calc(100vh - 96px);
  display: flex;
  flex-direction: column;
  border-radius: var(--r-3);
  border: 1px solid var(--border-default);
  box-shadow: var(--glass-modal-shadow);
  overflow: hidden;
}
.studio-drawer.dock-left {
  right: 16px;
  width: min(376px, calc(100vw - 388px));
}
.studio-drawer.dock-bottom {
  right: 16px;
  bottom: 316px;
  width: min(376px, calc(100vw - 32px));
  max-height: calc(100vh - 368px);
}
.studio-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-subtle);
}
.studio-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink-secondary);
}
.studio-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink-primary);
}
.studio-tabs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--border-subtle);
}
.studio-tabs button {
  height: 28px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--r-1);
  background: var(--bg-surface-subtle);
  color: var(--ink-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), color 0.14s var(--ease), border-color 0.14s var(--ease);
}
.studio-tabs button:hover {
  color: var(--ink-primary);
  border-color: var(--border-default);
}
.studio-tabs button.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
  font-weight: 600;
}
.studio-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.dof-pick-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.status-tag {
  font-size: 11px;
  font-weight: 500;
  padding: 2px 7px;
  border-radius: var(--r-1);
  color: var(--status-ok-ink);
  background: var(--status-ok-bg);
  border: 1px solid var(--border-subtle);
}
.preset-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}
.preset-btn {
  height: 32px;
  padding: 0 10px;
  border-radius: var(--r-2);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface-subtle);
  color: var(--ink-secondary);
  font-size: 12px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: background-color 0.14s var(--ease), border-color 0.14s var(--ease), color 0.14s var(--ease);
}
.preset-btn:hover {
  border-color: var(--border-default);
  color: var(--ink-primary);
}
.preset-btn.on {
  border-color: var(--accent-primary);
  background: var(--accent-soft);
  color: var(--accent-text);
  font-weight: 600;
}
.action-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 2px;
}
.err {
  margin: 0;
  font-size: 12px;
  color: var(--status-err-ink);
}
.depth-preview-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 4px;
}
.depth-img {
  width: 100%;
  max-height: 140px;
  object-fit: contain;
  border-radius: var(--r-2);
  border: 1px solid var(--border-subtle);
  background: var(--well);
}
.upload-box {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px;
  border-radius: var(--r-2);
  border: 1px dashed var(--border-strong);
  background: var(--bg-surface-subtle);
  color: var(--ink-secondary);
  font-size: 12px;
  cursor: pointer;
  transition: border-color 0.14s var(--ease), color 0.14s var(--ease);
}
.upload-box:hover {
  border-color: var(--accent-primary);
  color: var(--ink-primary);
}
.ref-thumb {
  width: 100%;
  max-height: 120px;
  object-fit: cover;
  border-radius: var(--r-2);
  border: 1px solid var(--border-subtle);
}
.lib-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.lib-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.protect-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--ink-secondary);
}
.palette-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--border-subtle);
}
.palette-group {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.swatches {
  display: flex;
  gap: 5px;
}
.swatch {
  width: 18px;
  height: 18px;
  border-radius: var(--r-1);
  border: 1px solid var(--border-default);
}
</style>
