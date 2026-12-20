<script setup lang="ts">
/** Codex 样式思考强度仪表盘（支持点击、拖拽滑动、方向键及 Ctrl+T 快捷键循环）。
 *  档位：关闭(off) / 低(low) / 中(medium) / 高(high) / 最高(max)，另支持「自动('')」回退接口默认。
 *  拉到最高（max）时呈现绿→青→亮蓝渐变与流动发光粒子动效。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { tx } from '@/lib/i18n'
import type { ThinkingEffort } from '@/api/client'

const props = withDefaults(defineProps<{
  modelValue: ThinkingEffort
  enableShortcut?: boolean
  showAutoReset?: boolean
}>(), {
  enableShortcut: false,
  showAutoReset: true,
})

const emit = defineEmits<{
  'update:modelValue': [value: ThinkingEffort]
}>()

const STEPS: { value: ThinkingEffort; zh: string; en: string }[] = [
  { value: 'off', zh: '关闭', en: 'Off' },
  { value: 'low', zh: '低', en: 'Low' },
  { value: 'medium', zh: '中', en: 'Medium' },
  { value: 'high', zh: '高', en: 'High' },
  { value: 'max', zh: '最高', en: 'Max' },
]

interface ParticleSpec {
  id: number
  top: number
  size: number
  dur: number
  delay: number
  opacity: number
  driftY: number
}

const MAX_PARTICLES: ParticleSpec[] = [
  { id: 1,  top: 52, size: 5.2, dur: 4.4, delay: -0.4, opacity: 0.52, driftY: -2.5 },
  { id: 2,  top: 38, size: 4.4, dur: 5.1, delay: -1.7, opacity: 0.45, driftY: 2.2 },
  { id: 3,  top: 68, size: 3.4, dur: 3.8, delay: -2.9, opacity: 0.56, driftY: -2.0 },
  { id: 4,  top: 28, size: 4.0, dur: 4.9, delay: -0.9, opacity: 0.50, driftY: 2.6 },
  { id: 5,  top: 22, size: 2.6, dur: 3.6, delay: -3.2, opacity: 0.62, driftY: 1.5 },
  { id: 6,  top: 54, size: 5.5, dur: 5.6, delay: -2.1, opacity: 0.50, driftY: -2.4 },
  { id: 7,  top: 76, size: 2.8, dur: 4.0, delay: -1.2, opacity: 0.58, driftY: -1.8 },
  { id: 8,  top: 48, size: 3.0, dur: 3.9, delay: -3.6, opacity: 0.64, driftY: 2.0 },
  { id: 9,  top: 58, size: 5.8, dur: 4.7, delay: -0.6, opacity: 0.60, driftY: -2.2 },
  { id: 10, top: 24, size: 4.2, dur: 4.2, delay: -2.5, opacity: 0.66, driftY: 2.4 },
  { id: 11, top: 40, size: 5.0, dur: 5.3, delay: -1.4, opacity: 0.68, driftY: -1.6 },
  { id: 12, top: 74, size: 5.2, dur: 4.5, delay: -3.1, opacity: 0.64, driftY: -2.0 },
  { id: 13, top: 20, size: 2.8, dur: 3.5, delay: -0.2, opacity: 0.72, driftY: 1.8 },
  { id: 14, top: 62, size: 3.6, dur: 4.8, delay: -2.0, opacity: 0.55, driftY: 2.2 },
  { id: 15, top: 34, size: 3.2, dur: 4.1, delay: -3.9, opacity: 0.58, driftY: -1.9 },
  { id: 16, top: 66, size: 4.6, dur: 5.0, delay: -1.0, opacity: 0.54, driftY: 1.6 },
]

const trackEl = ref<HTMLDivElement | null>(null)
const dragging = ref(false)

const isAuto = computed(() => !props.modelValue)
const isMax = computed(() => props.modelValue === 'max')

const activeIndex = computed(() => {
  if (!props.modelValue) return 2
  const idx = STEPS.findIndex((s) => s.value === props.modelValue)
  return idx >= 0 ? idx : 2
})

const currentLabel = computed(() => {
  if (!props.modelValue) return tx('自动', 'Auto')
  const hit = STEPS.find((s) => s.value === props.modelValue)
  return hit ? tx(hit.zh, hit.en) : tx('自动', 'Auto')
})

const PAD_PX = 14

function stepPercent(idx: number): number {
  return (idx / (STEPS.length - 1)) * 100
}

const thumbLeftStyle = computed(() => {
  const ratio = activeIndex.value / (STEPS.length - 1)
  return `calc(${PAD_PX}px + (100% - ${PAD_PX * 2}px) * ${ratio})`
})

const fillWidthStyle = computed(() => {
  const ratio = activeIndex.value / (STEPS.length - 1)
  return `calc(${PAD_PX * 2}px + (100% - ${PAD_PX * 2}px) * ${ratio})`
})

function pickFromClientX(clientX: number): void {
  const el = trackEl.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  const usable = Math.max(1, rect.width - PAD_PX * 2)
  const rel = Math.min(1, Math.max(0, (clientX - rect.left - PAD_PX) / usable))
  const idx = Math.round(rel * (STEPS.length - 1))
  const next = STEPS[idx]?.value ?? 'medium'
  if (next !== props.modelValue) emit('update:modelValue', next)
}

function onPointerDown(e: PointerEvent): void {
  if (e.button !== 0) return
  dragging.value = true
  trackEl.value?.setPointerCapture(e.pointerId)
  pickFromClientX(e.clientX)
}

function onPointerMove(e: PointerEvent): void {
  if (!dragging.value) return
  pickFromClientX(e.clientX)
}

function onPointerUp(e: PointerEvent): void {
  if (!dragging.value) return
  dragging.value = false
  try { trackEl.value?.releasePointerCapture(e.pointerId) } catch { /* ignore */ }
}

