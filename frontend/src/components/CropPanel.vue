<script setup lang="ts">
/** 裁剪与旋转面板：
 *  1. 快速旋转（左转 90° / 右转 90° / 旋转 180°）与镜像翻转（水平 / 垂直）；
 *  2. 拉直角度滑块（-45° ~ +45°）实时预览；
 *  3. 多种常用画幅比例预设，实时约束画布裁剪框并显示裁剪像素尺寸。 */
import { computed, onMounted, watch } from 'vue'
import SliderRow from '@/components/SliderRow.vue'
import Icon from '@/components/Icon'
import { HINT } from '@/lib/hints'
import { t, tx } from '@/lib/i18n'
import {
  useEditor, enterCrop, cancelCrop, applyCrop, resetCropBox,
  setCropAspect, rotate90, rotate180, flipImage,
} from '@/stores/editor'

const store = useEditor()

const RATIOS = computed(() => [
  { key: 'free', label: t('crop.ratioFree') },
  { key: 'orig', label: t('crop.ratioOrig') },
  { key: '1:1', label: '1:1' },
  { key: '3:2', label: '3:2' },
  { key: '4:3', label: '4:3' },
  { key: '16:9', label: '16:9' },
  { key: '3:2:t', label: '2:3' },
  { key: '4:3:t', label: '3:4' },
  { key: '16:9:t', label: '9:16' },
])

const cropDims = computed(() => {
  const r = store.cropRect
  if (!r || !store.width || !store.height) {
    return { w: store.width, h: store.height }
  }
  const w = Math.max(1, Math.round((r.x1 - r.x0) * store.width))
  const h = Math.max(1, Math.round((r.y1 - r.y0) * store.height))
  return { w, h }
})

const hasCropChange = computed(() => {
  const r = store.cropRect
  const rectChanged = !!r && (
    Math.abs(r.x0) > 1e-4 || Math.abs(r.y0) > 1e-4
    || Math.abs(r.x1 - 1) > 1e-4 || Math.abs(r.y1 - 1) > 1e-4
  )
  return rectChanged || Math.abs(store.cropAngle) > 1e-4
})

function nudgeAngle(delta: number): void {
  const next = Math.max(-45, Math.min(45, Math.round((store.cropAngle + delta) * 10) / 10))
  store.cropAngle = next
}

function ensureCropActive(): void {
  if (store.loaded && store.mediaType !== 'video' && store.activeTab === 'crop' && store.editMode !== 'crop') {
    enterCrop()
  }
}

onMounted(ensureCropActive)
watch(() => store.loaded, ensureCropActive)
</script>

