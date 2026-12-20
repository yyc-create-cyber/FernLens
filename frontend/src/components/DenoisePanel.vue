<script setup lang="ts">
/** 图片降噪与颗粒面板：降噪（黑白噪点）/ 降噪-杂色（彩色噪点）/ 增加噪点（黑白噪点），支持 GPU 运算。 */
import { computed } from 'vue'
import SliderRow from '@/components/SliderRow.vue'
import Icon from '@/components/Icon'
import { HINT } from '@/lib/hints'
import { t, tx } from '@/lib/i18n'
import { useEditor, targetAdj, notifyChanged, notifyCommitted } from '@/stores/editor'

const store = useEditor()
const target = computed(() => targetAdj())

const hasChanges = computed(() =>
  (target.value.denoise || 0) !== 0
  || (target.value.denoise_color || 0) !== 0
  || (target.value.grain || 0) !== 0,
)

function resetNoise(): void {
  target.value.denoise = 0
  target.value.denoise_color = 0
  target.value.grain = 0
  notifyCommitted()
}
</script>

<template>
  <div class="denoise-panel">
    <div class="dn-head">
      <span class="dn-title">{{ tx('图片降噪与噪点', 'Denoise & Grain') }}</span>
      <span class="gpu-badge" :class="{ on: store.meta?.gpu }">
        <span class="gpu-dot" />
        {{ store.meta?.gpu ? tx('GPU 加速', 'GPU Accelerated') : tx('CPU 运算', 'CPU Mode') }}
      </span>
    </div>

    <div class="dn-card">
      <div class="dn-card-sub">{{ tx('针对黑白 / 亮度噪点（保边平滑）', 'Luminance / B&W noise reduction') }}</div>
      <SliderRow
        :label="t('param.denoise')"
        :hint="HINT.denoise"
        :min="0"
        :max="100"
        v-model="target.denoise"
        @input="notifyChanged()"
        @release="notifyCommitted()"
      />
    </div>

    <div class="dn-card">
      <div class="dn-card-sub">{{ tx('针对彩色噪点 / 色斑（不损清晰度）', 'Chroma / color noise reduction') }}</div>
      <SliderRow
        :label="t('param.denoise_color')"
        :hint="HINT.denoise_color"
        :min="0"
        :max="100"
        v-model="target.denoise_color"
        @input="notifyChanged()"
        @release="notifyCommitted()"
      />
    </div>

    <div class="dn-card">
      <div class="dn-card-sub">{{ tx('针对黑白噪点 / 胶片质感颗粒', 'Monochrome / B&W film grain') }}</div>
      <SliderRow
        :label="t('param.grain')"
        :hint="HINT.grain"
        :min="0"
        :max="100"
        v-model="target.grain"
        @input="notifyChanged()"
        @release="notifyCommitted()"
      />
    </div>

    <div class="dn-footer">
      <button type="button" class="mini" :disabled="!hasChanges" @click="resetNoise">
        <Icon name="reset" :size="11" />
        {{ tx('重置降噪参数', 'Reset Denoise & Grain') }}
      </button>
    </div>

    <p class="dn-tip">
      {{ tx(
        '三项功能均支持 OpenCL GPU 硬件加速运算；若当前设备不支持 GPU 则自动无缝回退到 CPU 多核运算。',
        'All three controls support OpenCL GPU acceleration with automatic multi-core CPU fallback.',
      ) }}
    </p>
  </div>
</template>

<style scoped>
.denoise-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.dn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.dn-title {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-2);
  letter-spacing: 0.03em;
}
.gpu-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 99px;
  font-size: 10px;
  color: var(--text-3);
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--line);
}
.gpu-badge.on {
  color: var(--success);
  background: rgba(74, 222, 128, 0.12);
  box-shadow: inset 0 0 0 1px rgba(74, 222, 128, 0.35);
}
.gpu-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}
.dn-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 9px 10px 6px;
  border-radius: var(--r-2);
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--line);
}
.dn-card-sub {
  font-size: 10px;
  color: var(--text-3);
  letter-spacing: 0.01em;
}
.dn-footer {
  display: flex;
  justify-content: flex-end;
}
.dn-tip {
  margin: 2px 0 0;
  font-size: 10.5px;
  line-height: 1.55;
  color: var(--text-3);
}
</style>
