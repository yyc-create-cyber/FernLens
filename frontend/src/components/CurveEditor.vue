<script setup lang="ts">
/** 曲线编辑器：对照旧 ui_widgets.CurveEditor。
 *  四通道（RGB/红/绿/蓝），网格 + 虚线对角线 + 直方图背景，其它通道淡色上下文；
 *  左键拖点（端点钉在 x=0/1）、空白处按下即加点并直接拖动、双击加点、右键删点（端点除外）。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { buildLut } from '@/lib/curve'
import { CURVE_CHANNEL_COLORS, CURVE_CHANNEL_LABELS } from '@/lib/presets'
import { vTip } from '@/lib/tip'
import { effectiveMode, getCanvasPalette, themeId } from '@/lib/theme'
import { t, tx } from '@/lib/i18n'
import type { CurveChannel, CurvePoints } from '@/api/types'
import { CURVE_CHANNELS, defaultCurves } from '@/api/types'
import Icon from '@/components/Icon'
import type { HistData } from '@/api/client'

const props = defineProps<{
  curves: Record<CurveChannel, CurvePoints>
  hist: HistData | null
}>()

const emit = defineEmits<{
  (e: 'changed', ch: CurveChannel, pts: CurvePoints): void
  (e: 'committed', ch: CurveChannel, pts: CurvePoints): void
}>()

const MARGIN = 12
const HIT_RADIUS = 13        // 命中半径（px）：9 → 13，窄面板下也能稳稳点中
const ADD_TOLERANCE = 5      // 空白处加点时与已有点的 x 最小间距（px）
const LUT_SIZE = 2048
const GAP = 1 / 512

const wrap = ref<HTMLDivElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
const channel = ref<CurveChannel>('master')

/* 曲线通道说明：主通道改明暗，单通道改颜色倾向——这是最容易用错的地方，
   所以每个通道各给一句，悬停曲线区域时按当前通道显示。 */
const CHANNEL_HINT: Record<string, string> = {
  master: '主通道：改整体明暗映射。往左上拉整体变亮，往右下压变暗；S 形曲线（暗部压、亮部提）加对比，反 S 降对比。',
  red: '红通道：曲线上移加红、下移减红（等价于加青）。适合修肤色偏红或天空偏品红。',
  green: '绿通道：上移加绿、下移加品红。白平衡微调后仍偏绿时用它校正。',
  blue: '蓝通道：上移加蓝、下移加黄。给阴影加蓝、给高光加黄是最常用的「电影感」手法。',
}
const channelHint = computed(() =>
  tx(CHANNEL_HINT[channel.value] || '', t('curve.tip')),
)
function channelLabel(ch: CurveChannel): string {
  const map: Record<CurveChannel, string> = {
    master: tx(CURVE_CHANNEL_LABELS[ch], 'RGB'),
    red: tx(CURVE_CHANNEL_LABELS[ch], 'Red'),
    green: tx(CURVE_CHANNEL_LABELS[ch], 'Green'),
    blue: tx(CURVE_CHANNEL_LABELS[ch], 'Blue'),
  }
  return map[ch]
}

let dragIndex: number | null = null
let selected: number | null = null
let sizeDirty = true

function points(): CurvePoints {
  return props.curves[channel.value] ?? []
}

// ---- 坐标变换（对照 _to_widget / _to_image）----
function plotRect() {
  const el = wrap.value!
  const w = Math.max(el.clientWidth - 2 * MARGIN, 1)
  const h = Math.max(el.clientHeight - 2 * MARGIN, 1)
  return { left: MARGIN, top: MARGIN, w, h }
}
function toWidget(x: number, y: number): [number, number] {
  const r = plotRect()
  return [r.left + x * r.w, r.top + (1 - y) * r.h]
}
function toImage(px: number, py: number): [number, number] {
  const r = plotRect()
  return [(px - r.left) / Math.max(r.w, 1e-6), 1 - (py - r.top) / Math.max(r.h, 1e-6)]
}

