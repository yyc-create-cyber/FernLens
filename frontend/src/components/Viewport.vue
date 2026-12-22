<script setup lang="ts">
/** 主视口：图像显示 + 交互叠加（蒙版/裁剪/图章/取色）。
 *  行为对照旧 PreviewWidget 与 LR：
 *  - 线性渐变 = LR 原版：三条垂直线（起点/中心/终点），渐变沿轴投影、垂直方向
 *    无限延伸（与 core._linear_mask 语义一致）；拖端线移动、拖中线整体平移。
 *  - 画笔：正在涂/悬停时显示低透明度红色涂刷区域 + 光标圈；O 键开关叠加。
 *  - 未选中的蒙版只显示编号 pin（LR 式）；AI 蒙版红色叠加改悬停/刚创建时短显。
 *  - 径向：中心/长轴/短轴缩放/旋转手柄。
 *  缩放平移/快捷键对照旧 PreviewWidget：0/1/+/-、双击适应、滚轮以光标为中心。 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useEditor, imagePicked, pickDofFocusAt, setStampSourcePt, stampBrushRadiusNorm,
         adjustStampSize, applyStampStroke,
         maskGeometryChanged, maskGeometryCommitted, brushStrokeCommitted,
         constrainCropRect, setLinearMaskAngle, activeMaskShape,
         maskOverlayVisible,
         confirmPolygonMask, cancelPolygonDrawing, undoPolygonPoint, clearPolygonPoints,
         setViewEdge, requestDetail, setShowHistogramOverlay } from '@/stores/editor'
import Icon from '@/components/Icon'
import Histogram from '@/components/Histogram.vue'
import { t, tx } from '@/lib/i18n'
import { getCanvasPalette, isDarkTheme, themeId } from '@/lib/theme'
import type { MaskShape, MaskState } from '@/api/types'

const emit = defineEmits<{ open: [] }>()

const store = useEditor()
const wrap = ref<HTMLDivElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)

function visibleWidth(): number {
  const el = wrap.value
  if (!el) return 0
  return Math.max(40, el.clientWidth)
}

const view = reactive({ manual: false, zoom: 1, x: 0, y: 0 })
const zoomPct = ref(100)
const MIN_ZOOM = 0.02
const MAX_ZOOM = 32

interface CropRect { x0: number; y0: number; x1: number; y1: number }

type Drag =
  | { kind: 'pan'; lastX: number; lastY: number }
  | { kind: 'mask-line'; index: number; subIndex: number | null; which: 0 | 1 | 2 }   // 0=起点线 1=中线 2=终点线
  | { kind: 'mask-line-rotate'; index: number; subIndex: number | null }              // 线性渐变旋转手柄
  | { kind: 'mask-radial-center'; index: number; subIndex: number | null }
  | { kind: 'mask-radial-scale'; index: number; subIndex: number | null; axis: 'long' | 'short' }
  | { kind: 'mask-radial-rotate'; index: number; subIndex: number | null }
  | { kind: 'mask-brush'; index: number; subIndex: number | null; strokeIndex: number }
  | { kind: 'mask-poly-vertex'; index: number; subIndex: number | null; vertexIndex: number }
  | { kind: 'crop-move'; start: { x: number; y: number }; orig: CropRect }
  | { kind: 'crop-handle'; handle: string; start: { x: number; y: number }; orig: CropRect }
  | { kind: 'stamp-brush'; srcStart: [number, number]; dstStart: [number, number]; points: [number, number][] }

let drag: Drag | null = null
let dragMoved = 0
let mouseImg: { x: number; y: number } | null = null
let stampMaskCv: HTMLCanvasElement | null = null
let stampPatchCv: HTMLCanvasElement | null = null
let altDown = false

function drawCrosshair(ctx: CanvasRenderingContext2D, x: number, y: number, color: string, label?: string): void {
  ctx.save()
  ctx.strokeStyle = 'rgba(0,0,0,0.75)'
  ctx.lineWidth = 3
  ctx.beginPath()
  ctx.moveTo(x - 9, y); ctx.lineTo(x + 9, y)
  ctx.moveTo(x, y - 9); ctx.lineTo(x, y + 9)
  ctx.stroke()

  ctx.strokeStyle = color
  ctx.lineWidth = 1.6
  ctx.beginPath()
  ctx.moveTo(x - 8, y); ctx.lineTo(x + 8, y)
  ctx.moveTo(x, y - 8); ctx.lineTo(x, y + 8)
  ctx.stroke()
  ctx.beginPath()
  ctx.arc(x, y, 4.5, 0, Math.PI * 2)
  ctx.stroke()

  if (label) {
    ctx.font = '600 10px sans-serif'
    ctx.fillStyle = 'rgba(0,0,0,0.68)'
    ctx.fillRect(x + 10, y - 15, ctx.measureText(label).width + 8, 15)
    ctx.fillStyle = color
    ctx.fillText(label, x + 14, y - 4)
  }
  ctx.restore()
}

function updateStampPreviewCanvas(
  cw: number,
  ch: number,
  d: { bmp: ImageBitmap; w: number; h: number },
  stroke: Extract<Drag, { kind: 'stamp-brush' }>,
): void {
  if (!stampMaskCv) stampMaskCv = document.createElement('canvas')
  if (!stampPatchCv) stampPatchCv = document.createElement('canvas')
  if (stampMaskCv.width !== cw || stampMaskCv.height !== ch) {
    stampMaskCv.width = cw
    stampMaskCv.height = ch
  }
  if (stampPatchCv.width !== cw || stampPatchCv.height !== ch) {
    stampPatchCv.width = cw
    stampPatchCv.height = ch
  }
  const mctx = stampMaskCv.getContext('2d')!
  const pctx = stampPatchCv.getContext('2d')!
  mctx.clearRect(0, 0, cw, ch)
  pctx.clearRect(0, 0, cw, ch)

  const { z, ox, oy } = curTransform()
  const rPx = Math.max(2, stampBrushRadiusNorm() * Math.min(d.w, d.h) * z)
  const feather = Math.max(0, Math.min(1, store.stampFeather / 100))
  const inner = Math.max(0, 1 - feather)

  // Interpolate points cleanly so rapid mouse movement leaves a continuous stroke
  const pts = stroke.points
  mctx.globalCompositeOperation = 'lighten'
  for (let i = 0; i < pts.length; i++) {
    const p0 = i === 0 ? pts[0] : pts[i - 1]
    const p1 = pts[i]
    const s0 = imgToScreen(p0[0] * d.w, p0[1] * d.h)
    const s1 = imgToScreen(p1[0] * d.w, p1[1] * d.h)
    const distPx = Math.hypot(s1.x - s0.x, s1.y - s0.y)
    const steps = Math.max(1, Math.ceil(distPx / Math.max(1.5, rPx * 0.25)))
    for (let k = 0; k <= steps; k++) {
      const tStep = steps === 0 ? 1 : k / steps
      const cx = s0.x + (s1.x - s0.x) * tStep
      const cy = s0.y + (s1.y - s0.y) * tStep
      const g = mctx.createRadialGradient(cx, cy, rPx * inner * 0.85, cx, cy, rPx)
      g.addColorStop(0, 'rgba(255,255,255,1)')
      g.addColorStop(1, 'rgba(255,255,255,0)')
      mctx.fillStyle = g
      mctx.beginPath()
      mctx.arc(cx, cy, rPx, 0, Math.PI * 2)
      mctx.fill()
    }
  }

  const dxScreen = (stroke.dstStart[0] - stroke.srcStart[0]) * d.w * z
  const dyScreen = (stroke.dstStart[1] - stroke.srcStart[1]) * d.h * z
  pctx.globalCompositeOperation = 'source-over'
  pctx.drawImage(d.bmp, ox + dxScreen, oy + dyScreen, d.w * z, d.h * z)
  pctx.globalCompositeOperation = 'destination-in'
  pctx.drawImage(stampMaskCv, 0, 0)
  pctx.globalCompositeOperation = 'source-over'
}

// ------------------------------------------------------------ 帧选择与变换
function displayFrame(): { bmp: ImageBitmap; w: number; h: number } | null {
  if (store.comparing && store.originalBmp) {
    return { bmp: store.originalBmp, w: store.originalBmp.width, h: store.originalBmp.height }
  }
  const f = !store.previewFrame ? store.fullFrame
    : !store.fullFrame ? store.previewFrame
      : (store.fullFrame.rid >= store.previewFrame.rid ? store.fullFrame : store.previewFrame)
  if (!f) return null
  // 几何基准 = 源图像素尺寸（打开/裁剪/旋转后更新），不能用渲染帧的宽度：
  // 渲染帧按 viewEdge 分级（1200/2400/3200…），拿帧宽当基准会让「适应窗口」
  // 的比例随每次请求的分辨率跳变——打开图章/蒙版后画面会突然放大或缩小。
  // 草稿帧分辨率更低，也必须拉伸到同一矩形，否则画面会在草稿帧到达时跳动。
  const gw = store.width || f.bmp.width
  const gh = store.height || f.bmp.height
  return { bmp: f.bmp, w: gw, h: gh }
}

function fitScale(): number {
  const el = wrap.value
  const d = displayFrame()
  const vw = visibleWidth()
  if (!el || !d || vw < 4 || el.clientHeight < 4) return 1
  return Math.min(vw / d.w, el.clientHeight / d.h)
}

function fitOffsets(z: number, d: { w: number; h: number }): { x: number; y: number } {
  const el = wrap.value!
  return { x: (visibleWidth() - d.w * z) / 2, y: (el.clientHeight - d.h * z) / 2 }
}

function curTransform(): { z: number; ox: number; oy: number } {
  const d = displayFrame()
  const z = view.manual ? view.zoom : fitScale()
  if (view.manual || !d) return { z, ox: view.x, oy: view.y }
  const off = fitOffsets(z, d)
  return { z, ox: off.x, oy: off.y }
}

function screenToImg(sx: number, sy: number): { x: number; y: number } {
  const { z, ox, oy } = curTransform()
  return { x: (sx - ox) / z, y: (sy - oy) / z }
}

function imgToScreen(ix: number, iy: number): { x: number; y: number } {
  const { z, ox, oy } = curTransform()
  return { x: ix * z + ox, y: iy * z + oy }
}

function shortSide(d: { w: number; h: number }): number {
  return Math.min(d.w, d.h)
}

// ------------------------------------------------------------ 蒙版几何
function radialGeom(m: MaskShape, d: { w: number; h: number }) {
  const short = shortSide(d)
  const R = Math.max(m.radius, 0.01) * short
  const asp = Math.max(m.aspect, 0.05)
  return { cx: m.cx * d.w, cy: m.cy * d.h, rx: R * asp, ry: R / asp, asp, angRad: m.angle * Math.PI / 180 }
}

/** LR 式线性渐变：起点/终点/中点 + 轴向单位向量 + 垂直向量（图像像素空间）。 */
function linearGeom(m: MaskShape, d: { w: number; h: number }) {
  const p1 = { x: m.x1 * d.w, y: m.y1 * d.h }
  const p2 = { x: m.x2 * d.w, y: m.y2 * d.h }
  const dx = p2.x - p1.x, dy = p2.y - p1.y
  const len = Math.max(Math.hypot(dx, dy), 1e-3)
  const u = { x: dx / len, y: dy / len }
  const v = { x: -u.y, y: u.x }
  const mid = { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 }
  return { p1, p2, mid, u, v, len, L: Math.hypot(d.w, d.h) }
}

