<script setup lang="ts">
/** Photoshop 式仿制图章面板：
 *  1. 先调整笔刷大小、羽化与不透明度；
 *  2. 在画面上单击即可选取取样点（无需按住 Alt，Alt+单击亦可用）；
 *  3. 再次单击或拖拽画面，立即从所选取样点开始覆盖。 */
import { computed, onMounted, watch } from 'vue'
import { NSwitch } from 'naive-ui'
import SliderRow from '@/components/SliderRow.vue'
import Icon from '@/components/Icon'
import { t, tx } from '@/lib/i18n'
import {
  useEditor, stampUndo, stampClear, toggleStampPicking,
} from '@/stores/editor'

const store = useEditor()

const isPicking = computed(() => !store.stampSourcePt || store.stampPickingSource)

function ensureStampActive(): void {
  if (store.loaded && store.activeTab === 'stamp' && store.editMode !== 'stamp') {
    store.editMode = 'stamp'
    store.stampPickingSource = !store.stampSourcePt
  }
}
onMounted(ensureStampActive)
watch(() => store.loaded, ensureStampActive)
</script>

<template>
  <div class="stamp-panel">
    <div class="step-card" :class="{ ready: !isPicking }">
      <div class="step-badge">{{ isPicking ? '1' : '2' }}</div>
      <div class="step-body">
        <div class="step-title">
          {{ isPicking
            ? tx('步骤 1：选取取样点', 'Step 1: Pick Sample Point')
            : tx('步骤 2：开始涂抹覆盖', 'Step 2: Clone & Paint') }}
        </div>
        <div class="step-desc">
          {{ isPicking
            ? tx('先调整下方笔刷大小，然后在照片上单击选取取样位置。', 'Adjust brush size below, then single-click the photo to set the sample origin.')
            : tx('再次单击或拖拽画面，即从取样点位置开始覆盖；可随时点击下方按钮重选样点。', 'Click or drag anywhere on the photo to clone from the sample point.') }}
        </div>
      </div>
    </div>

    <div class="sliders">
      <SliderRow
        :label="tx('笔刷大小', 'Brush Size')"
        :hint="t('stamp.sizeTip')"
        :min="2"
        :max="100"
        :step="1"
        :default-value="22"
        v-model="store.stampSize"
      />
      <SliderRow
        :label="t('stamp.feather')"
        :hint="t('stamp.featherTip')"
        :min="0"
        :max="100"
        :step="1"
        :default-value="35"
        v-model="store.stampFeather"
      />
      <SliderRow
        :label="t('stamp.opacity')"
        :hint="t('stamp.opacityTip')"
        :min="10"
        :max="100"
        :step="1"
        :default-value="100"
        suffix="%"
        v-model="store.stampOpacity"
      />
    </div>

    <div class="opt-row">
      <span class="opt-label">{{ t('stamp.aligned') }}</span>
      <span class="opt-desc">{{ tx('保持相对位移连续覆盖', 'Keep relative offset') }}</span>
      <NSwitch v-model:value="store.stampAligned" size="small" />
    </div>

    <div class="btn-grid">
      <button
        type="button"
        class="action-btn primary"
        :class="{ on: isPicking }"
        @click="toggleStampPicking"
      >
        <Icon name="crosshair" :size="13" />
        {{ isPicking ? tx('请在画面单击取样…', 'Click Photo to Pick…') : tx('重新选取取样点', 'Re-pick Sample') }}
      </button>

      <div class="btn-pair">
        <button type="button" class="action-btn" @click="stampUndo()">
          <Icon name="undo" :size="12" /> {{ t('stamp.undo') }}
        </button>
        <button type="button" class="action-btn danger" @click="stampClear()">
          <Icon name="trash" :size="12" /> {{ t('stamp.clear') }}
        </button>
      </div>
    </div>

    <p class="tip">
      {{ tx('快捷键：', 'Shortcuts: ') }}
      <span class="kbd">[</span> / <span class="kbd">]</span> {{ tx('调笔刷大小', 'Resize brush') }} ·
      <span class="kbd">Alt</span>+{{ tx('单击快速换样点', 'Click quick re-sample') }}
    </p>
  </div>
</template>

<style scoped>
.stamp-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.step-card {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 11px;
  border-radius: var(--r-2);
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
}
.step-card.ready {
  background: rgba(22, 163, 74, 0.14);
  border-color: rgba(34, 197, 94, 0.45);
}
.step-badge {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--accent);
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  margin-top: 1px;
}
.step-card.ready .step-badge {
  background: #16a34a;
}
.step-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.step-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}
.step-desc {
  font-size: 10.5px;
  line-height: 1.5;
  color: var(--text-2);
}

.sliders {
  display: flex;
  flex-direction: column;
}

.opt-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 2px;
}
.opt-label {
  font-size: 11.5px;
  color: var(--text-2);
  font-weight: 500;
}
.opt-desc {
  flex: 1;
  font-size: 10.5px;
  color: var(--text-3);
}

.btn-grid {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.btn-pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 30px;
  padding: 0 10px;
  border-radius: var(--r-2);
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.14s var(--ease);
}
.action-btn:hover {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--line-3);
}
.action-btn.primary.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
  font-weight: 600;
}
.action-btn.danger:hover {
  background: rgba(220, 38, 38, 0.15);
  border-color: rgba(248, 113, 113, 0.45);
  color: var(--danger);
}

.tip {
  margin: 2px 0 0;
  font-size: 10.5px;
  line-height: 1.6;
  color: var(--text-3);
}
</style>