// ---- 绘制 ----
function drawHistogramLayer(
  ctx: CanvasRenderingContext2D, r: ReturnType<typeof plotRect>,
  data: number[], color: string, alpha: number,
): void {
  const n = data.length
  const max = Math.max(...data)
  if (!n || max <= 0) return
  ctx.globalAlpha = alpha
  ctx.fillStyle = color
  ctx.beginPath()
  ctx.moveTo(r.left, r.top + r.h)
  for (let i = 0; i < n; i++) {
    ctx.lineTo(r.left + r.w * (i / (n - 1)), r.top + r.h - Math.min(1, data[i]) * r.h * 0.92)
  }
  ctx.lineTo(r.left + r.w, r.top + r.h)
  ctx.closePath()
  ctx.fill()
  ctx.globalAlpha = 1
}

function drawCurve(
  ctx: CanvasRenderingContext2D, r: ReturnType<typeof plotRect>,
  pts: CurvePoints, color: string, alpha: number, width: number,
): void {
  const lut = buildLut(pts, LUT_SIZE)
  ctx.globalAlpha = alpha
  ctx.strokeStyle = color
  ctx.lineWidth = width
  ctx.beginPath()
  const step = Math.max(1, Math.floor(LUT_SIZE / 220))
  for (let i = 0; i < LUT_SIZE; i += step) {
    const [px, py] = toWidget(i / (LUT_SIZE - 1), lut[i])
    if (i === 0) ctx.moveTo(px, py)
    else ctx.lineTo(px, py)
  }
  const [ex, ey] = toWidget(1, lut[LUT_SIZE - 1])
  ctx.lineTo(ex, ey)
  ctx.stroke()
  ctx.globalAlpha = 1
}

function redraw(): void {
  const cv = canvas.value
  const el = wrap.value
  if (!cv || !el || el.clientWidth < 20) return
  const dpr = window.devicePixelRatio || 1
  if (sizeDirty || cv.width !== Math.round(el.clientWidth * dpr)) {
    cv.width = Math.round(el.clientWidth * dpr)
    cv.height = Math.round(el.clientHeight * dpr)
    sizeDirty = false
  }
  const ctx = cv.getContext('2d')!
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  const r = plotRect()
  const pal = getCanvasPalette(themeId.value)
  ctx.fillStyle = pal.wellBg
  ctx.fillRect(0, 0, el.clientWidth, el.clientHeight)

  // 网格
  ctx.strokeStyle = pal.gridLine
  ctx.lineWidth = 1
  for (let i = 1; i <= 3; i++) {
    const x = r.left + r.w * i / 4
    const y = r.top + r.h * i / 4
    ctx.beginPath(); ctx.moveTo(x, r.top); ctx.lineTo(x, r.top + r.h); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(r.left, y); ctx.lineTo(r.left + r.w, y); ctx.stroke()
  }
  // 虚线对角线
  ctx.strokeStyle = pal.axisLine
  ctx.setLineDash([4, 4])
  const [dx0, dy0] = toWidget(0.02, 0.02)
  const [dx1, dy1] = toWidget(0.98, 0.98)
  ctx.beginPath(); ctx.moveTo(dx0, dy0); ctx.lineTo(dx1, dy1); ctx.stroke()
  ctx.setLineDash([])

  // 直方图背景（RGB + 亮度）
  if (props.hist) {
    drawHistogramLayer(ctx, r, props.hist.red, 'rgb(226,92,92)', 70 / 255)
    drawHistogramLayer(ctx, r, props.hist.green, 'rgb(118,200,110)', 70 / 255)
    drawHistogramLayer(ctx, r, props.hist.blue, 'rgb(96,150,230)', 70 / 255)
    drawHistogramLayer(ctx, r, props.hist.master, effectiveMode.value === 'dark' ? 'rgb(200,200,205)' : 'rgb(60,70,88)', 50 / 255)
  }

  // 其它通道淡色
  for (const ch of CURVE_CHANNELS) {
    if (ch !== channel.value && props.curves[ch].length >= 2) {
      drawCurve(ctx, r, props.curves[ch], CURVE_CHANNEL_COLORS[ch], 60 / 255, 1)
    }
  }
  const activeColor = channel.value === 'master' ? pal.text : CURVE_CHANNEL_COLORS[channel.value]
  drawCurve(ctx, r, points(), activeColor, 1, 2)

  // 控制点
  const pts = points()
  for (let i = 0; i < pts.length; i++) {
    const [px, py] = toWidget(pts[i][0], pts[i][1])
    const sel = i === selected || i === dragIndex
    ctx.beginPath()
    ctx.arc(px, py, sel ? 5.5 : 4.2, 0, Math.PI * 2)
    ctx.fillStyle = sel ? pal.text : pal.wellBg
    ctx.fill()
    ctx.strokeStyle = sel ? pal.accent : activeColor
    ctx.lineWidth = 1.5
    ctx.stroke()
  }
}

