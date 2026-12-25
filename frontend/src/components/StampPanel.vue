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
    <div class="status-strip" :class="{ ready: !isPicking }">
      <span class="status-dot" />
      <span class="status-text">
        {{ isPicking
          ? tx('点击画面选取取样点', 'Click photo to pick sample point')
          : tx('就绪，可拖拽涂抹', 'Ready to clone & paint') }}
      </span>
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
  </div>
</template>

<style scoped>
.stamp-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-width: 420px;
}

.status-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: var(--r-2);
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
  color: var(--accent-text);
}
.status-strip.ready {
  background: var(--status-ok-bg);
  border-color: var(--border-default);
  color: var(--status-ok-ink);
}
.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex: none;
}
.status-text {
  font-size: 12px;
  font-weight: 500;
}

.sliders {
  display: flex;
  flex-direction: column;
}

.opt-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 2px;
}
.opt-label {
  font-size: 12px;
  color: var(--ink-secondary);
  font-weight: 500;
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
  border: 1px solid var(--border-default);
  background: var(--bg-surface-subtle);
  color: var(--ink-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), border-color 0.14s var(--ease), color 0.14s var(--ease);
}
.action-btn:hover {
  background: var(--bg-hover);
  color: var(--ink-primary);
  border-color: var(--border-strong);
}
.action-btn.primary.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
  font-weight: 600;
}
.action-btn.danger:hover {
  background: var(--status-err-bg);
  border-color: var(--status-err-ink);
  color: var(--status-err-ink);
}
</style>
