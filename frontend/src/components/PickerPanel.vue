<script setup lang="ts">
/** 取色器面板：从图像取色 / 8 个预设色相（可再微调）/ 取色点列表。
 *  对照旧 PickerPanel + _PickerRow 行为；滑块统一用 MiniSlider。 */
import { computed } from 'vue'
import type { PickerState } from '@/api/types'
import MiniSlider from '@/components/MiniSlider.vue'
import Icon from '@/components/Icon'
import { HS_PRESETS, presetColor } from '@/lib/presets'
import { HINT } from '@/lib/hints'
import { t, tx } from '@/lib/i18n'
import { useEditor, notifyChanged, notifyCommitted,
         armNewPick, armRepick, cancelPick, newPresetPicker, deletePicker } from '@/stores/editor'

const props = defineProps<{ pickers: PickerState[] }>()
const store = useEditor()

const pickers = computed(() => props.pickers)

function swatchCss(color: [number, number, number]): string {
  const [r, g, b] = color.map(c => Math.round(c * 255))
  return `rgb(${r},${g},${b})`
}
function dotCss(hue: number): string {
  const [r, g, b] = presetColor(hue).map(c => Math.round(c * 255))
  return `background: rgb(${r},${g},${b})`
}
function setField(i: number, field: 'span' | 'hue_shift' | 'saturation' | 'luminance', v: number): void {
  const p = pickers.value[i]
  if (!p) return
  ;(p as unknown as Record<string, number>)[field] = v
  notifyChanged()
}

const hint = computed(() => {
  if (store.pickTarget === 'new') return t('picker.samplingBtn')
  if (typeof store.pickTarget === 'number') return tx(`在图像上单击以更新取色点 ${store.pickTarget + 1}…`, `Click image to re-sample point ${store.pickTarget + 1}…`)
  return ''
})
</script>

<template>
  <div class="picker-panel">
    <button
      class="pick-btn"
      :class="{ armed: store.pickTarget === 'new' }"
      @click="store.pickTarget === 'new' ? cancelPick() : armNewPick()"
    >
      <Icon name="plus" :size="12" /> {{ store.pickTarget === 'new' ? t('picker.samplingBtn') : t('picker.sampleBtn') }}
    </button>
    <div v-if="hint" class="hint">{{ hint }}</div>
    <div v-if="store.pickWarning" class="warn-banner">{{ store.pickWarning }}</div>

    <div class="presets">
      <button
        v-for="p in HS_PRESETS"
        :key="p.name"
        class="dot"
        :style="dotCss(p.hue)"
        :title="`${p.name} (${p.hue}°)`"
        @click="newPresetPicker(p.hue)"
      />
    </div>

    <div v-if="!pickers.length" class="empty">
      {{ t('picker.empty') }}
    </div>

    <div
      v-for="(p, i) in pickers"
      :key="i"
      class="row"
      :class="{ selected: store.pickSelected === i }"
      @click="store.pickSelected = i"
    >
      <div class="row-head">
        <span class="swatch" :style="{ background: swatchCss(p.color) }" />
        <span class="info">
          <span class="num">{{ tx('色相', 'Hue') }} {{ p.hue.toFixed(0) }}°</span>
          <span class="range num">±{{ p.span.toFixed(0) }}°</span>
        </span>
        <button class="mini square" :title="t('picker.sampleBtn')" @click.stop="armRepick(i)">
          <Icon name="eye" :size="11" />
        </button>
        <button class="mini square danger" :title="t('picker.remove')" @click.stop="deletePicker(i)">
          <Icon name="close" :size="11" />
        </button>
      </div>
      <div class="row-sliders">
        <MiniSlider :label="t('picker.range')" :hint="HINT.pickerSpan" :value="p.span"
                    :min="5" :max="180" :label-width="52" suffix="°"
                    @update:value="(v: number) => setField(i, 'span', v)"
                    @release="notifyCommitted" />
        <MiniSlider :label="t('picker.hue')" :hint="HINT.pickerHue" :value="p.hue_shift"
                    :min="-60" :max="60" :label-width="52" suffix="°"
                    @update:value="(v: number) => setField(i, 'hue_shift', v)"
                    @release="notifyCommitted" />
        <MiniSlider :label="t('picker.sat')" :hint="HINT.pickerSat" :value="p.saturation"
                    :min="-100" :max="100" :label-width="52"
                    @update:value="(v: number) => setField(i, 'saturation', v)"
                    @release="notifyCommitted" />
        <MiniSlider :label="t('picker.lum')" :hint="HINT.pickerLum" :value="p.luminance"
                    :min="-100" :max="100" :label-width="52"
                    @update:value="(v: number) => setField(i, 'luminance', v)"
                    @release="notifyCommitted" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.picker-panel { display: flex; flex-direction: column; gap: 9px; }
.pick-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 28px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--r-1);
  background: var(--bg-surface-subtle);
  color: var(--ink-secondary);
  font-size: 12px;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), color 0.14s var(--ease), border-color 0.14s var(--ease);
}
.pick-btn:hover { background: var(--bg-hover); border-color: var(--border-default); color: var(--ink-primary); }
.pick-btn.armed {
  background: var(--accent-soft);
  color: var(--accent-text);
  border-color: var(--accent-line);
}
.hint { font-size: 11px; color: var(--accent-text); }
.warn-banner {
  padding: 6px 9px;
  border-radius: var(--r-1);
  background: var(--status-warn-bg);
  border: 1px solid var(--status-warn-ink);
  color: var(--status-warn-ink);
  font-size: 11.5px;
  line-height: 1.45;
}
.presets {
  display: grid;
  grid-template-columns: repeat(8, 1fr);
  gap: 6px;
}
.dot {
  width: 100%;
  aspect-ratio: 1;
  border: 1px solid var(--border-default);
  border-radius: 50%;
  cursor: pointer;
  transition: transform 0.14s var(--ease), border-color 0.14s var(--ease);
}
.dot:hover {
  transform: scale(1.1);
  border-color: var(--ink-primary);
}
.empty {
  padding: 10px 12px;
  border-radius: var(--r-2);
  background: var(--bg-surface-subtle);
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--ink-muted);
}
.row {
  border-radius: var(--r-2);
  background: var(--bg-surface-subtle);
  border: 1px solid var(--border-subtle);
  padding: 7px 9px;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), border-color 0.14s var(--ease);
}
.row:hover { background: var(--bg-hover); }
.row.selected {
  background: var(--accent-soft);
  border-color: var(--accent-line);
}
.row-head { display: flex; align-items: center; gap: 7px; margin-bottom: 4px; }
.swatch {
  width: 18px;
  height: 18px;
  border-radius: var(--r-1);
  border: 1px solid var(--border-default);
  flex: none;
}
.info { display: flex; align-items: baseline; gap: 8px; flex: 1; min-width: 0; }
.info .num { font-size: 11.5px; color: var(--ink-secondary); }
.info .range { font-size: 11px; color: var(--ink-muted); }
.row-sliders { display: flex; flex-direction: column; }
</style>