/** 线性渐变旋转手柄：终点外侧沿轴延长 26 屏幕像素（imagePt 为图像像素坐标）。 */
function lineRotateHandleImg(g: ReturnType<typeof linearGeom>, z: number): { x: number; y: number } {
  const r = 26 / z
  return { x: g.p2.x + g.u.x * r, y: g.p2.y + g.u.y * r }
}

function maskPinPoint(m: MaskShape, d: { w: number; h: number }): { x: number; y: number } {
  if (m.kind === 'linear') {
    return { x: (m.x1 + m.x2) / 2 * d.w, y: (m.y1 + m.y2) / 2 * d.h }
  }
  if (m.kind === 'radial') return { x: m.cx * d.w, y: m.cy * d.h }
  if (m.kind === 'polygon') {
    if (!m.points.length) return { x: d.w / 2, y: d.h / 2 }
    let sx = 0, sy = 0
    for (const [x, y] of m.points) { sx += x; sy += y }
    return { x: sx / m.points.length * d.w, y: sy / m.points.length * d.h }
  }
  if (m.kind === 'ai') {
    // 网格质心（全 0 时回退中心）
    let sx = 0, sy = 0, n = 0
    for (let j = 0; j < Math.min(m.grid_h, m.grid.length); j++) {
      const row = m.grid[j]
      for (let i = 0; i < Math.min(m.grid_w, row.length); i++) {
        if (row[i] === '1') { sx += i + 0.5; sy += j + 0.5; n++ }
      }
    }
    if (!n) return { x: d.w / 2, y: d.h / 2 }
    return { x: sx / n / m.grid_w * d.w, y: sy / n / m.grid_h * d.h }
  }
  let sx = 0, sy = 0, n = 0
  for (const s of m.strokes) for (const [x, y] of s) { sx += x; sy += y; n++ }
  return n ? { x: sx / n * d.w, y: sy / n * d.h } : { x: d.w / 2, y: d.h / 2 }
}

/** AI 蒙版 -> 红色 30% 透明叠加画布（drawImage 缩放自然软边）。
 *  像素级掩码（mask_png，base64 PNG）与 VLM 网格（grid）统一处理；
 *  按蒙版对象 + 签名缓存，redraw 每帧触发时不重复构建。 */
const aiCanvasCache = new WeakMap<object, { sig: string; canvas: HTMLCanvasElement }>()
const aiAlphaCache = new WeakMap<object, { sig: string; canvas: HTMLCanvasElement }>()
const pngImageCache = new Map<string, HTMLImageElement>()

/** 红色叠加强度（alpha）：统一 0..255 与 rgba(255,56,56,0.42)。 */
const TINT_ALPHA_NORM = 0.42
const TINT_ALPHA = Math.round(255 * TINT_ALPHA_NORM)
let maskTintCv: HTMLCanvasElement | null = null
let compMaskCv: HTMLCanvasElement | null = null
let subMaskCv: HTMLCanvasElement | null = null

/** 任意掩码来源 -> 白色 alpha 画布（用于复合蒙版加减合成）。 */
function whiteAlphaMask(src: CanvasImageSource, w: number, h: number, invert = false): HTMLCanvasElement {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  const ctx = c.getContext('2d')!
  ctx.drawImage(src, 0, 0, w, h)
  const data = ctx.getImageData(0, 0, w, h)
  for (let k = 0; k < w * h; k++) {
    const v = invert ? 255 - data.data[k * 4] : data.data[k * 4]
    data.data[k * 4] = 255
    data.data[k * 4 + 1] = 255
    data.data[k * 4 + 2] = 255
    data.data[k * 4 + 3] = v
  }
  ctx.putImageData(data, 0, 0)
  return c
}

function aiMaskAlphaCanvas(m: MaskShape, applyInvert: boolean): HTMLCanvasElement | null {
  const inv = applyInvert && m.invert ? 1 : 0
  if (m.mask_png && m.mask_w > 0 && m.mask_h > 0) {
    const sig = `apng:${m.mask_w}x${m.mask_h}:${inv}:${m.mask_png.length}:${m.mask_png.slice(-48)}`
    const hit = aiAlphaCache.get(m)
    if (hit && hit.sig === sig) return hit.canvas
    const imgKey = `png:${m.mask_w}x${m.mask_h}:${m.mask_png.length}:${m.mask_png.slice(-48)}`
    let img = pngImageCache.get(imgKey)
    if (!img) {
      img = new Image()
      img.onload = () => redraw()
      img.src = `data:image/png;base64,${m.mask_png}`
      pngImageCache.set(imgKey, img)
      return null
    }
    if (!img.complete || !img.naturalWidth) return null
    const canvas = whiteAlphaMask(img, m.mask_w, m.mask_h, Boolean(inv))
    aiAlphaCache.set(m, { sig, canvas })
    return canvas
  }
  if (m.grid_w <= 0 || m.grid_h <= 0 || !m.grid.length) return null
  const sig = `agrid:${m.grid_w}x${m.grid_h}:${inv}:${m.grid.join('')}`
  const hit = aiAlphaCache.get(m)
  if (hit && hit.sig === sig) return hit.canvas
  const c = document.createElement('canvas')
  c.width = m.grid_w
  c.height = m.grid_h
  const ctx = c.getContext('2d')
  if (!ctx) return null
  const img = ctx.createImageData(m.grid_w, m.grid_h)
  for (let j = 0; j < m.grid_h; j++) {
    const row = m.grid[j] || ''
    for (let i = 0; i < m.grid_w; i++) {
      const k = (j * m.grid_w + i) * 4
      const active = inv ? row[i] !== '1' : row[i] === '1'
      if (active) {
        img.data[k] = 255; img.data[k + 1] = 255; img.data[k + 2] = 255; img.data[k + 3] = 255
      }
    }
  }
  ctx.putImageData(img, 0, 0)
  aiAlphaCache.set(m, { sig, canvas: c })
  return c
}

/** 将单个蒙版形状绘制为白色 alpha 图（用于复合加减合成）。 */
function renderShapeAlpha(
  tctx: CanvasRenderingContext2D,
  cw: number,
  ch: number,
  d: { w: number; h: number },
  s: MaskShape,
  z: number,
  applyInvert: boolean,
): void {
  tctx.setTransform(1, 0, 0, 1, 0, 0)
  tctx.globalCompositeOperation = 'source-over'
  tctx.filter = 'none'
  tctx.clearRect(0, 0, cw, ch)
  const { ox, oy } = curTransform()
  const inv = applyInvert && s.invert

  if (s.kind === 'linear') {
    const g = linearGeom(s, d)
    const s1 = imgToScreen(g.p1.x, g.p1.y)
    const lenS = g.len * z
    const fpxS = s.feather / 100 * lenS * 0.5
    const halfS = Math.max(lenS - 2 * fpxS, 0) / 2
    const spanS = lenS - 2 * halfS
    const gx0 = s1.x + g.u.x * halfS
    const gy0 = s1.y + g.u.y * halfS
    const gx1 = s1.x + g.u.x * (halfS + Math.max(spanS, 1))
    const gy1 = s1.y + g.u.y * (halfS + Math.max(spanS, 1))
    const grad = tctx.createLinearGradient(gx0, gy0, gx1, gy1)
    const stops = spanS < 1
      ? [[0, 0], [0.499, 0], [0.501, 1], [1, 1]]
      : [[0, 0], [0.25, 0.15625], [0.5, 0.5], [0.75, 0.84375], [1, 1]]
    for (const [pos, val] of stops) {
      const a = Math.max(0, Math.min(1, inv ? 1 - val : val))
      grad.addColorStop(pos, `rgba(255,255,255,${a.toFixed(3)})`)
    }
    tctx.fillStyle = grad
    tctx.fillRect(ox, oy, d.w * z, d.h * z)
    return
  }

  if (s.kind === 'radial') {
    const g = radialGeom(s, d)
    const c = imgToScreen(g.cx, g.cy)
    const f = Math.min(1, Math.max(0, s.feather / 100))
    const r0 = Math.max(0, 1 - f)
    tctx.save()
    tctx.translate(c.x, c.y)
    tctx.rotate(g.angRad)
    tctx.scale(Math.max(g.rx * z, 1e-3), Math.max(g.ry * z, 1e-3))
    if (f <= 0.001) {
      tctx.fillStyle = 'rgba(255,255,255,1)'
      if (!inv) {
        tctx.beginPath(); tctx.arc(0, 0, 1, 0, Math.PI * 2); tctx.fill()
      } else {
        const maxR = Math.hypot(d.w * z, d.h * z) / Math.max(Math.min(g.rx, g.ry) * z, 1e-3) + 2
        tctx.beginPath(); tctx.rect(-maxR, -maxR, maxR * 2, maxR * 2); tctx.arc(0, 0, 1, 0, Math.PI * 2, true); tctx.fill()
      }
    } else {
      const grad = tctx.createRadialGradient(0, 0, r0, 0, 0, 1)
      const stops = [[0, 1], [0.25, 0.84375], [0.5, 0.5], [0.75, 0.15625], [1, 0]]
      for (const [pos, val] of stops) {
        const a = Math.max(0, Math.min(1, inv ? 1 - val : val))
        grad.addColorStop(pos, `rgba(255,255,255,${a.toFixed(3)})`)
      }
      tctx.fillStyle = grad
      if (!inv) {
        tctx.beginPath(); tctx.arc(0, 0, 1, 0, Math.PI * 2); tctx.fill()
      } else {
        const maxR = Math.hypot(d.w * z, d.h * z) / Math.max(Math.min(g.rx, g.ry) * z, 1e-3) + 2
        tctx.fillRect(-maxR, -maxR, maxR * 2, maxR * 2)
      }
    }
    tctx.restore()
    return
  }

  if (s.kind === 'ai') {
    const src = aiMaskAlphaCanvas(s, applyInvert)
    if (src) {
      tctx.imageSmoothingEnabled = true
      const p0 = imgToScreen(0, 0)
      const p1 = imgToScreen(d.w, d.h)
      tctx.drawImage(src, p0.x, p0.y, p1.x - p0.x, p1.y - p0.y)
    }
    return
  }

  const fpx = Math.min(s.feather / 100 * shortSide(d) * 0.15, 160) * z
  const blurPx = Math.min(80, fpx * 0.55)
  if ('filter' in tctx && blurPx >= 0.5) {
    tctx.filter = `blur(${blurPx.toFixed(1)}px)`
  }
  tctx.fillStyle = '#ffffff'
  tctx.strokeStyle = '#ffffff'
  if (s.kind === 'polygon') {
    if (s.points.length >= 3) {
      tctx.beginPath()
      s.points.forEach(([nx, ny], k) => {
        const p = imgToScreen(nx * d.w, ny * d.h)
        if (k === 0) tctx.moveTo(p.x, p.y); else tctx.lineTo(p.x, p.y)
      })
      tctx.closePath()
      tctx.fill()
    }
  } else {
    const radius = s.size / 100 * shortSide(d) * 0.5
    tctx.lineCap = 'round'
    tctx.lineJoin = 'round'
    tctx.lineWidth = Math.max(3, radius * 2 * z)
    for (const stroke of s.strokes) {
      if (!stroke.length) continue
      tctx.beginPath()
      stroke.forEach(([nx, ny], k) => {
        const p = imgToScreen(nx * d.w, ny * d.h)
        if (k === 0) tctx.moveTo(p.x, p.y); else tctx.lineTo(p.x, p.y)
      })
      if (stroke.length === 1) {
        const p = imgToScreen(stroke[0][0] * d.w, stroke[0][1] * d.h)
        tctx.lineTo(p.x + 0.01, p.y)
      }
      tctx.stroke()
    }
  }
  tctx.filter = 'none'
  if (inv) {
    tctx.globalCompositeOperation = 'source-out'
    tctx.fillStyle = '#ffffff'
    tctx.fillRect(0, 0, cw, ch)
    tctx.globalCompositeOperation = 'source-over'
  }
}