function cycleNext(): void {
  const order: ThinkingEffort[] = ['off', 'low', 'medium', 'high', 'max', '']
  const cur = order.indexOf(props.modelValue)
  const next = order[(cur + 1) % order.length]
  emit('update:modelValue', next)
}

function onTrackKeyDown(e: KeyboardEvent): void {
  if (e.key === 'ArrowRight' || e.key === 'ArrowUp') {
    e.preventDefault()
    const nextIdx = Math.min(STEPS.length - 1, activeIndex.value + 1)
    emit('update:modelValue', STEPS[nextIdx].value)
  } else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') {
    e.preventDefault()
    const nextIdx = Math.max(0, activeIndex.value - 1)
    emit('update:modelValue', STEPS[nextIdx].value)
  }
}

function onWindowKeyDown(e: KeyboardEvent): void {
  if (!props.enableShortcut) return
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 't') {
    e.preventDefault()
    cycleNext()
  }
}

onMounted(() => {
  if (props.enableShortcut) window.addEventListener('keydown', onWindowKeyDown)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onWindowKeyDown)
})
</script>

<template>
  <div class="tg-wrap">
    <div class="tg-head">
      <div class="tg-title">
        <span class="tg-label">{{ tx('思考强度', 'Thinking Effort') }}</span>
        <span class="tg-val" :class="{ muted: modelValue === 'off', max: isMax }">{{ currentLabel }}</span>
      </div>
      <div class="tg-right">
        <button
          v-if="showAutoReset && !isAuto"
          type="button"
          class="tg-auto-btn"
          :title="tx('恢复跟随接口默认设置', 'Reset to provider default')"
          @click="emit('update:modelValue', '')"
        >
          {{ tx('自动', 'Auto') }}
        </button>
        <button
          v-if="enableShortcut"
          type="button"
          class="tg-kbd"
          :title="tx('点击或按 Ctrl+T 切换思考强度', 'Click or press Ctrl+T to cycle thinking effort')"
          @click="cycleNext"
        >
          Ctrl+T
        </button>
      </div>
    </div>

    <div
      ref="trackEl"
      class="tg-track"
      :class="{ dragging, off: modelValue === 'off', auto: isAuto, max: isMax }"
      role="slider"
      tabindex="0"
      :aria-label="tx('思考强度', 'Thinking Effort')"
      :aria-valuemin="0"
      :aria-valuemax="STEPS.length - 1"
      :aria-valuenow="activeIndex"
      :aria-valuetext="currentLabel"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
      @keydown="onTrackKeyDown"
    >
      <div class="tg-fill" :style="{ width: fillWidthStyle }">
        <!-- 拉到「最高」时呈现流动发光粒子动效 -->
        <div v-if="isMax" class="tg-particles" aria-hidden="true">
          <span
            v-for="p in MAX_PARTICLES"
            :key="p.id"
            class="tg-particle"
            :style="{
              top: `${p.top}%`,
              width: `${p.size}px`,
              height: `${p.size}px`,
              animationDuration: `${p.dur}s`,
              animationDelay: `${p.delay}s`,
              '--p-op': p.opacity,
              '--p-dy': `${p.driftY}px`,
            } as any"
          />
        </div>
      </div>

      <span
        v-for="(s, idx) in STEPS"
        v-show="!isMax"
        :key="s.value"
        class="tg-dot"
        :class="{ filled: idx <= activeIndex, active: idx === activeIndex }"
        :style="{ left: `calc(${PAD_PX}px + (100% - ${PAD_PX * 2}px) * ${stepPercent(idx) / 100})` }"
        :title="tx(s.zh, s.en)"
      />

      <div class="tg-thumb" :style="{ left: thumbLeftStyle }" />
    </div>
  </div>
</template>

<style scoped>
.tg-wrap {
  display: flex;
  flex-direction: column;
  gap: 9px;
  width: 100%;
  user-select: none;
}

.tg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.tg-title {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}

.tg-label {
  font-size: 12.5px;
  color: var(--text-3);
  font-weight: 500;
}

.tg-val {
  font-size: 14.5px;
  font-weight: 700;
  color: var(--text);
  letter-spacing: 0.01em;
}