// ---- 交互 ----
function hitTest(px: number, py: number): number | null {
  let best: number | null = null
  let bestD = HIT_RADIUS
  const pts = points()
  for (let i = 0; i < pts.length; i++) {
    const [wx, wy] = toWidget(pts[i][0], pts[i][1])
    const d = Math.hypot(wx - px, wy - py)              // 欧氏距离：斜向也容易命中
    if (d < bestD) { best = i; bestD = d }
  }
  return best
}

/** 横向距离最近的点（px）：纵向离得远但 x 对得上时也直接抓住该点，避免"点了没反应"。 */
function pointAtX(px: number): number | null {
  let best: number | null = null
  let bestD = ADD_TOLERANCE
  const pts = points()
  for (let i = 0; i < pts.length; i++) {
    const [wx] = toWidget(pts[i][0], 0)
    const d = Math.abs(wx - px)
    if (d < bestD) { best = i; bestD = d }
  }
  return best
}

/** 在 (ix, iy) 插入控制点并返回其索引；与已有点 x 过近或落在绘图区外返回 null。 */
function insertPoint(ixIn: number, iyIn: number): number | null {
  const r = plotRect()
  const ix = Math.min(1, Math.max(0, ixIn))    // 边缘留白内也接纳，夹到 0..1
  const iy = Math.min(1, Math.max(0, iyIn))
  const pts = points()
  const tolX = ADD_TOLERANCE / Math.max(r.w, 1)
  if (pts.some(([px]) => Math.abs(px - ix) < tolX)) return null
  const pt: [number, number] = [ix, iy]
  const next = [...pts.map(p => [...p] as [number, number]), pt]
    .sort((a, b) => a[0] - b[0])
  props.curves[channel.value] = next
  emit('changed', channel.value, next.map(p => [...p] as [number, number]))
  return next.indexOf(pt)
}

function localPos(e: MouseEvent): [number, number] {
  const rect = canvas.value!.getBoundingClientRect()
  return [e.clientX - rect.left, e.clientY - rect.top]
}

function onMouseDown(e: MouseEvent): void {
  const [px, py] = localPos(e)
  if (e.button === 0) {
    const idx = hitTest(px, py)
    if (idx !== null) {
      dragIndex = idx
      selected = idx
      redraw()
      return
    }
    // 空白处按下：x 对得上已有点就拖它，否则立刻插点并进入拖动（LR 式，不用先双击）
    const near = pointAtX(px)
    if (near !== null) {
      dragIndex = near
      selected = near
      redraw()
      return
    }
    const [ix, iy] = toImage(px, py)
    const added = insertPoint(ix, iy)
    if (added !== null) {
      dragIndex = added
      selected = added
      redraw()
    }
  } else if (e.button === 2) {
    const idx = hitTest(px, py)
    const pts = points()
    if (idx !== null && idx > 0 && idx < pts.length - 1) {
      pts.splice(idx, 1)
      selected = null
      emit('changed', channel.value, [...pts])
      emit('committed', channel.value, [...pts])
      redraw()
    }
  }
}

function onMouseMove(e: MouseEvent): void {
  if (dragIndex === null) return
  const [ix, iy] = toImage(...localPos(e))
  const pts = points().map(p => [...p] as [number, number])
  const i = dragIndex
  const y = Math.min(1, Math.max(0, iy))
  if (i === 0 || i === pts.length - 1) {
    pts[i] = [i, y]                        // 端点钉在 x=0/1（与 sanitize_points 一致）
  } else {
    const x = Math.min(pts[i + 1][0] - GAP, Math.max(pts[i - 1][0] + GAP, ix))
    pts[i] = [x, y]
  }
  props.curves[channel.value] = pts
  emit('changed', channel.value, pts.map(p => [...p] as [number, number]))
  redraw()
}

