<script setup lang="ts">
/** 视频编辑控制条：播放/定位时间轴、截切（Trim）、多段合并（Merge）、导入与烧入 3D LUT 并导出视频。 */
import { computed, ref, watch } from 'vue'
import { NModal, NSwitch } from 'naive-ui'
import Icon from '@/components/Icon'
import { tx } from '@/lib/i18n'
import {
  useEditor, seekVideo, toggleVideoPlay, updateVideoTrimMarkers,
  trimCurrentVideo, mergeSelectedVideos,
  uploadLutFile, setLutEnabled, setLutStrength, clearLut,
  downloadCubeLut, exportBurnedVideo,
} from '@/stores/editor'

const store = useEditor()
const lutInput = ref<HTMLInputElement | null>(null)
const mergeOpen = ref(false)
const mergeIds = ref<number[]>([])
const mergeName = ref('')

const curVideo = computed(() =>
  store.videoLibrary.find(v => v.id === store.currentVideoId) ?? null,
)

function fmtTime(sec: number): string {
  const s = Math.max(0, sec || 0)
  const mins = Math.floor(s / 60)
  const rem = s - mins * 60
  return `${String(mins).padStart(2, '0')}:${rem.toFixed(1).padStart(4, '0')}`
}

const trimLeftPct = computed(() =>
  store.videoDuration > 0 ? (store.videoTrimStart / store.videoDuration) * 100 : 0,
)
const trimWidthPct = computed(() =>
  store.videoDuration > 0
    ? Math.max(1, ((store.videoTrimEnd - store.videoTrimStart) / store.videoDuration) * 100)
    : 100,
)

function onScrubInput(e: Event): void {
  const v = Number((e.target as HTMLInputElement).value)
  void seekVideo(v, true)
}

function onScrubChange(e: Event): void {
  const v = Number((e.target as HTMLInputElement).value)
  void seekVideo(v, false)
}

function setTrimInHere(): void {
  const start = Math.min(store.videoTime, Math.max(0, store.videoTrimEnd - 0.1))
  void updateVideoTrimMarkers(start, store.videoTrimEnd)
}

function setTrimOutHere(): void {
  const end = Math.max(store.videoTime, Math.min(store.videoDuration, store.videoTrimStart + 0.1))
  void updateVideoTrimMarkers(store.videoTrimStart, end)
}

function resetTrim(): void {
  void updateVideoTrimMarkers(0, store.videoDuration)
}

function openMergeModal(): void {
  mergeIds.value = store.videoLibrary.map(v => v.id)
  mergeName.value = ''
  mergeOpen.value = true
}

function toggleMergeClip(id: number): void {
  const idx = mergeIds.value.indexOf(id)
  if (idx >= 0) mergeIds.value.splice(idx, 1)
  else mergeIds.value.push(id)
}

function moveMergeClip(idx: number, dir: -1 | 1): void {
  const nxt = idx + dir
  if (nxt < 0 || nxt >= mergeIds.value.length) return
  const arr = [...mergeIds.value]
  ;[arr[idx], arr[nxt]] = [arr[nxt], arr[idx]]
  mergeIds.value = arr
}

async function confirmMerge(): Promise<void> {
  if (mergeIds.value.length < 2) return
  mergeOpen.value = false
  await mergeSelectedVideos(mergeIds.value, mergeName.value.trim())
}

function onLutChosen(e: Event): void {
  const input = e.target as HTMLInputElement
  const f = input.files?.[0]
  if (f) void uploadLutFile(f)
  input.value = ''
}

function onLutStrengthInput(e: Event): void {
  void setLutStrength(Number((e.target as HTMLInputElement).value), false)
}
function onLutStrengthChange(e: Event): void {
  void setLutStrength(Number((e.target as HTMLInputElement).value), true)
}

watch(() => store.videoLibrary.length, (n) => {
  if (n < 2) mergeOpen.value = false
})
</script>