/** 复合蒙版（主区域 + 增减子区域 ops）红色叠加绘制。 */
function drawCompositeMaskTint(
  ctx: CanvasRenderingContext2D,
  d: { w: number; h: number },
  m: MaskState,
  z: number,
): void {
  const el = wrap.value
  if (!el) return
  const cw = Math.max(1, Math.round(el.clientWidth))
  const ch = Math.max(1, Math.round(el.clientHeight))
  if (!compMaskCv) compMaskCv = document.createElement('canvas')
  if (!subMaskCv) subMaskCv = document.createElement('canvas')
  if (compMaskCv.width !== cw || compMaskCv.height !== ch) {
    compMaskCv.width = cw; compMaskCv.height = ch
  }
  if (subMaskCv.width !== cw || subMaskCv.height !== ch) {
    subMaskCv.width = cw; subMaskCv.height = ch
  }
  const cctx = compMaskCv.getContext('2d')!
  const sctx = subMaskCv.getContext('2d')!
  renderShapeAlpha(cctx, cw, ch, d, m, z, false)
  for (const sub of m.ops || []) {
    if (!sub.enabled) continue
    renderShapeAlpha(sctx, cw, ch, d, sub, z, true)
    cctx.globalCompositeOperation = sub.op === 'subtract' ? 'destination-out' : 'lighter'
    cctx.drawImage(subMaskCv, 0, 0)
  }
  cctx.globalCompositeOperation = m.invert ? 'source-out' : 'source-in'
  cctx.fillStyle = '#ff3838'
  cctx.fillRect(0, 0, cw, ch)
  cctx.globalCompositeOperation = 'source-over'

  ctx.save()
  clipToImage(ctx, d)
  ctx.globalAlpha = TINT_ALPHA_NORM
  ctx.drawImage(compMaskCv, 0, 0, cw, ch)
  ctx.restore()
}

/** 任意掩码来源 -> 红色着色画布（掩码亮度 -> alpha，支持反向）。 */
function tintMask(src: CanvasImageSource, w: number, h: number, invert = false): HTMLCanvasElement {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  const ctx = c.getContext('2d')!
  ctx.drawImage(src, 0, 0, w, h)
  const data = ctx.getImageData(0, 0, w, h)
  for (let k = 0; k < w * h; k++) {
    const v = invert ? 255 - data.data[k * 4] : data.data[k * 4]
    data.data[k * 4] = 255
    data.data[k * 4 + 1] = 56
    data.data[k * 4 + 2] = 56
    data.data[k * 4 + 3] = Math.round(v / 255 * TINT_ALPHA)
  }
  ctx.putImageData(data, 0, 0)
  return c
}

function aiMaskCanvas(m: MaskState): HTMLCanvasElement | null {
  const inv = m.invert ? 1 : 0
  // ---- 像素级掩码（本地 SAM2）----
  if (m.mask_png && m.mask_w > 0 && m.mask_h > 0) {
    const sig = `png:${m.mask_w}x${m.mask_h}:${inv}:${m.mask_png.length}:${m.mask_png.slice(-48)}`
    const hit = aiCanvasCache.get(m)
    if (hit && hit.sig === sig) return hit.canvas
    let img = pngImageCache.get(sig)
    if (!img) {
      img = new Image()
      img.onload = () => redraw()                    // 解码完成后下一帧出叠加
      img.src = `data:image/png;base64,${m.mask_png}`
      pngImageCache.set(sig, img)
      return null                                    // 首帧未解码，先不画
    }
    if (!img.complete || !img.naturalWidth) return null
    const canvas = tintMask(img, m.mask_w, m.mask_h, m.invert)
    aiCanvasCache.set(m, { sig, canvas })
    return canvas
  }
  // ---- VLM 网格 ----
  if (m.grid_w <= 0 || m.grid_h <= 0 || !m.grid.length) return null
  const sig = `grid:${m.grid_w}x${m.grid_h}:${inv}:${m.grid.join('')}`
  const hit = aiCanvasCache.get(m)
  if (hit && hit.sig === sig) return hit.canvas
  const c = document.createElement('canvas')
  c.width = m.grid_w
  c.height = m.grid_h
  const ctx = c.getContext('2d')
  if (!ctx) return null
  const img = ctx.createImageData(m.grid_w, m.grid_h)
  for (let j = 0; j < m.grid_h; j++) {
    const row = m.grid[j] || ''
    for (let i = 0; i < m.grid_w; i++) {
      const k = (j * m.grid_w + i) * 4
      const active = m.invert ? row[i] !== '1' : row[i] === '1'
      if (active) {
        img.data[k] = 255; img.data[k + 1] = 56; img.data[k + 2] = 56
        img.data[k + 3] = TINT_ALPHA
      }
    }
  }
  ctx.putImageData(img, 0, 0)
  aiCanvasCache.set(m, { sig, canvas: c })
  return c
}

/** 离屏绘制可羽化/反向的软边红色遮罩（画笔 & 自定义多边形共用）。 */
function drawSoftMaskTint(
  ctx: CanvasRenderingContext2D,
  d: { w: number; h: number },
  m: MaskState,
  drawWhiteShape: (tctx: CanvasRenderingContext2D) => void,
): void {
  const el = wrap.value
  if (!el) return
  const cw = Math.max(1, Math.round(el.clientWidth))
  const ch = Math.max(1, Math.round(el.clientHeight))
  if (!maskTintCv) maskTintCv = document.createElement('canvas')
  if (maskTintCv.width !== cw || maskTintCv.height !== ch) {
    maskTintCv.width = cw
    maskTintCv.height = ch
  }
  const tctx = maskTintCv.getContext('2d')!
  tctx.setTransform(1, 0, 0, 1, 0, 0)
  tctx.globalCompositeOperation = 'source-over'
  tctx.filter = 'none'
  tctx.clearRect(0, 0, cw, ch)

  const z = curTransform().z
  const fpx = Math.min(m.feather / 100 * shortSide(d) * 0.15, 160) * z
  const blurPx = Math.min(80, fpx * 0.55)
  if ('filter' in tctx && blurPx >= 0.5) {
    tctx.filter = `blur(${blurPx.toFixed(1)}px)`
  }
  tctx.fillStyle = '#ffffff'
  tctx.strokeStyle = '#ffffff'
  drawWhiteShape(tctx)

  tctx.filter = 'none'
  tctx.globalCompositeOperation = m.invert ? 'source-out' : 'source-in'
  tctx.fillStyle = '#ff3838'
  tctx.fillRect(0, 0, cw, ch)
  tctx.globalCompositeOperation = 'source-over'

  ctx.save()
  clipToImage(ctx, d)
  ctx.globalAlpha = TINT_ALPHA_NORM
  ctx.drawImage(maskTintCv, 0, 0, cw, ch)
  ctx.restore()
}

function tintRgba(alpha01: number): string {
  const a = Math.max(0, Math.min(1, alpha01)) * TINT_ALPHA_NORM
  return `rgba(255,56,56,${a.toFixed(3)})`
}

