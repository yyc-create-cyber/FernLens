<script setup lang="ts">
/** 图片降噪与颗粒面板：降噪（黑白噪点）/ 降噪-杂色（彩色噪点）/ 增加噪点（黑白噪点）。 */
import { computed } from 'vue'
import SliderRow from '@/components/SliderRow.vue'
import Icon from '@/components/Icon'
import { HINT } from '@/lib/hints'
import { t, tx } from '@/lib/i18n'
import { targetAdj, notifyChanged, notifyCommitted } from '@/stores/editor'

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
      <span class="block-title">{{ tx('降噪与颗粒', 'Denoise & Grain') }}</span>
      <button type="button" class="mini" :disabled="!hasChanges" @click="resetNoise">
        <Icon name="reset" :size="11" />
        {{ tx('重置', 'Reset') }}
      </button>
    </div>

    <div class="dn-sliders">
      <SliderRow
        :label="t('param.denoise')"
        :hint="HINT.denoise"
        :min="0"
        :max="100"
        v-model="target.denoise"
        @input="notifyChanged()"
        @release="notifyCommitted()"
      />
      <SliderRow
        :label="t('param.denoise_color')"
        :hint="HINT.denoise_color"
        :min="0"
        :max="100"
        v-model="target.denoise_color"
        @input="notifyChanged()"
        @release="notifyCommitted()"
      />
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
  </div>
</template>

<style scoped>
.denoise-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 420px;
}
.dn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.dn-sliders {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
</style>