<template>
  <div v-if="store.mediaType === 'video' && curVideo" class="videobar">
    <input ref="lutInput" type="file" accept=".cube,.CUBE" hidden @change="onLutChosen" />

    <!-- 上行：播放控制 + 时间轴 + 截切范围 -->
    <div class="vb-row timeline-row">
      <button
        type="button"
        class="mini square"
        :class="{ on: store.videoPlaying }"
        :title="store.videoPlaying ? tx('暂停', 'Pause') : tx('播放预览', 'Play Preview')"
        @click="toggleVideoPlay()"
      >
        <Icon :name="store.videoPlaying ? 'pause' : 'play'" :size="12" />
      </button>

      <span class="vb-time num">
        {{ fmtTime(store.videoTime) }} <span class="dim">/ {{ fmtTime(store.videoDuration) }}</span>
      </span>

      <div class="vb-scrub-wrap">
        <div
          class="vb-trim-band"
          :style="{ left: `${trimLeftPct}%`, width: `${trimWidthPct}%` }"
        />
        <input
          type="range"
          class="vb-scrub"
          :min="0"
          :max="Math.max(0.1, store.videoDuration)"
          :step="Math.max(0.02, 1 / Math.max(store.videoFps, 12))"
          :value="store.videoTime"
          @input="onScrubInput"
          @change="onScrubChange"
        />
      </div>

      <span class="vb-trim-readout num" :title="tx('当前截切区间', 'Active trim range')">
        [{{ fmtTime(store.videoTrimStart) }} – {{ fmtTime(store.videoTrimEnd) }}]
      </span>
    </div>

    <!-- 下行：截切 / 合并 / LUT 烧入与导出 -->
    <div class="vb-row tools-row">
      <div class="vb-group">
        <button type="button" class="mini" :title="tx('将当前时间设为截切起点', 'Set trim in-point')" @click="setTrimInHere">
          {{ tx('设起点 [', 'In [') }}
        </button>
        <button type="button" class="mini" :title="tx('将当前时间设为截切终点', 'Set trim out-point')" @click="setTrimOutHere">
          {{ tx('设终点 ]', 'Out ]') }}
        </button>
        <button
          type="button"
          class="mini"
          :disabled="store.videoBusy"
          :title="tx('按起止区间截切为新视频片段', 'Trim range into new clip')"
          @click="trimCurrentVideo(false)"
        >
          <Icon name="scissors" :size="11" />
          {{ tx('截切片段', 'Trim Clip') }}
        </button>
        <button
          v-if="store.videoTrimStart > 0.05 || store.videoTrimEnd < store.videoDuration - 0.05"
          type="button"
          class="mini"
          @click="resetTrim"
        >
          {{ tx('重置区间', 'Reset') }}
        </button>
      </div>

      <div class="vb-sep" />

      <div class="vb-group">
        <button
          type="button"
          class="mini"
          :disabled="store.videoLibrary.length < 2 || store.videoBusy"
          :title="store.videoLibrary.length < 2
            ? tx('导入至少 2 段视频后可合并', 'Import at least 2 videos to merge')
            : tx('将多段已导入视频合为一段', 'Merge multiple video clips into one')"
          @click="openMergeModal"
        >
          <Icon name="merge" :size="11" />
          {{ tx('合并视频', 'Merge') }}
          <span v-if="store.videoLibrary.length >= 2" class="cnt num">{{ store.videoLibrary.length }}</span>
        </button>
      </div>

      <div class="vb-sep" />

      <!-- 外部 .cube LUT 控制 -->
      <div class="vb-group lut-group">
        <button
          type="button"
          class="mini"
          :title="tx('导入 .cube 3D LUT 文件实时预览并烧入视频', 'Import .cube 3D LUT for live preview & burn-in')"
          @click="lutInput?.click()"
        >
          <Icon name="upload" :size="11" />
          {{ store.lutInfo ? tx('更换 LUT', 'Change LUT') : tx('导入 LUT', 'Load .cube LUT') }}
        </button>

        <template v-if="store.lutInfo">
          <span class="lut-chip" :title="`${store.lutInfo.name} (${store.lutInfo.size}³)`">
            <NSwitch
              :value="store.lutInfo.enabled"
              size="small"
              @update:value="(v: boolean) => setLutEnabled(v)"
            />
            <span class="lut-name">{{ store.lutInfo.name }}</span>
            <input
              type="range"
              class="lut-slider"
              min="0"
              max="100"
              step="1"
              :value="store.lutInfo.strength"
              :disabled="!store.lutInfo.enabled"
              @input="onLutStrengthInput"
              @change="onLutStrengthChange"
            />
            <span class="lut-pct num">{{ Math.round(store.lutInfo.strength) }}%</span>
            <button type="button" class="lut-x" :title="tx('移除 LUT', 'Remove LUT')" @click="clearLut">
              <Icon name="close" :size="10" />
            </button>
          </span>
        </template>

        <button
          type="button"
          class="mini"
          :title="tx('将当前调色烘焙导出为 .cube LUT 文件', 'Export current grade as .cube LUT')"
          @click="downloadCubeLut()"
        >
          <Icon name="download" :size="11" />
          {{ tx('导出 LUT', 'Export .cube') }}
        </button>
      </div>

      <span class="grow" />

      <!-- 烧入 LUT 并导出视频 -->
      <button
        type="button"
        class="btn solid burn-btn"
        :disabled="store.videoExporting || store.videoBusy"
        @click="exportBurnedVideo()"
      >
        <Icon name="film" :size="12" />
        <span v-if="store.videoExporting">
          {{ tx(`烧入导出中 ${store.videoExportProgress}%`, `Exporting ${store.videoExportProgress}%`) }}
        </span>
        <span v-else>{{ tx('烧入 LUT 并导出视频', 'Burn LUT & Export MP4') }}</span>
      </button>
    </div>

    <!-- 多段视频合并弹窗 -->
    <NModal :show="mergeOpen" @update:show="(v: boolean) => mergeOpen = v">
      <div class="merge-modal glass-modal-surface" role="dialog" aria-modal="true">
        <header class="mm-head">
          <h4>{{ tx('合并多段视频', 'Merge Video Clips') }}</h4>
          <button type="button" class="mini square" @click="mergeOpen = false">
            <Icon name="close" :size="12" />
          </button>
        </header>
        <p class="mm-sub">
          {{ tx('勾选要合并的视频片段并调整先后顺序，将按每段设定的截切区间首尾相连合为一段。', 'Select and order clips to merge sequentially using each clip\'s trim range.') }}
        </p>

        <div class="mm-list">
          <div
            v-for="clip in store.videoLibrary"
            :key="clip.id"
            class="mm-row"
            :class="{ checked: mergeIds.includes(clip.id) }"
            @click="toggleMergeClip(clip.id)"
          >
            <input type="checkbox" :checked="mergeIds.includes(clip.id)" @click.stop="toggleMergeClip(clip.id)" />
            <span class="mm-idx num">
              {{ mergeIds.includes(clip.id) ? mergeIds.indexOf(clip.id) + 1 : '–' }}
            </span>
            <span class="mm-name">{{ clip.name }}</span>
            <span class="mm-dur num">{{ fmtTime(clip.trim_end - clip.trim_start) }}</span>
            <div v-if="mergeIds.includes(clip.id)" class="mm-order" @click.stop>
              <button
                type="button"
                class="mini square"
                :disabled="mergeIds.indexOf(clip.id) === 0"
                @click="moveMergeClip(mergeIds.indexOf(clip.id), -1)"
              >↑</button>
              <button
                type="button"
                class="mini square"
                :disabled="mergeIds.indexOf(clip.id) === mergeIds.length - 1"
                @click="moveMergeClip(mergeIds.indexOf(clip.id), 1)"
              >↓</button>
            </div>
          </div>
        </div>

        <input
          v-model="mergeName"
          type="text"
          class="mm-input"
          :placeholder="tx('合并后片段名称（可选）', 'Merged clip name (optional)')"
        />

        <div class="mm-foot">
          <button type="button" class="btn" @click="mergeOpen = false">{{ tx('取消', 'Cancel') }}</button>
          <button
            type="button"
            class="btn solid"
            :disabled="mergeIds.length < 2"
            @click="confirmMerge"
          >
            {{ tx(`合并已选 ${mergeIds.length} 段`, `Merge ${mergeIds.length} Clips`) }}
          </button>
        </div>
      </div>
    </NModal>
  </div>