/** 线性渐变红色覆盖预览（精确对应 core._linear_mask 的 smoothstep + feather + invert）。 */
function drawLinearMaskTint(
  ctx: CanvasRenderingContext2D,
  d: { w: number; h: number },
  m: MaskState,
  g: ReturnType<typeof linearGeom>,
  z: number,
): void {
  const s1 = imgToScreen(g.p1.x, g.p1.y)
  const lenS = g.len * z
  const fpxS = m.feather / 100 * lenS * 0.5
  const halfS = Math.max(lenS - 2 * fpxS, 0) / 2
  const spanS = lenS - 2 * halfS
  const { ox, oy } = curTransform()
  const gx0 = s1.x + g.u.x * halfS
  const gy0 = s1.y + g.u.y * halfS
  const gx1 = s1.x + g.u.x * (halfS + Math.max(spanS, 1))
  const gy1 = s1.y + g.u.y * (halfS + Math.max(spanS, 1))
  const grad = ctx.createLinearGradient(gx0, gy0, gx1, gy1)
  const stops = spanS < 1
    ? [[0, 0], [0.499, 0], [0.501, 1], [1, 1]]
    : [[0, 0], [0.25, 0.15625], [0.5, 0.5], [0.75, 0.84375], [1, 1]]
  for (const [pos, val] of stops) {
    grad.addColorStop(pos, tintRgba(m.invert ? 1 - val : val))
  }
  ctx.save()
  clipToImage(ctx, d)
  ctx.fillStyle = grad
  ctx.fillRect(ox, oy, d.w * z, d.h * z)
  ctx.restore()
}

/** 径向渐变红色覆盖预览（精确对应 core._radial_mask 的 smoothstep + feather + invert）。 */
function drawRadialMaskTint(
  ctx: CanvasRenderingContext2D,
  d: { w: number; h: number },
  m: MaskState,
  g: ReturnType<typeof radialGeom>,
  z: number,
): void {
  const c = imgToScreen(g.cx, g.cy)
  const f = Math.min(1, Math.max(0, m.feather / 100))
  const r0 = Math.max(0, 1 - f)
  ctx.save()
  clipToImage(ctx, d)
  ctx.translate(c.x, c.y)
  ctx.rotate(g.angRad)
  ctx.scale(Math.max(g.rx * z, 1e-3), Math.max(g.ry * z, 1e-3))

  if (f <= 0.001) {
    ctx.fillStyle = tintRgba(1)
    if (!m.invert) {
      ctx.beginPath()
      ctx.arc(0, 0, 1, 0, Math.PI * 2)
      ctx.fill()
    } else {
      const maxR = Math.hypot(d.w * z, d.h * z) / Math.max(Math.min(g.rx, g.ry) * z, 1e-3) + 2
      ctx.beginPath()
      ctx.rect(-maxR, -maxR, maxR * 2, maxR * 2)
      ctx.arc(0, 0, 1, 0, Math.PI * 2, true)
      ctx.fill()
    }
  } else {
    const grad = ctx.createRadialGradient(0, 0, r0, 0, 0, 1)
    const stops = [[0, 1], [0.25, 0.84375], [0.5, 0.5], [0.75, 0.15625], [1, 0]]
    for (const [pos, val] of stops) {
      grad.addColorStop(pos, tintRgba(m.invert ? 1 - val : val))
    }
    ctx.fillStyle = grad
    if (!m.invert) {
      ctx.beginPath()
      ctx.arc(0, 0, 1, 0, Math.PI * 2)
      ctx.fill()
    } else {
      const maxR = Math.hypot(d.w * z, d.h * z) / Math.max(Math.min(g.rx, g.ry) * z, 1e-3) + 2
      ctx.fillRect(-maxR, -maxR, maxR * 2, maxR * 2)
    }
  }
  ctx.restore()
}

function drawPin(ctx: CanvasRenderingContext2D, index: number, imgPt: { x: number; y: number }): void {
  const s = imgToScreen(imgPt.x, imgPt.y)
  ctx.beginPath(); ctx.arc(s.x, s.y, 9, 0, Math.PI * 2)
  ctx.fillStyle = 'rgba(23,23,28,0.85)'; ctx.fill()
  ctx.lineWidth = 1.4; ctx.strokeStyle = 'rgba(255,255,255,0.85)'; ctx.stroke()
  ctx.fillStyle = '#e2e2e2'
  ctx.font = '10px sans-serif'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillText(String(index + 1), s.x, s.y + 0.5)
}

function drawHandle(ctx: CanvasRenderingContext2D, x: number, y: number, color: string): void {
  ctx.beginPath(); ctx.arc(x, y, 6, 0, Math.PI * 2)
  ctx.fillStyle = color; ctx.fill()
  ctx.strokeStyle = 'rgba(0,0,0,0.6)'; ctx.lineWidth = 1; ctx.stroke()
}

function clipToImage(ctx: CanvasRenderingContext2D, d: { w: number; h: number }): void {
  const { z, ox, oy } = curTransform()
  ctx.beginPath()
  ctx.rect(ox, oy, d.w * z, d.h * z)
  ctx.clip()
}

function drawShapeHandles(
  ctx: CanvasRenderingContext2D,
  d: { w: number; h: number },
  shape: MaskShape,
  z: number,
  isDrawingPoly: boolean,
  accentColor = '#e2e2e2',
): void {
  if (shape.kind === 'linear') {
    const g = linearGeom(shape, d)
    ctx.save()
    clipToImage(ctx, d)
    ctx.strokeStyle = accentColor === '#e2e2e2' ? 'rgba(255,255,255,0.92)' : accentColor
    ctx.lineWidth = 1.6
    for (const c of [g.p1, g.mid, g.p2]) {
      const s = imgToScreen(c.x, c.y)
      ctx.beginPath()
      ctx.moveTo(s.x - g.v.x * g.L * z, s.y - g.v.y * g.L * z)
      ctx.lineTo(s.x + g.v.x * g.L * z, s.y + g.v.y * g.L * z)
      ctx.stroke()
    }
    ctx.restore()
    for (const c of [g.p1, g.mid, g.p2]) {
      const s = imgToScreen(c.x, c.y)
      drawHandle(ctx, s.x, s.y, accentColor)
    }
    const rh = imgToScreen(g.p2.x + g.u.x * 26 / z, g.p2.y + g.u.y * 26 / z)
    drawHandle(ctx, rh.x, rh.y, '#f0a030')
  } else if (shape.kind === 'radial') {
    const g = radialGeom(shape, d)
    const c = imgToScreen(g.cx, g.cy)
    ctx.strokeStyle = accentColor
    ctx.lineWidth = 1.6
    ctx.beginPath()
    ctx.ellipse(c.x, c.y, g.rx * z, g.ry * z, g.angRad, 0, Math.PI * 2)
    ctx.stroke()
    const dirX = Math.cos(g.angRad), dirY = Math.sin(g.angRad)
    const longP = { x: c.x + dirX * g.rx * z, y: c.y + dirY * g.rx * z }
    const shortP = { x: c.x - dirY * g.ry * z, y: c.y + dirX * g.ry * z }
    const rotP = { x: c.x + dirX * (g.rx * z + 22), y: c.y + dirY * (g.rx * z + 22) }
    drawHandle(ctx, c.x, c.y, accentColor)
    drawHandle(ctx, longP.x, longP.y, '#4a9eff')
    drawHandle(ctx, shortP.x, shortP.y, '#4a9eff')
    drawHandle(ctx, rotP.x, rotP.y, '#f0a030')
  } else if (shape.kind === 'polygon') {
    const pts = shape.points || []
    if (pts.length) {
      ctx.save()
      ctx.strokeStyle = accentColor === '#e2e2e2' ? 'rgba(255,255,255,0.92)' : accentColor
      ctx.lineWidth = 1.6
      ctx.beginPath()
      pts.forEach(([nx, ny], k) => {
        const p = imgToScreen(nx * d.w, ny * d.h)
        if (k === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y)
      })
      if (!isDrawingPoly && pts.length >= 3) ctx.closePath()
      ctx.stroke()

      if (isDrawingPoly && mouseImg) {
        const last = imgToScreen(pts[pts.length - 1][0] * d.w, pts[pts.length - 1][1] * d.h)
        const cur = imgToScreen(mouseImg.x, mouseImg.y)
        ctx.setLineDash([4, 4])
        ctx.strokeStyle = 'rgba(255,255,255,0.72)'
        ctx.beginPath()
        ctx.moveTo(last.x, last.y)
        ctx.lineTo(cur.x, cur.y)
        if (pts.length >= 2) {
          const first = imgToScreen(pts[0][0] * d.w, pts[0][1] * d.h)
          ctx.lineTo(first.x, first.y)
        }
        ctx.stroke()
        ctx.setLineDash([])
      }
      ctx.restore()

      const nearStart = isDrawingPoly && pts.length >= 3 && mouseImg
        && dist(mouseImg, { x: pts[0][0] * d.w, y: pts[0][1] * d.h }) < (12 / z)
      pts.forEach(([nx, ny], k) => {
        const p = imgToScreen(nx * d.w, ny * d.h)
        const color = k === 0 && isDrawingPoly && pts.length >= 3
          ? (nearStart ? '#34d399' : '#f0a030')
          : accentColor
        drawHandle(ctx, p.x, p.y, color)
      })
    }
  } else if (shape.kind === 'brush') {
    if (mouseImg) {
      const p = imgToScreen(mouseImg.x, mouseImg.y)
      const r = (shape.size / 100 * shortSide(d) * 0.5) * z
      ctx.beginPath(); ctx.arc(p.x, p.y, Math.max(3, r), 0, Math.PI * 2)
      ctx.strokeStyle = accentColor === '#e2e2e2' ? 'rgba(255,255,255,0.8)' : accentColor
      ctx.lineWidth = 1.4; ctx.stroke()
    }
  }
}