function onMouseUp(e: MouseEvent): void {
  if (dragIndex !== null && e.button === 0) {
    dragIndex = null
    emit('committed', channel.value, points().map(p => [...p] as [number, number]))
    redraw()
  }
}

function onDblClick(e: MouseEvent): void {
  // 单击已能在空白处加点，这里保留双击加点以兼容旧习惯（重复点击会被 x 容差挡住）
  const [ix, iy] = toImage(...localPos(e))
  const added = insertPoint(ix, iy)
  if (added === null) return
  selected = added
  emit('committed', channel.value, points().map(p => [...p] as [number, number]))
  redraw()
}

function onContextmenu(e: MouseEvent): void { e.preventDefault() }

let ro: ResizeObserver | null = null
onMounted(() => {
  ro = new ResizeObserver(() => { sizeDirty = true; redraw() })
  ro.observe(wrap.value!)
  redraw()
})
onBeforeUnmount(() => ro?.disconnect())

watch(() => props.hist, () => redraw(), { deep: false })
watch(themeId, () => redraw())
watch(channel, () => { selected = null; redraw() })
watch(() => props.curves, () => redraw(), { deep: true })

function resetChannel(): void {
  const diag = defaultCurves()[channel.value]
  props.curves[channel.value] = diag
  emit('committed', channel.value, diag)
  redraw()
}
</script>

<template>
  <div class="curve-editor">
    <div class="channel-tabs">
      <button
        v-for="ch in CURVE_CHANNELS"
        :key="ch"
        class="ch-tab"
        :class="{ active: ch === channel }"
        :style="ch === channel && ch !== 'master' ? { color: CURVE_CHANNEL_COLORS[ch] } : {}"
        @click="channel = ch"
      >{{ channelLabel(ch) }}</button>
      <button class="ch-reset" :title="t('curve.resetChannel')" @click="resetChannel"><Icon name="reset" :size="12" /></button>
    </div>
    <div ref="wrap" v-tip="channelHint" class="plot has-hint">
      <canvas
        ref="canvas"
        @mousedown="onMouseDown"
        @mousemove="onMouseMove"
        @mouseup="onMouseUp"
        @mouseleave="onMouseUp"
        @dblclick="onDblClick"
        @contextmenu="onContextmenu"
      />
    </div>
  </div>
</template>

<style scoped>
.curve-editor { width: 100%; }
.channel-tabs {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-bottom: 8px;
}
.ch-tab {
  height: 22px;
  padding: 0 9px;
  border: 0;
  border-radius: var(--r-1);
  background: transparent;
  color: var(--text-3);
  font-size: 11.5px;
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}
.ch-tab:hover { color: var(--text-2); background: var(--surface-1); }
.ch-tab.active { background: var(--surface-2); color: var(--text); font-weight: 600; }
.ch-reset {
  margin-left: auto;
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: var(--r-1);
  background: transparent;
  color: var(--text-3);
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}
.ch-reset:hover { background: var(--surface-2); color: var(--accent); }
.plot {
  position: relative;
  width: 100%;
  height: 196px;
  border-radius: var(--r-2);
  overflow: hidden;
  box-shadow: inset 0 0 0 1px var(--line);
  background: var(--well);
}
.plot canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  cursor: crosshair;
}

/* 有说明的区域：右下角一枚极淡的问号，暗示可以停一下看解释 */
.plot.has-hint::after {
  content: "?";
  position: absolute;
  right: 6px;
  bottom: 5px;
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: rgba(255, 243, 228, 0.06);
  color: var(--text-3);
  font-family: var(--font-display);
  font-size: 9px;
  line-height: 13px;
  text-align: center;
  pointer-events: none;
  transition: color 0.14s var(--ease), background 0.14s var(--ease);
}
.plot.has-hint:hover::after { color: var(--accent); background: var(--accent-soft); }
</style>