</template>

<style scoped>
.videobar {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 14px;
  background: var(--glass-sub);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border-top: 1px solid var(--line);
}
.vb-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.vb-time {
  font-size: 11px;
  color: var(--text);
  white-space: nowrap;
}
.vb-time .dim { color: var(--text-3); }

.vb-scrub-wrap {
  position: relative;
  flex: 1;
  min-width: 140px;
  height: 18px;
  display: flex;
  align-items: center;
}
.vb-trim-band {
  position: absolute;
  top: 5px;
  bottom: 5px;
  border-radius: 3px;
  background: var(--accent-soft);
  box-shadow: inset 0 0 0 1px var(--accent-line);
  pointer-events: none;
}
.vb-scrub {
  position: relative;
  z-index: 1;
  width: 100%;
  accent-color: var(--accent);
  cursor: pointer;
}
.vb-trim-readout {
  font-size: 10.5px;
  color: var(--text-3);
  white-space: nowrap;
}

.vb-group {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.vb-sep {
  width: 1px;
  height: 16px;
  background: var(--line-2);
}
.cnt {
  padding: 0 4px;
  border-radius: 99px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 9.5px;
}
.lut-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  padding: 0 6px;
  border-radius: var(--r-1);
  background: var(--accent-soft);
  box-shadow: inset 0 0 0 1px var(--accent-line);
  font-size: 11px;
  color: var(--accent-text);
}
.lut-name {
  max-width: 100px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lut-slider {
  width: 58px;
  accent-color: var(--accent);
}
.lut-pct { font-size: 10px; }
.lut-x {
  width: 16px;
  height: 16px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-3);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.lut-x:hover { color: var(--danger); }

.grow { flex: 1; min-width: 6px; }
.burn-btn { height: 26px; font-size: 11.5px; padding: 0 11px; }

.merge-modal {
  width: min(440px, 92vw);
  border-radius: var(--r-3);
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.mm-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.mm-head h4 { margin: 0; font-size: 13.5px; color: var(--text); }
.mm-sub { margin: 0; font-size: 11px; color: var(--text-3); line-height: 1.5; }
.mm-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 240px;
  overflow-y: auto;
}
.mm-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  border-radius: var(--r-2);
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--line);
  cursor: pointer;
}
.mm-row.checked {
  background: var(--accent-soft);
  box-shadow: inset 0 0 0 1px var(--accent-line);
}
.mm-idx {
  width: 16px;
  text-align: center;
  font-size: 11px;
  font-weight: 700;
  color: var(--accent-text);
}
.mm-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: var(--text);
}
.mm-dur { font-size: 10.5px; color: var(--text-3); }
.mm-order { display: flex; gap: 3px; }
.mm-input {
  width: 100%;
  height: 30px;
  padding: 0 10px;
  border-radius: var(--r-1);
  border: 1px solid var(--line-2);
  background: var(--well);
  color: var(--text);
  font-size: 12px;
}
.mm-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