.tg-val.muted {
  color: var(--text-3);
}

.tg-right {
  display: flex;
  align-items: center;
  gap: 5px;
  flex: none;
}

.tg-auto-btn {
  height: 20px;
  padding: 0 7px;
  border: 1px solid var(--line-2);
  border-radius: 6px;
  background: transparent;
  color: var(--text-3);
  font-size: 10.5px;
  cursor: pointer;
  transition: all 0.14s var(--ease);
}

.tg-auto-btn:hover {
  color: var(--text);
  border-color: var(--accent-line);
  background: var(--surface-1);
}

.tg-kbd {
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: var(--surface-2);
  color: var(--text-2);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.14s var(--ease), border-color 0.14s var(--ease);
}

.tg-kbd:hover {
  background: var(--surface-3);
  border-color: var(--line-3);
  color: var(--text);
}

.tg-track {
  position: relative;
  width: 100%;
  height: 28px;
  border-radius: 999px;
  background: rgba(128, 128, 128, 0.22);
  box-shadow: inset 0 0 0 1px var(--line-2);
  cursor: pointer;
  touch-action: none;
  outline: none;
}

:global(:root[data-theme-mode="light"]) .tg-track {
  background: #e5e7eb;
  box-shadow: inset 0 0 0 1px rgba(15, 23, 42, 0.10);
}

:global(:root[data-theme-mode="dark"]) .tg-track {
  background: rgba(148, 163, 184, 0.18);
  box-shadow: inset 0 0 0 1px rgba(148, 163, 184, 0.22);
}

.tg-track:focus-visible {
  box-shadow: 0 0 0 2px var(--accent-line);
}

.tg-fill {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  border-radius: 999px;
  overflow: hidden;
  background: linear-gradient(90deg, #16803c, #198744);
  transition: width 0.16s var(--ease), background 0.28s var(--ease);
  pointer-events: none;
}

.tg-track.dragging .tg-fill,
.tg-track.dragging .tg-thumb {
  transition: none;
}

.tg-track.off .tg-fill {
  background: rgba(148, 163, 184, 0.45);
}

.tg-track.auto .tg-fill {
  background: linear-gradient(90deg, #1b7f49, #229954);
  opacity: 0.78;
}

/* 最高档：绿 → 青 → 亮蓝流动渐变 + 轻微流光背景 */
.tg-track.max .tg-fill {
  background: linear-gradient(
    90deg,
    #0e7a34 0%,
    #088f5b 26%,
    #0694a2 54%,
    #0284c7 78%,
    #0074ff 100%
  );
  box-shadow: 0 0 14px rgba(0, 128, 255, 0.28);
}

.tg-particles {
  position: absolute;
  inset: 0;
  overflow: hidden;
  border-radius: 999px;
  pointer-events: none;
}

.tg-particle {
  position: absolute;
  right: 0;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(255, 255, 255, 0.95) 0%, rgba(190, 240, 255, 0.55) 58%, rgba(255, 255, 255, 0) 100%);
  box-shadow: 0 0 6px rgba(186, 230, 253, 0.65);
  will-change: transform, opacity;
  animation-name: tg-flow;
  animation-timing-function: linear;
  animation-iteration-count: infinite;
}

@keyframes tg-flow {
  0% {
    transform: translate3d(12px, 0, 0) scale(0.75);
    opacity: 0;
  }
  15% {
    opacity: var(--p-op, 0.55);
  }
  50% {
    transform: translate3d(-140px, var(--p-dy, -2px), 0) scale(1.08);
    opacity: calc(var(--p-op, 0.55) * 1.15);
  }
  85% {
    opacity: var(--p-op, 0.55);
  }
  100% {
    transform: translate3d(-310px, 0, 0) scale(0.8);
    opacity: 0;
  }
}

.tg-dot {
  position: absolute;
  top: 50%;
  width: 5px;
  height: 5px;
  margin-left: -2.5px;
  margin-top: -2.5px;
  border-radius: 50%;
  background: rgba(100, 116, 139, 0.55);
  pointer-events: none;
  z-index: 1;
}

.tg-dot.filled {
  background: rgba(255, 255, 255, 0.46);
}

.tg-dot.active {
  opacity: 0;
}

.tg-thumb {
  position: absolute;
  top: 50%;
  width: 26px;
  height: 26px;
  margin-left: -13px;
  margin-top: -13px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.28), 0 0 0 1px rgba(0, 0, 0, 0.06);
  z-index: 2;
  transition: left 0.16s var(--ease), transform 0.14s var(--ease);
  pointer-events: none;
}

.tg-track:hover .tg-thumb {
  transform: scale(1.04);
}

.tg-track.dragging .tg-thumb {
  transform: scale(1.08);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.34), 0 0 0 2px rgba(22, 163, 74, 0.35);
}

.tg-track.max.dragging .tg-thumb {
  box-shadow: 0 2px 10px rgba(0, 116, 255, 0.42), 0 0 0 2px rgba(56, 189, 248, 0.5);
}
</style>