// ------------------------------------------------------------ 蒙版叠加绘制
function drawMaskOverlay(ctx: CanvasRenderingContext2D, d: { w: number; h: number }): void {
  const masks = store.adjustments.masks
  const z = curTransform().z
  for (let i = 0; i < masks.length; i++) {
    const m = masks[i]
    if (!m.enabled) continue
    const selected = i === store.maskSelected && store.editMode === 'mask'
    const showOverlay = selected && store.maskOverlay          // 几何手柄：选中即可见
    const showTint = selected && maskOverlayVisible()          // 红色氛围：选中始终显示，调参/退出时不显示
    const hasOps = Boolean(m.ops && m.ops.length > 0)

    if (!selected) {
      drawPin(ctx, i, maskPinPoint(m, d))
      continue
    }

    const activeShape = activeMaskShape(i, store.maskSubSelected) ?? m
    const activeOp = store.maskSubSelected !== null ? m.ops?.[store.maskSubSelected]?.op : null
    const handleAccent = activeOp === 'add' ? '#4ade80' : activeOp === 'subtract' ? '#f87171' : '#e2e2e2'
    const isDrawingPoly = store.polyDrawing && activeShape.kind === 'polygon'

    // 1. 红色蒙版覆盖（含复合加减子区域）
    if (showTint || (isDrawingPoly && store.maskOverlay)) {
      if (hasOps) {
        drawCompositeMaskTint(ctx, d, m, z)
      } else if (m.kind === 'linear') {
        drawLinearMaskTint(ctx, d, m, linearGeom(m, d), z)
      } else if (m.kind === 'radial') {
        drawRadialMaskTint(ctx, d, m, radialGeom(m, d), z)
      } else if (m.kind === 'polygon') {
        const pts = m.points || []
        if (pts.length >= 3) {
          drawSoftMaskTint(ctx, d, m, (tctx) => {
            tctx.beginPath()
            pts.forEach(([nx, ny], k) => {
              const p = imgToScreen(nx * d.w, ny * d.h)
              if (k === 0) tctx.moveTo(p.x, p.y); else tctx.lineTo(p.x, p.y)
            })
            tctx.closePath()
            tctx.fill()
          })
        }
      } else if (m.kind === 'ai') {
        const src = aiMaskCanvas(m)
        if (src) {
          ctx.save()
          clipToImage(ctx, d)
          ctx.imageSmoothingEnabled = true
          const p0 = imgToScreen(0, 0)
          const p1 = imgToScreen(d.w, d.h)
          ctx.drawImage(src, p0.x, p0.y, p1.x - p0.x, p1.y - p0.y)
          ctx.restore()
        }
      } else if (m.strokes.length || m.invert) {
        const radius = m.size / 100 * shortSide(d) * 0.5
        drawSoftMaskTint(ctx, d, m, (tctx) => {
          tctx.lineCap = 'round'
          tctx.lineJoin = 'round'
          tctx.lineWidth = Math.max(3, radius * 2 * z)
          for (const stroke of m.strokes) {
            if (!stroke.length) continue
            tctx.beginPath()
            stroke.forEach(([nx, ny], k) => {
              const p = imgToScreen(nx * d.w, ny * d.h)
              if (k === 0) tctx.moveTo(p.x, p.y); else tctx.lineTo(p.x, p.y)
            })
            if (stroke.length === 1) {
              const p = imgToScreen(stroke[0][0] * d.w, stroke[0][1] * d.h)
              tctx.lineTo(p.x + 0.01, p.y)
            }
            tctx.stroke()
          }
        })
      }
    }

    // 2. 当前选中形状（主蒙版或增减子区域）的几何交互手柄
    if (showOverlay || isDrawingPoly) {
      drawShapeHandles(ctx, d, activeShape, z, isDrawingPoly, handleAccent)
    } else if (!showTint) {
      drawPin(ctx, i, maskPinPoint(activeShape, d))
    }
  }
}

// ------------------------------------------------------------ 裁剪叠加
function cropRectPx(d: { w: number; h: number }): CropRect {
  const r = store.cropRect!
  return { x0: r.x0 * d.w, y0: r.y0 * d.h, x1: r.x1 * d.w, y1: r.y1 * d.h }
}

function drawCropOverlay(ctx: CanvasRenderingContext2D, d: { w: number; h: number }): void {
  const r = cropRectPx(d)
  const a = imgToScreen(r.x0, r.y0)
  const b = imgToScreen(r.x1, r.y1)
  const el = wrap.value!
  ctx.fillStyle = 'rgba(0,0,0,0.55)'
  ctx.fillRect(0, 0, el.clientWidth, a.y)
  ctx.fillRect(0, b.y, el.clientWidth, el.clientHeight - b.y)
  ctx.fillRect(0, a.y, a.x, b.y - a.y)
  ctx.fillRect(b.x, a.y, el.clientWidth - b.x, b.y - a.y)
  ctx.strokeStyle = 'rgba(255,255,255,0.28)'
  ctx.lineWidth = 1
  for (let i = 1; i <= 2; i++) {
    const gx = a.x + (b.x - a.x) * i / 3
    const gy = a.y + (b.y - a.y) * i / 3
    ctx.beginPath(); ctx.moveTo(gx, a.y); ctx.lineTo(gx, b.y); ctx.stroke()
    ctx.beginPath(); ctx.moveTo(a.x, gy); ctx.lineTo(b.x, gy); ctx.stroke()
  }
  ctx.strokeStyle = '#e2e2e2'
  ctx.lineWidth = 1.6
  ctx.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y)
  ctx.fillStyle = '#ffffff'
  for (const [hx, hy] of [[a.x, a.y], [b.x, a.y], [a.x, b.y], [b.x, b.y]] as const) {
    ctx.fillRect(hx - 4.5, hy - 4.5, 9, 9)
  }
  ctx.fillRect((a.x + b.x) / 2 - 4, a.y - 4, 8, 8)
  ctx.fillRect((a.x + b.x) / 2 - 4, b.y - 4, 8, 8)
  ctx.fillRect(a.x - 4, (a.y + b.y) / 2 - 4, 8, 8)
  ctx.fillRect(b.x - 4, (a.y + b.y) / 2 - 4, 8, 8)

  // Live cropped pixel size badge
  const cwPx = Math.max(1, Math.round(r.x1 - r.x0))
  const chPx = Math.max(1, Math.round(r.y1 - r.y0))
  const label = store.cropAngle
    ? `${cwPx} × ${chPx}  ·  ${store.cropAngle > 0 ? '+' : ''}${store.cropAngle.toFixed(1)}°`
    : `${cwPx} × ${chPx}`
  ctx.save()
  ctx.font = '600 11px sans-serif'
  const tw = ctx.measureText(label).width
  const bx = Math.max(8, Math.min(el.clientWidth - tw - 20, (a.x + b.x - tw - 14) / 2))
  const by = a.y > 30 ? a.y - 26 : a.y + 8
  ctx.fillStyle = 'rgba(0, 0, 0, 0.72)'
  ctx.fillRect(bx, by, tw + 14, 20)
  ctx.fillStyle = '#f8fafc'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillText(label, bx + 7, by + 10.5)
  ctx.restore()
}

function cropHitHandle(sx: number, sy: number, d: { w: number; h: number }): string | null {
  const r = cropRectPx(d)
  const a = imgToScreen(r.x0, r.y0)
  const b = imgToScreen(r.x1, r.y1)
  const R = 12
  const near = (px: number, py: number) => Math.abs(sx - px) <= R && Math.abs(sy - py) <= R
  const midX = (a.x + b.x) / 2, midY = (a.y + b.y) / 2
  if (near(a.x, a.y)) return 'nw'
  if (near(b.x, a.y)) return 'ne'
  if (near(a.x, b.y)) return 'sw'
  if (near(b.x, b.y)) return 'se'
  if (near(midX, a.y)) return 'n'
  if (near(midX, b.y)) return 's'
  if (near(a.x, midY)) return 'w'
  if (near(b.x, midY)) return 'e'
  if (sx > a.x && sx < b.x && sy > a.y && sy < b.y) return 'move'
  return null
}

function applyCropDrag(handle: string, orig: CropRect, dxImg: number, dyImg: number): void {
  const d = displayFrame()!
  const w = d.w, h = d.h
  const { x0, y0, x1, y1 } = orig
  const nrm = { x0: x0 / w, y0: y0 / h, x1: x1 / w, y1: y1 / h }
  const dxn = dxImg / w, dyn = dyImg / h
  if (handle === 'move') {
    const nx0 = Math.max(0, Math.min(1 - (nrm.x1 - nrm.x0), nrm.x0 + dxn))
    const ny0 = Math.max(0, Math.min(1 - (nrm.y1 - nrm.y0), nrm.y0 + dyn))
    store.cropRect = { x0: nx0, y0: ny0, x1: nx0 + (nrm.x1 - nrm.x0), y1: ny0 + (nrm.y1 - nrm.y0) }
    return
  }
  const E = 0.02
  const n = { ...nrm }
  if (handle.includes('n')) n.y0 = Math.min(n.y1 - E, n.y0 + dyn)
  if (handle.includes('s')) n.y1 = Math.max(n.y0 + E, n.y1 + dyn)
  if (handle.includes('w')) n.x0 = Math.min(n.x1 - E, n.x0 + dxn)
  if (handle.includes('e')) n.x1 = Math.max(n.x0 + E, n.x1 + dxn)
  n.x0 = Math.max(0, n.x0); n.y0 = Math.max(0, n.y0)
  n.x1 = Math.min(1, n.x1); n.y1 = Math.min(1, n.y1)
  store.cropRect = constrainCropRect(n)
}

// ------------------------------------------------------------ 绘制
/** 告诉渲染调度层：屏幕现在真正需要多少像素（窗口尺寸 × DPR × 放大倍数）。 */
function reportViewEdge(z: number, cw: number, ch: number, dpr: number): void {
  const fit = fitScale()
  const ratio = Math.max(1, z / Math.max(fit, 1e-6))   // 相对“适应窗口”的放大倍数
  let need = Math.max(cw, ch) * dpr * ratio
  const srcLong = Math.max(store.width, store.height)
  if (srcLong > 0) need = Math.min(need, srcLong)
  setViewEdge(need)
}