<template>
  <div class="crop-panel">
    <!-- 旋转与翻转 -->
    <section class="cp-sec">
      <div class="block-title">{{ tx('旋转与翻转', 'Rotate & Flip') }}</div>
      <div class="btn-tri">
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending"
          :title="t('crop.rotateL')"
          @click="rotate90(false)"
        >
          <Icon name="rotateL" :size="13" />
          <span>{{ tx('左转 90°', '90° L') }}</span>
        </button>
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending"
          :title="t('crop.rotateR')"
          @click="rotate90(true)"
        >
          <Icon name="rotateR" :size="13" />
          <span>{{ tx('右转 90°', '90° R') }}</span>
        </button>
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending"
          :title="t('crop.rotate180')"
          @click="rotate180()"
        >
          <Icon name="rotate180" :size="13" />
          <span>180°</span>
        </button>
      </div>
      <div class="btn-pair">
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending"
          :title="t('crop.flipH')"
          @click="flipImage(true)"
        >
          <Icon name="flipH" :size="13" />
          <span>{{ t('crop.flipH') }}</span>
        </button>
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending"
          :title="t('crop.flipV')"
          @click="flipImage(false)"
        >
          <Icon name="flipV" :size="13" />
          <span>{{ t('crop.flipV') }}</span>
        </button>
      </div>
    </section>

    <!-- 自由拉直 -->
    <section class="cp-sec">
      <div class="block-title">{{ tx('自由旋转 / 拉直', 'Straighten') }}</div>
      <SliderRow
        :label="t('crop.angle')"
        :hint="HINT.cropAngle"
        :min="-45"
        :max="45"
        :step="0.1"
        :decimals="1"
        :default-value="0"
        suffix="°"
        v-model="store.cropAngle"
      />
      <div class="angle-steps">
        <button type="button" class="mini" @click="nudgeAngle(-15)">-15°</button>
        <button type="button" class="mini" @click="nudgeAngle(-5)">-5°</button>
        <button type="button" class="mini" :class="{ on: Math.abs(store.cropAngle) < 0.05 }" @click="store.cropAngle = 0">0°</button>
        <button type="button" class="mini" @click="nudgeAngle(5)">+5°</button>
        <button type="button" class="mini" @click="nudgeAngle(15)">+15°</button>
      </div>
    </section>

    <!-- 裁剪画幅比例 -->
    <section class="cp-sec">
      <div class="sec-row">
        <span class="block-title">{{ tx('裁剪比例', 'Aspect Ratio') }}</span>
        <span class="dim-badge num">{{ cropDims.w }} × {{ cropDims.h }} px</span>
      </div>
      <div class="ratio-grid">
        <button
          v-for="item in RATIOS"
          :key="item.key"
          type="button"
          class="ratio-btn"
          :class="{ on: store.cropAspect === item.key }"
          @click="setCropAspect(item.key)"
        >
          {{ item.label }}
        </button>
      </div>
    </section>

    <!-- 应用 / 重置 / 取消 -->
    <section class="cp-actions">
      <button
        type="button"
        class="btn solid full"
        :disabled="store.cropPending"
        @click="applyCrop()"
      >
        <Icon name="check" :size="13" />
        <span>{{ t('crop.apply') }}</span>
      </button>
      <div class="btn-pair">
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending || !hasCropChange"
          @click="resetCropBox()"
        >
          <Icon name="reset" :size="12" />
          <span>{{ t('crop.reset') }}</span>
        </button>
        <button
          type="button"
          class="cp-btn"
          :disabled="store.cropPending"
          @click="cancelCrop()"
        >
          <Icon name="close" :size="12" />
          <span>{{ t('crop.done') }}</span>
        </button>
      </div>
    </section>

    <p class="tip">
      {{ tx('拖拽画面上的裁剪框边角或内部即可裁切；', 'Drag crop handles or inside the frame to crop; ') }}
      <span class="kbd">Enter</span> {{ t('crop.apply') }} ·
      <span class="kbd">Esc</span> {{ t('crop.done') }} ·
      <span class="kbd">C</span> {{ tx('切换裁剪', 'Toggle Crop') }}
    </p>
  </div>
</template>

<style scoped>
.crop-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.cp-sec {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}

.sec-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.dim-badge {
  font-size: 10.5px;
  color: var(--accent-text);
  background: var(--accent-soft);
  padding: 1px 7px;
  border-radius: 4px;
}

.btn-tri {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.btn-pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.cp-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 30px;
  padding: 0 8px;
  border-radius: var(--r-2);
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.14s var(--ease), color 0.14s var(--ease), border-color 0.14s var(--ease);
}

.cp-btn:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--line-3);
}

.cp-btn:disabled {
  opacity: 0.38;
  cursor: default;
}

.angle-steps {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 4px;
}

.ratio-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 5px;
}

.ratio-btn {
  height: 27px;
  padding: 0 6px;
  border-radius: var(--r-1);
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease), border-color 0.14s var(--ease);
}

.ratio-btn:hover {
  background: var(--surface-2);
  color: var(--text);
}

.ratio-btn.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
  font-weight: 600;
}

.cp-actions {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.btn.full {
  width: 100%;
  justify-content: center;
}

.tip {
  margin: 0;
  font-size: 10.5px;
  line-height: 1.6;
  color: var(--text-3);
}
</style>