function redraw(): void {
  const cv = canvas.value
  const el = wrap.value
  if (!cv || !el) return
  const dpr = window.devicePixelRatio || 1
  const cw = el.clientWidth
  const ch = el.clientHeight
  if (cv.width !== Math.round(cw * dpr) || cv.height !== Math.round(ch * dpr)) {
    cv.width = Math.round(cw * dpr)
    cv.height = Math.round(ch * dpr)
  }
  const ctx = cv.getContext('2d')!
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  const pal = getCanvasPalette(themeId.value)
  ctx.fillStyle = pal.viewportBg
  ctx.fillRect(0, 0, cw, ch)
  const d = displayFrame()
  if (!d) return
  const { z, ox, oy } = curTransform()
  const vw = visibleWidth()

  zoomPct.value = Math.round(z * 100)
  reportViewEdge(z, vw, ch, dpr)
  // 草稿帧被拉伸显示时（位图比目标矩形小）也必须平滑，否则会看到马赛克
  ctx.imageSmoothingEnabled = z < 2 || d.bmp.width < d.w * z - 1
  ctx.imageSmoothingQuality = 'high'

  if (store.editMode === 'crop' && store.cropAngle) {
    const c = imgToScreen(d.w / 2, d.h / 2)
    ctx.save()
    ctx.translate(c.x, c.y)
    ctx.rotate(-store.cropAngle * Math.PI / 180)
    ctx.drawImage(d.bmp, -d.w * z / 2, -d.h * z / 2, d.w * z, d.h * z)
    ctx.restore()
  } else {
    ctx.drawImage(d.bmp, ox, oy, d.w * z, d.h * z)
  }

  // Subtle 1px frame border on light themes so bright photos keep crisp edges
  if (!isDarkTheme.value) {
    ctx.save()
    ctx.strokeStyle = pal.curveBorder
    ctx.lineWidth = 1
    ctx.strokeRect(ox - 0.5, oy - 0.5, d.w * z + 1, d.h * z + 1)
    ctx.restore()
  }

  // Real-time Photoshop clone stroke preview while dragging
  if (store.editMode === 'stamp' && drag?.kind === 'stamp-brush') {
    updateStampPreviewCanvas(Math.max(1, cw), Math.max(1, ch), d, drag)
    if (stampPatchCv) {
      ctx.save()
      ctx.globalAlpha = Math.max(0.05, Math.min(1, store.stampOpacity / 100))
      ctx.drawImage(stampPatchCv, 0, 0)
      ctx.restore()
    }
  }

  if (store.adjustments.masks.length) drawMaskOverlay(ctx, d)
  if (store.editMode === 'crop' && store.cropRect) drawCropOverlay(ctx, d)
  if (store.editMode === 'stamp') {
    const rPx = Math.max(3, stampBrushRadiusNorm() * Math.min(d.w, d.h) * z)
    // Draw clone source crosshair (moves smoothly in real time during stroke or when aligned!)
    let activeSrc: [number, number] | null = store.stampSourcePt
    if (drag?.kind === 'stamp-brush') {
      const curPt = drag.points[drag.points.length - 1]
      activeSrc = [
        drag.srcStart[0] + (curPt[0] - drag.dstStart[0]),
        drag.srcStart[1] + (curPt[1] - drag.dstStart[1]),
      ]
    } else if (store.stampAligned && store.stampOffset && mouseImg) {
      activeSrc = [
        mouseImg.x / d.w + store.stampOffset[0],
        mouseImg.y / d.h + store.stampOffset[1],
      ]
    }
    if (activeSrc) {
      const sp = imgToScreen(activeSrc[0] * d.w, activeSrc[1] * d.h)
      drawCrosshair(ctx, sp.x, sp.y, '#22c55e', 'SRC')
    }
    // Draw Photoshop-style double-ring brush cursor at pointer
    if (mouseImg) {
      const mp = imgToScreen(mouseImg.x, mouseImg.y)
      if (!store.stampSourcePt || store.stampPickingSource || altDown) {
        ctx.save()
        ctx.setLineDash([4, 3])
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.85)'
        ctx.lineWidth = 1.4
        ctx.beginPath(); ctx.arc(mp.x, mp.y, rPx, 0, Math.PI * 2); ctx.stroke()
        ctx.setLineDash([])
        ctx.restore()
        drawCrosshair(ctx, mp.x, mp.y, '#38bdf8', 'PICK')
      } else {
        ctx.save()
        ctx.strokeStyle = 'rgba(0, 0, 0, 0.72)'
        ctx.lineWidth = 2.6
        ctx.beginPath(); ctx.arc(mp.x, mp.y, rPx, 0, Math.PI * 2); ctx.stroke()
        ctx.strokeStyle = '#ffffff'
        ctx.lineWidth = 1.3
        ctx.beginPath(); ctx.arc(mp.x, mp.y, rPx, 0, Math.PI * 2); ctx.stroke()
        if (store.stampFeather > 0) {
          const innerR = rPx * Math.max(0.15, 1 - store.stampFeather / 100)
          ctx.setLineDash([3, 3])
          ctx.strokeStyle = 'rgba(255, 255, 255, 0.65)'
          ctx.lineWidth = 1
          ctx.beginPath(); ctx.arc(mp.x, mp.y, innerR, 0, Math.PI * 2); ctx.stroke()
          ctx.setLineDash([])
        }
        ctx.restore()
      }
    }
  }

  // AI 景深对焦目标标示
  if (store.aiStudioOpen && store.dofFocusPt) {
    const fp = imgToScreen(store.dofFocusPt[0] * d.w, store.dofFocusPt[1] * d.h)
    drawCrosshair(ctx, fp.x, fp.y, '#34d399', 'FOCUS')
  }
}

// ------------------------------------------------------------ 缩放/平移
function zoomAt(cx: number, cy: number, factor: number): void {
  const d = displayFrame()
  if (!d) return
  const z1 = view.manual ? view.zoom : fitScale()
  if (!view.manual) {
    const off = fitOffsets(z1, d)
    view.x = off.x
    view.y = off.y
  }
  const z2 = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, z1 * factor))
  if (z2 === z1) return
  view.x = cx - (cx - view.x) * (z2 / z1)
  view.y = cy - (cy - view.y) * (z2 / z1)
  view.zoom = z2
  view.manual = true
  redraw()
}

function zoomFit(): void { view.manual = false; redraw() }
function zoomToScale(targetZ: number): void {
  const d = displayFrame()
  const el = wrap.value
  if (!d || !el) return
  const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, targetZ))
  view.zoom = z
  view.x = (visibleWidth() - d.w * z) / 2
  view.y = (el.clientHeight - d.h * z) / 2
  view.manual = true
  redraw()
}
function zoomOneToOne(): void {
  zoomToScale(1)
}
function zoomStep(factor: number): void {
  const el = wrap.value
  if (el) zoomAt(visibleWidth() / 2, el.clientHeight / 2, factor)
}

// ------------------------------------------------------------ 交互
function localPos(e: { clientX: number; clientY: number }): { x: number; y: number } {
  const rect = canvas.value!.getBoundingClientRect()
  return { x: e.clientX - rect.left, y: e.clientY - rect.top }
}

function dist(a: { x: number; y: number }, b: { x: number; y: number }): number {
  return Math.hypot(a.x - b.x, a.y - b.y)
}

function onWheel(e: WheelEvent): void {
  e.preventDefault()
  const p = localPos(e)
  zoomAt(p.x, p.y, e.deltaY < 0 ? 1.25 : 0.8)
}

function onPointerDown(e: PointerEvent): void {
  if (e.button === 2 && store.editMode === 'mask' && store.polyDrawing) {
    e.preventDefault()
    undoPolygonPoint()
    redraw()
    return
  }
  if (e.button !== 0) return
  const d = displayFrame()
  if (!d) return
  const lp = localPos(e)
  dragMoved = 0
  const z = curTransform().z
  const hitTol = 10 / z

  if (store.editMode === 'stamp') {
    const img = screenToImg(lp.x, lp.y)
    const pt: [number, number] = [img.x / d.w, img.y / d.h]
    // 尚未选样点 / 处于重选样点状态 / 按住 Alt：单击直接选取取样点
    if (e.altKey || store.stampPickingSource || !store.stampSourcePt) {
      setStampSourcePt(pt)
      redraw()
      return
    }
    // 已有取样点：再次单击或拖拽立即从所选位置开始覆盖
    const srcStart: [number, number] =
      store.stampAligned && store.stampOffset
        ? [pt[0] + store.stampOffset[0], pt[1] + store.stampOffset[1]]
        : [store.stampSourcePt[0], store.stampSourcePt[1]]
    store.stampOffset = [srcStart[0] - pt[0], srcStart[1] - pt[1]]
    canvas.value!.setPointerCapture(e.pointerId)
    drag = { kind: 'stamp-brush', srcStart, dstStart: pt, points: [pt] }
    redraw()
    return
  }

  if (store.editMode === 'crop' && store.cropRect) {
    const handle = cropHitHandle(lp.x, lp.y, d)
    if (handle) {
      canvas.value!.setPointerCapture(e.pointerId)
      drag = { kind: handle === 'move' ? 'crop-move' : 'crop-handle',
               handle, start: lp, orig: cropRectPx(d) }
    }
    return
  }

  if (store.editMode === 'mask' && store.maskSelected !== null) {
    const idx = store.maskSelected
    const subIdx = store.maskSubSelected
    const m = activeMaskShape(idx, subIdx)
    const img = screenToImg(lp.x, lp.y)
    if (m && m.kind === 'linear' && store.maskOverlay) {
      const g = linearGeom(m, d)
      // 旋转手柄优先（终点外侧橙色点）
      const rh = lineRotateHandleImg(g, z)
      if (dist(img, rh) < hitTol) {
        drag = { kind: 'mask-line-rotate', index: idx, subIndex: subIdx }
        canvas.value!.setPointerCapture(e.pointerId)
        return
      }
      const centers: [{ x: number; y: number }, 0 | 1 | 2][] =
        [[g.p1, 0], [g.mid, 1], [g.p2, 2]]
      for (const [c, which] of centers) {
        if (dist(img, c) < hitTol) {
          drag = { kind: 'mask-line', index: idx, subIndex: subIdx, which }
          canvas.value!.setPointerCapture(e.pointerId)
          return
        }
      }
      const nearLine = (c: { x: number; y: number }) =>
        Math.abs((img.x - c.x) * g.v.x + (img.y - c.y) * g.v.y) < hitTol
      for (const [c, which] of centers) {
        if (nearLine(c)) {
          drag = { kind: 'mask-line', index: idx, subIndex: subIdx, which }
          canvas.value!.setPointerCapture(e.pointerId)
          return
        }
      }
    } else if (m && m.kind === 'radial' && store.maskOverlay) {
      const g = radialGeom(m, d)
      const dirX = Math.cos(g.angRad), dirY = Math.sin(g.angRad)
      const center = { x: g.cx, y: g.cy }
      const longP = { x: g.cx + dirX * g.rx, y: g.cy + dirY * g.rx }
      const shortP = { x: g.cx - dirY * g.ry, y: g.cy + dirX * g.ry }
      const rotP = { x: g.cx + dirX * (g.rx + 22 / z), y: g.cy + dirY * (g.rx + 22 / z) }
      if (dist(img, rotP) < hitTol) {
        drag = { kind: 'mask-radial-rotate', index: idx, subIndex: subIdx }
        canvas.value!.setPointerCapture(e.pointerId); return
      }
      if (dist(img, longP) < hitTol) {
        drag = { kind: 'mask-radial-scale', index: idx, subIndex: subIdx, axis: 'long' }
        canvas.value!.setPointerCapture(e.pointerId); return
      }
      if (dist(img, shortP) < hitTol) {
        drag = { kind: 'mask-radial-scale', index: idx, subIndex: subIdx, axis: 'short' }
        canvas.value!.setPointerCapture(e.pointerId); return
      }
      if (dist(img, center) < hitTol) {
        drag = { kind: 'mask-radial-center', index: idx, subIndex: subIdx }
        canvas.value!.setPointerCapture(e.pointerId); return
      }
    } else if (m && m.kind === 'polygon') {
      if (store.polyDrawing) {
        if (img.x >= -20 / z && img.x <= d.w + 20 / z && img.y >= -20 / z && img.y <= d.h + 20 / z) {
          const nx = Math.min(1, Math.max(0, img.x / d.w))
          const ny = Math.min(1, Math.max(0, img.y / d.h))
          if (m.points.length >= 3) {
            const p0 = { x: m.points[0][0] * d.w, y: m.points[0][1] * d.h }
            if (dist(img, p0) < hitTol * 1.2) {
              confirmPolygonMask()
              redraw()
              return
            }
          }
          const last = m.points[m.points.length - 1]
          if (!last || dist(img, { x: last[0] * d.w, y: last[1] * d.h }) >= 4 / z) {
            m.points.push([nx, ny])
            redraw()
          }
          return
        }
      } else if (store.maskOverlay) {
        for (let k = 0; k < m.points.length; k++) {
          const vp = { x: m.points[k][0] * d.w, y: m.points[k][1] * d.h }
          if (dist(img, vp) < hitTol) {
            drag = { kind: 'mask-poly-vertex', index: idx, subIndex: subIdx, vertexIndex: k }
            canvas.value!.setPointerCapture(e.pointerId)
            return
          }
        }
      }
    } else if (m && m.kind === 'brush') {
      const stroke: [number, number][] = [[img.x / d.w, img.y / d.h]]
      m.strokes.push(stroke)
      drag = { kind: 'mask-brush', index: idx, subIndex: subIdx, strokeIndex: m.strokes.length - 1 }
      canvas.value!.setPointerCapture(e.pointerId)
      maskGeometryChanged()
      redraw()
      return
    }
  }

  canvas.value!.setPointerCapture(e.pointerId)
  drag = { kind: 'pan', lastX: e.clientX, lastY: e.clientY }
}

function onPointerMove(e: PointerEvent): void {
  altDown = e.altKey
  const d = displayFrame()
  const lp = localPos(e)
  mouseImg = screenToImg(lp.x, lp.y)

  if (!drag) {
    if (store.editMode === 'stamp') {
      redraw()
      return
    }
    if (store.editMode === 'mask' && store.maskSelected !== null) {
      const m = activeMaskShape()
      if (m?.kind === 'brush' || (m?.kind === 'polygon' && store.polyDrawing)) redraw()
    }
    return
  }
  dragMoved += Math.abs(e.movementX) + Math.abs(e.movementY)

  switch (drag.kind) {
    case 'pan': {
      if (!view.manual) {
        const z = fitScale()
        const off = fitOffsets(z, d!)
        view.x = off.x; view.y = off.y; view.zoom = z
      }
      view.manual = true
      view.x += e.clientX - drag.lastX
      view.y += e.clientY - drag.lastY
      drag.lastX = e.clientX
      drag.lastY = e.clientY
      break
    }
    case 'mask-line': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const g = linearGeom(m, d)
      const img = screenToImg(lp.x, lp.y)
      if (drag.which === 1) {
        // 中线：整体平移（联合钳制位移，避免贴边压缩渐变宽度）
        const dxRaw = (img.x - g.mid.x) / d.w
        const dyRaw = (img.y - g.mid.y) / d.h
        const dxMin = Math.max(-m.x1, -m.x2)
        const dxMax = Math.min(1 - m.x1, 1 - m.x2)
        const dyMin = Math.max(-m.y1, -m.y2)
        const dyMax = Math.min(1 - m.y1, 1 - m.y2)
        const dxn = Math.min(dxMax, Math.max(dxMin, dxRaw))
        const dyn = Math.min(dyMax, Math.max(dyMin, dyRaw))
        m.x1 += dxn
        m.x2 += dxn
        m.y1 += dyn
        m.y2 += dyn
      } else {
        // 端线：沿轴移动该线（另一端固定，保持最小长度）
        const anchor = drag.which === 0 ? g.p2 : g.p1
        let t = (img.x - anchor.x) * g.u.x + (img.y - anchor.y) * g.u.y
        t = Math.max(2, t)
        const nx = anchor.x + g.u.x * t
        const ny = anchor.y + g.u.y * t
        if (drag.which === 0) {
          m.x1 = Math.min(1, Math.max(0, nx / d.w))
          m.y1 = Math.min(1, Math.max(0, ny / d.h))
        } else {
          m.x2 = Math.min(1, Math.max(0, nx / d.w))
          m.y2 = Math.min(1, Math.max(0, ny / d.h))
        }
      }
      maskGeometryChanged()
      break
    }
    case 'mask-line-rotate': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const g = linearGeom(m, d)
      const img = screenToImg(lp.x, lp.y)
      // 绕中线中心旋转到鼠标方向（视觉逆时针为正）；Shift 吸附 15°
      let deg = -Math.atan2(img.y - g.mid.y, img.x - g.mid.x) * 180 / Math.PI
      if (e.shiftKey) deg = Math.round(deg / 15) * 15
      setLinearMaskAngle(drag.index, (deg + 360) % 360, drag.subIndex)   // 内部已 notifyChanged
      break
    }
    case 'mask-radial-center': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const img = screenToImg(lp.x, lp.y)
      m.cx = Math.min(1, Math.max(0, img.x / d.w))
      m.cy = Math.min(1, Math.max(0, img.y / d.h))
      maskGeometryChanged()
      break
    }
    case 'mask-radial-scale': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const g = radialGeom(m, d)
      const img = screenToImg(lp.x, lp.y)
      const dxp = img.x - g.cx, dyp = img.y - g.cy
      if (drag.axis === 'long') {
        const rx = Math.max(4, dist({ x: 0, y: 0 }, { x: dxp, y: dyp }))
        const R = Math.sqrt(rx * g.ry)
        m.radius = Math.max(0.01, Math.min(1.5, R / shortSide(d)))
        m.aspect = Math.max(0.1, Math.min(5, rx / Math.max(g.ry, 1e-3)))
      } else {
        const ry = Math.max(4, dist({ x: 0, y: 0 }, { x: dxp, y: dyp }))
        const R = Math.sqrt(g.rx * ry)
        m.radius = Math.max(0.01, Math.min(1.5, R / shortSide(d)))
        m.aspect = Math.max(0.1, Math.min(5, g.rx / Math.max(ry, 1e-3)))
      }
      maskGeometryChanged()
      break
    }
    case 'mask-radial-rotate': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const g = radialGeom(m, d)
      const img = screenToImg(lp.x, lp.y)
      m.angle = ((Math.atan2(img.y - g.cy, img.x - g.cx) * 180) / Math.PI + 360) % 360
      maskGeometryChanged()
      break
    }
    case 'mask-brush': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const stroke = m.strokes[drag.strokeIndex]
      const last = stroke[stroke.length - 1]
      const nx = mouseImg!.x / d.w, ny = mouseImg!.y / d.h
      if (!last || Math.abs(nx - last[0]) * d.w + Math.abs(ny - last[1]) * d.h > 3) {
        stroke.push([nx, ny])
        maskGeometryChanged()
      }
      break
    }
    case 'mask-poly-vertex': {
      const m = activeMaskShape(drag.index, drag.subIndex)
      if (!m || !d) break
      const img = screenToImg(lp.x, lp.y)
      m.points[drag.vertexIndex] = [
        Math.min(1, Math.max(0, img.x / d.w)),
        Math.min(1, Math.max(0, img.y / d.h)),
      ]
      maskGeometryChanged()
      break
    }
    case 'crop-move':
    case 'crop-handle': {
      if (!d) break
      const dxImg = (lp.x - drag.start.x) / curTransform().z
      const dyImg = (lp.y - drag.start.y) / curTransform().z
      applyCropDrag(drag.kind === 'crop-move' ? 'move' : drag.handle, drag.orig, dxImg, dyImg)
      break
    }
    case 'stamp-brush': {
      if (!d) break
      const img = screenToImg(lp.x, lp.y)
      const pt: [number, number] = [img.x / d.w, img.y / d.h]
      const prev = drag.points[drag.points.length - 1]
      if (!prev || Math.hypot((pt[0] - prev[0]) * d.w, (pt[1] - prev[1]) * d.h) >= 1.5) {
        drag.points.push(pt)
      }
      redraw()
      return
    }
  }
  redraw()
}

function safeReleaseCapture(e: PointerEvent): void {
  if (canvas.value?.hasPointerCapture(e.pointerId)) {
    canvas.value.releasePointerCapture(e.pointerId)
  }
}

function onPointerUp(e: PointerEvent): void {
  altDown = e.altKey
  if (!drag) {
    safeReleaseCapture(e)
    return
  }
  const d = displayFrame()
  if (drag.kind === 'pan' && dragMoved < 4 && store.dofPicking && d) {
    const lp = localPos(e)
    const p = screenToImg(lp.x, lp.y)
    if (p.x >= 0 && p.x < d.w && p.y >= 0 && p.y < d.h) {
      void pickDofFocusAt(p.x / d.w, p.y / d.h)
    }
  } else if (drag.kind === 'pan' && dragMoved < 4 && store.pickTarget !== null && d) {
    const lp = localPos(e)
    const p = screenToImg(lp.x, lp.y)
    if (p.x >= 0 && p.x < d.w && p.y >= 0 && p.y < d.h) {
      void imagePicked(p.x / d.w * store.width, p.y / d.h * store.height)
    }
  }
  if (drag.kind === 'stamp-brush') {
    const { srcStart, points } = drag
    drag = null
    safeReleaseCapture(e)
    redraw()
    void applyStampStroke(srcStart, points)
    return
  }
  if (drag.kind === 'mask-brush') brushStrokeCommitted(drag.index)
  if (drag.kind === 'mask-line' || drag.kind === 'mask-line-rotate'
      || drag.kind === 'mask-radial-center'
      || drag.kind === 'mask-radial-scale' || drag.kind === 'mask-radial-rotate'
      || drag.kind === 'mask-poly-vertex') {
    maskGeometryCommitted()
  }
  drag = null
  safeReleaseCapture(e)
  redraw()
}

function onPointerCancel(e: PointerEvent): void {
  if (drag?.kind === 'mask-brush') brushStrokeCommitted(drag.index)
  drag = null
  safeReleaseCapture(e)
  redraw()
}

function onDblClick(): void {
  if (store.editMode === 'mask' && store.polyDrawing) {
    const m = activeMaskShape()
    if (m?.kind === 'polygon' && m.points.length >= 3) {
      confirmPolygonMask()
      redraw()
    }
    return
  }
  zoomFit()
}

function onKey(e: KeyboardEvent): void {
  const target = e.target as HTMLElement | null
  if (target instanceof HTMLInputElement
      || target instanceof HTMLTextAreaElement
      || target instanceof HTMLSelectElement
      || target?.isContentEditable) return
  if (store.aiSettingsOpen || store.aiChatOpen || store.aiStudioOpen || store.prefsOpen) return
  if (e.key === 'Alt') { altDown = true; if (store.editMode === 'stamp') redraw() }
  if (e.key === '0') zoomFit()
  else if (e.key === '1') zoomOneToOne()
  else if (e.key === '+' || e.key === '=') zoomStep(1.25)
  else if (e.key === '-') zoomStep(0.8)
  else if (store.editMode === 'stamp' && e.key === '[') { adjustStampSize(-4); redraw() }
  else if (store.editMode === 'stamp' && e.key === ']') { adjustStampSize(4); redraw() }
}

function onKeyUp(e: KeyboardEvent): void {
  if (e.key === 'Alt') { altDown = false; if (store.editMode === 'stamp') redraw() }
}

let ro: ResizeObserver | null = null
let detailTimer: number | undefined

onMounted(() => {
  ro = new ResizeObserver(() => redraw())
  ro.observe(wrap.value!)
  window.addEventListener('keydown', onKey)
  window.addEventListener('keyup', onKeyUp)
  redraw()
})

onBeforeUnmount(() => {
  ro?.disconnect()
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('keyup', onKeyUp)
  if (detailTimer) window.clearTimeout(detailTimer)
})

// 视口需要的分辨率变了（放大到 1:1、窗口变大）：停手后补一张更清晰的图。
// 拖动/缩放过程中不发请求，避免和参数渲染抢同一个渲染线程。
watch(() => store.viewEdge, () => {
  if (detailTimer) window.clearTimeout(detailTimer)
  detailTimer = window.setTimeout(() => {
    detailTimer = undefined
    requestDetail()
  }, 260)
})

watch(() => store.frameVersion, () => redraw())
watch(() => store.zoomCommand.seq, () => {
  const cmd = store.zoomCommand
  if (cmd.action === 'fit') zoomFit()
  else if (cmd.action === 'one') zoomOneToOne()
  else if (cmd.action === 'in') zoomStep(1.25)
  else if (cmd.action === 'out') zoomStep(0.8)
  else if (cmd.action === 'pct') zoomToScale((cmd.value || 100) / 100)
})
watch(() => [themeId.value, store.stampSize, store.stampFeather, store.stampSourcePt, store.stampPickingSource, store.dofFocusPt, store.dofPicking, store.aiStudioOpen, store.aiChatOpen, store.aiWindowTab], () => redraw())
watch(() => [store.editMode, store.maskSelected, store.maskSubSelected, store.maskOverlay,
            store.maskAdjusting, store.activeTab, store.polyDrawing,
            store.maskHover, store.maskReveal, store.cropRect, store.cropAngle, store.comparing],
      () => redraw(), { deep: true })
watch(() => {
  const s = activeMaskShape()
  return s?.kind === 'polygon' ? s.points.length : 0
}, () => redraw())
watch(() => store.maskSelected !== null ? store.adjustments.masks[store.maskSelected]?.ops : null,
      () => redraw(), { deep: true })

const activePolyPoints = computed(() => {
  if (store.editMode !== 'mask' || !store.polyDrawing) return 0
  const m = activeMaskShape()
  return m?.kind === 'polygon' ? m.points.length : 0
})

const cursorClass = computed(() => {
  if (store.editMode === 'stamp') return 'cursor-stamp'
  if (store.dofPicking || store.pickTarget !== null) return 'cursor-cross'
  if (store.editMode === 'mask' || store.editMode === 'crop') return 'cursor-mode'
  return 'cursor-grab'
})
</script>

<template>
  <div ref="wrap" class="viewport" :class="cursorClass">
    <canvas
      ref="canvas"
      @wheel="onWheel"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerCancel"
      @pointerleave="() => { mouseImg = null; if (store.editMode === 'stamp') redraw() }"
      @dblclick="onDblClick"
      @contextmenu.prevent
    />

    <div v-if="store.showHistogramOverlay" class="hist-overlay" role="region" :aria-label="tx('直方图', 'Histogram')">
      <div class="hist-overlay-head">
        <span class="hist-overlay-title">{{ tx('直方图', 'Histogram') }}</span>
        <button
          type="button"
          class="hist-overlay-close"
          :aria-label="tx('关闭直方图', 'Hide Histogram')"
          :title="tx('关闭直方图', 'Hide Histogram')"
          @click="setShowHistogramOverlay(false)"
        >
          <Icon name="close" :size="11" />
        </button>
      </div>
      <Histogram :hist="store.histogram" />
    </div>

    <div v-if="store.loaded && store.editMode === 'mask' && store.polyDrawing" class="poly-bar">
      <span class="poly-count">{{ t('mask.polyStatus', { n: activePolyPoints }) }}</span>
      <button type="button" class="mini" :disabled="activePolyPoints === 0" @click="undoPolygonPoint()">{{ t('mask.polyUndo') }}</button>
      <button type="button" class="mini" :disabled="activePolyPoints === 0" @click="clearPolygonPoints()">{{ t('mask.polyClear') }}</button>
      <button type="button" class="mini solid" :disabled="activePolyPoints < 3" @click="confirmPolygonMask()">{{ t('mask.polyConfirm') }}</button>
      <button type="button" class="mini" @click="cancelPolygonDrawing()">{{ t('mask.polyCancel') }}</button>
    </div>

    <div v-if="store.loaded" class="zoom-bar">
      <button type="button" class="mini" :title="`${t('app.zoomFit')} (0)`" @click="zoomFit">{{ t('app.zoomFit') }}</button>
      <button type="button" class="mini" title="1:1 (1)" @click="zoomOneToOne">100%</button>
      <span class="zoom-val num">{{ zoomPct }}%</span>
    </div>

    <div v-if="!store.loaded" class="viewport-hint">
      <div class="hint-mark">
        <Icon name="image" :size="26" :stroke="1.35" />
      </div>
      <p class="hint-title">FernLens</p>
      <p class="hint-sub">{{ t('app.dropTitle') }}</p>
      <button type="button" class="btn solid hint-open" @click="emit('open')">
        <Icon name="open" :size="14" />
        <span>{{ t('app.pickBtn') }}</span>
      </button>
      <div class="hint-keys">
        <span><b class="kbd">Ctrl</b><b class="kbd">O</b> {{ t('app.open') }}</span>
        <span><b class="kbd">\</b> {{ t('app.compareHold') }}</span>
        <span><b class="kbd">0</b> {{ t('app.zoomFit') }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.viewport {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: var(--bg-canvas);
}
.viewport > canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  touch-action: none;
}
.cursor-grab > canvas { cursor: grab; }
.cursor-grab > canvas:active { cursor: grabbing; }
.cursor-cross > canvas { cursor: crosshair; }
.cursor-mode > canvas { cursor: crosshair; }
.cursor-stamp > canvas { cursor: none; }

/* 图片上方持续显示的直方图浮层 */
.hist-overlay {
  position: absolute;
  top: 12px;
  right: 14px;
  width: 236px;
  padding: 6px 8px 8px;
  border-radius: var(--r-2);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  z-index: 6;
  user-select: none;
}
.hist-overlay-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 5px;
}
.hist-overlay-title {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--ink-secondary);
}
.hist-overlay-close {
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  border-radius: var(--r-1);
  background: transparent;
  color: var(--ink-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.14s var(--ease), color 0.14s var(--ease);
}
.hist-overlay-close:hover {
  background: var(--bg-hover);
  color: var(--ink-primary);
}

/* 右下角缩放条 */
.zoom-bar {
  position: absolute;
  right: 16px;
  bottom: 14px;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 7px 4px 5px;
  border-radius: var(--r-2);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  user-select: none;
}
.zoom-val {
  min-width: 44px;
  text-align: right;
  font-size: 11.5px;
  color: var(--ink-secondary);
  padding-right: 4px;
}

.poly-bar {
  position: absolute;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border-radius: var(--r-2);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  user-select: none;
}
.poly-count {
  font-size: 12px;
  color: var(--ink-secondary);
  padding: 0 4px;
  white-space: nowrap;
}
.poly-bar .mini.solid {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: var(--accent-on-primary);
}
.poly-bar .mini.solid:disabled {
  opacity: 0.4;
}

/* 空态 */
.viewport-hint {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  color: var(--ink-muted);
  user-select: none;
  pointer-events: none;
  animation: fade-in 0.18s var(--ease);
}
@keyframes fade-in { from { opacity: 0; } to { opacity: 1; } }
.hint-mark {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  margin-bottom: 10px;
  border-radius: var(--r-3);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  color: var(--ink-secondary);
}
.hint-title {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--ink-primary);
}
.hint-sub {
  margin: 2px 0 0;
  font-size: 13px;
  color: var(--ink-secondary);
}
.hint-open {
  pointer-events: auto;
  margin-top: 14px;
  height: 32px;
  padding: 0 14px;
}
.hint-keys {
  display: flex;
  gap: 16px;
  margin-top: 18px;
  font-size: 12px;
  color: var(--ink-muted);
}
.hint-keys span { display: inline-flex; align-items: center; gap: 5px; }
.hint-keys .kbd { font-weight: 500; }
</style>
