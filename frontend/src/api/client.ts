/** REST + WebSocket 客户端。
 *  - backend/token 来自页面 URL 参数（Electron 以 ?backend=http://127.0.0.1:PORT&token=xx 打开）；
 *    缺省 = 同源（开发模式走 vite 代理）。
 */
import type { Adjustments, AiMaskTarget, MaskState } from './types'

const qs = new URLSearchParams(location.search)
export const backendBase = (qs.get('backend') ?? '').replace(/\/+$/, '')
export const authToken = qs.get('token') ?? ''

export function authUrl(path: string): string {
  const sep = path.includes('?') ? '&' : '?'
  return backendBase + path + (authToken ? `${sep}token=${encodeURIComponent(authToken)}` : '')
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(authUrl(path), init)
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const j = await res.json()
      if (j?.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* 保留 statusText */ }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

function post<T>(path: string, payload: unknown): Promise<T> {
  return req<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

// ---- 数据类型 ----
export interface Meta { app: string; version: string; rawpy: boolean; gpu: boolean; width: number; height: number }
export interface HistData { master: number[]; red: number[]; green: number[]; blue: number[] }
export interface PickResult { r: number; g: number; b: number; hue: number }
export type RectNorm = [number, number, number, number]

/** 打开结果（单图入列并选中）。 */
export interface OpenResult {
  id: number; name: string; width: number; height: number; serial: number; library: number
}

export interface LibraryItem {
  id: number; name: string; width: number; height: number; serial: number; current: boolean
}

// ---- REST ----
export const getMeta = () => req<Meta>('/api/meta')
export const getDefaults = () => req<{ adjustments: Adjustments }>('/api/defaults')

export async function openUpload(file: File): Promise<OpenResult> {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(authUrl('/api/open-upload'), { method: 'POST', body: fd })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.json()
}

/** Electron 模式：传本地路径（含 RAW），入列并选中。 */
export const openPath = (path: string) => post<OpenResult>('/api/open', { path })

// ---- 多图图库 ----
export const getLibrary = () => req<{ images: LibraryItem[] }>('/api/library')
export const selectLibrary = (id: number) =>
  post<{ id: number; name: string; width: number; height: number; serial: number; dof?: DofParams | null }>(
    '/api/library/select', { id })
export const removeLibrary = (id: number) =>
  post<{ images: LibraryItem[] }>('/api/library/remove', { id })
export const thumbUrl = (id: number, serial: number) => {
  const base = authUrl(`/api/library/${id}/thumb`)
  return base + (base.includes('?') ? '&' : '?') + `v=${serial}`
}
export const originalUrl = (id: number) => authUrl(`/api/library/${id}/original`)

/** Electron 模式：服务端渲染后直写磁盘（urgent 槽位）。 */
export const saveToPath = (path: string, adjustments: Adjustments) =>
  post<{ rid: number; saved: boolean; path: string }>('/api/save', { path, adjustments })

/** 浏览器模式：同步渲染整幅并触发下载。 */
export async function renderDownload(adjustments: Adjustments, format: string, filename: string): Promise<void> {
  const bytes = await renderBytes(adjustments, format)
  const url = URL.createObjectURL(new Blob([bytes]))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

/** 渲染整幅并返回字节（Electron 原生保存与浏览器下载共用）。 */
export async function renderBytes(adjustments: Adjustments, format: string): Promise<ArrayBuffer> {
  const res = await fetch(authUrl('/api/render'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ adjustments, format }),
  })
  if (!res.ok) {
    let detail = `${res.status}`
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.arrayBuffer()
}

// ---- Electron 原生桥（desktop/preload.cjs 注入；浏览器里不存在）----
export interface NativeBridge {
  openImageDialog: () => Promise<string[] | null>
  saveImageDialog: (defaultName: string) => Promise<string | null>
  writeFile: (filePath: string, bytes: Uint8Array) => Promise<boolean>
}

export const native: NativeBridge | null =
  (window as unknown as { fernlensNative?: NativeBridge }).fernlensNative ?? null

/** Electron：原生打开对话框（支持多选）→ 按路径逐张入列（支持 RAW）。 */
export async function openDesktop(): Promise<string[] | null> {
  if (!native) return null
  return native.openImageDialog()
}

/** Electron：原生保存对话框 → 渲染 → 落盘。返回保存路径（取消返回 null）。 */
export async function saveDesktop(adjustments: Adjustments, defaultName = 'fernlens.png'): Promise<string | null> {
  if (!native) return null
  const path = await native.saveImageDialog(defaultName)
  if (!path) return null
  const ext = (path.split('.').pop() || 'png').toLowerCase()
  const format = ext === 'jpeg' ? 'jpg' : ext
  const bytes = await renderBytes(adjustments, format)
  await native.writeFile(path, new Uint8Array(bytes))
  return path
}

export const applyStamp = (src_rect: RectNorm, dst_rect: RectNorm, feather: number) =>
  post<{ serial: number }>('/api/stamp', { src_rect, dst_rect, feather })
export const applyStampBrush = (
  src_start: [number, number],
  points: [number, number][],
  radius: number,
  feather: number,
  opacity: number,
) =>
  post<{ serial: number }>('/api/stamp/brush', { src_start, points, radius, feather, opacity })
export const stampUndo = () => post<{ serial: number }>('/api/stamp/undo', {})
export const stampClear = () => post<{ serial: number }>('/api/stamp/clear', {})

export const cropGeometry = (rect: RectNorm, angle: number, masks: MaskState[]) =>
  post<{ masks: MaskState[]; baked: boolean; width: number; height: number }>(
    '/api/geometry/crop', { rect, angle, masks })
export const rotateGeometry = (clockwise: boolean, masks: MaskState[]) =>
  post<{ masks: MaskState[]; width: number; height: number }>(
    '/api/geometry/rotate', { clockwise, masks })

export const pickAt = (x: number, y: number, patch = 5) =>
  post<PickResult>('/api/pick', { x, y, patch })

export type AiApiFormat = 'openai-chat' | 'openai-responses' | 'anthropic' | 'gemini'

export const AI_FORMAT_META: Record<AiApiFormat, {
  label: string
  shortLabel: string
  defaultUrl: string
  modelHint: string
}> = {
  'openai-chat': {
    label: 'OpenAI Chat (/chat/completions)',
    shortLabel: 'OpenAI Chat',
    defaultUrl: 'https://api.openai.com/v1',
    modelHint: 'gpt-4o / qwen-vl-max / deepseek-chat',
  },
  'openai-responses': {
    label: 'OpenAI Responses (/responses)',
    shortLabel: 'OpenAI Responses',
    defaultUrl: 'https://api.openai.com/v1',
    modelHint: 'gpt-4.1 / gpt-5 / o3',
  },
  'anthropic': {
    label: 'Anthropic (/v1/messages)',
    shortLabel: 'Anthropic',
    defaultUrl: 'https://api.anthropic.com',
    modelHint: 'claude-sonnet-4-5 / claude-3-7-sonnet-latest',
  },
  'gemini': {
    label: 'Google Gemini (generateContent)',
    shortLabel: 'Gemini',
    defaultUrl: 'https://generativelanguage.googleapis.com/v1beta',
    modelHint: 'gemini-2.5-flash / gemini-2.5-pro',
  },
}

export interface AiProvider {
  id: string
  name: string
  format: AiApiFormat
  baseUrl: string
  apiKey: string
  models: string[]
  availableModels: string[]
  enabled: boolean
}

export interface AiModelRef {
  providerId: string
  model: string
}

/** 保存在程序目录 api.json 中的多接口、多模型 AI 配置。 */
export interface AiConfig {
  version: number
  providers: AiProvider[]
  activeLlm: AiModelRef
  activeImage: AiModelRef
  /** AI 调整强度 0.2..1（默认 0.6）：统一缩放 AI 返回的参数幅度，越小越克制。 */
  strength: number
  intent: string
}

/** AI 调整强度的默认值与允许范围（与服务端 auto.AI_DEFAULT_STRENGTH 对应）。 */
export const AI_STRENGTH_DEFAULT = 0.6
export const AI_STRENGTH_MIN = 0.2
export const AI_STRENGTH_MAX = 1

export function newAiProvider(format: AiApiFormat = 'openai-chat', index = 1): AiProvider {
  const id = `prov_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
  return {
    id,
    name: `${AI_FORMAT_META[format].shortLabel} #${index}`,
    format,
    baseUrl: AI_FORMAT_META[format].defaultUrl,
    apiKey: '',
    models: [],
    availableModels: [],
    enabled: true,
  }
}

export const emptyAiConfig = (): AiConfig => ({
  version: 2,
  providers: [],
  activeLlm: { providerId: '', model: '' },
  activeImage: { providerId: '', model: '' },
  strength: AI_STRENGTH_DEFAULT,
  intent: '',
})

export function cloneAiConfig(c: AiConfig): AiConfig {
  return {
    version: c.version || 2,
    providers: c.providers.map((p) => ({
      ...p,
      models: [...p.models],
      availableModels: [...p.availableModels],
    })),
    activeLlm: { ...c.activeLlm },
    activeImage: { ...c.activeImage },
    strength: c.strength,
    intent: c.intent,
  }
}

function normalizeFormat(raw: unknown): AiApiFormat {
  const s = String(raw ?? '').trim().toLowerCase()
  if (s === 'openai-responses' || s === 'responses') return 'openai-responses'
  if (s === 'anthropic' || s === 'claude') return 'anthropic'
  if (s === 'gemini' || s === 'google') return 'gemini'
  return 'openai-chat'
}

function fromServerConfig(raw: Record<string, unknown>): AiConfig {
  const arr = Array.isArray(raw.providers) ? raw.providers : []
  const providers: AiProvider[] = arr
    .filter((it): it is Record<string, unknown> => !!it && typeof it === 'object')
    .map((p, idx) => ({
      id: String(p.id || `prov_${idx + 1}`),
      name: String(p.name || `Provider #${idx + 1}`),
      format: normalizeFormat(p.format),
      baseUrl: String(p.base_url ?? p.baseUrl ?? ''),
      apiKey: String(p.api_key ?? p.apiKey ?? ''),
      models: Array.isArray(p.models) ? p.models.map((m) => String(m)).filter(Boolean) : [],
      availableModels: Array.isArray(p.available_models ?? p.availableModels)
        ? ((p.available_models ?? p.availableModels) as unknown[]).map((m) => String(m)).filter(Boolean)
        : [],
      enabled: p.enabled !== false,
    }))
  const llmRaw = (raw.active_llm ?? raw.activeLlm ?? {}) as Record<string, unknown>
  const imgRaw = (raw.active_image ?? raw.activeImage ?? {}) as Record<string, unknown>
  const strength = typeof raw.strength === 'number' && Number.isFinite(raw.strength)
    ? Math.min(AI_STRENGTH_MAX, Math.max(AI_STRENGTH_MIN, raw.strength))
    : AI_STRENGTH_DEFAULT
  return {
    version: typeof raw.version === 'number' ? raw.version : 2,
    providers,
    activeLlm: {
      providerId: String(llmRaw.provider_id ?? llmRaw.providerId ?? ''),
      model: String(llmRaw.model ?? ''),
    },
    activeImage: {
      providerId: String(imgRaw.provider_id ?? imgRaw.providerId ?? ''),
      model: String(imgRaw.model ?? ''),
    },
    strength,
    intent: String(raw.intent ?? ''),
  }
}

function toServerConfig(c: AiConfig): Record<string, unknown> {
  return {
    version: 2,
    active_llm: { provider_id: c.activeLlm.providerId, model: c.activeLlm.model },
    active_image: { provider_id: c.activeImage.providerId, model: c.activeImage.model },
    strength: c.strength,
    intent: c.intent,
    providers: c.providers.map((p) => ({
      id: p.id,
      name: p.name.trim(),
      format: p.format,
      base_url: p.baseUrl.trim(),
      api_key: p.apiKey.trim(),
      models: p.models.map((m) => m.trim()).filter(Boolean),
      available_models: p.availableModels.map((m) => m.trim()).filter(Boolean),
      enabled: p.enabled,
    })),
  }
}

export const aiProviderReady = (p: AiProvider | null | undefined): boolean =>
  !!(p && p.enabled && p.baseUrl.trim() && p.apiKey.trim() && p.models.length > 0)

export interface ConfiguredModelEntry {
  key: string
  providerId: string
  providerName: string
  format: AiApiFormat
  model: string
  label: string
}

export function encodeModelKey(ref: AiModelRef): string {
  return ref.providerId && ref.model ? `${ref.providerId}::${ref.model}` : ''
}

export function decodeModelKey(key: string): AiModelRef {
  const idx = key.indexOf('::')
  if (idx <= 0) return { providerId: '', model: '' }
  return { providerId: key.slice(0, idx), model: key.slice(idx + 2) }
}

export function allConfiguredModels(c: AiConfig): ConfiguredModelEntry[] {
  const out: ConfiguredModelEntry[] = []
  for (const p of c.providers) {
    if (!p.enabled || !p.baseUrl.trim() || !p.apiKey.trim()) continue
    for (const m of p.models) {
      const model = m.trim()
      if (!model) continue
      const fmtLabel = AI_FORMAT_META[p.format]?.shortLabel ?? p.format
      out.push({
        key: `${p.id}::${model}`,
        providerId: p.id,
        providerName: p.name || fmtLabel,
        format: p.format,
        model,
        label: `[${fmtLabel}] ${p.name || p.id} · ${model}`,
      })
    }
  }
  return out
}

export function resolveActiveModel(c: AiConfig, role: 'llm' | 'image'): AiModelRef | null {
  const ref = role === 'image' ? c.activeImage : c.activeLlm
  const entries = allConfiguredModels(c)
  if (ref.providerId && ref.model) {
    const hit = entries.find((e) => e.providerId === ref.providerId && e.model === ref.model)
    if (hit) return { providerId: hit.providerId, model: hit.model }
  }
  if (role === 'llm' && entries.length > 0) {
    return { providerId: entries[0].providerId, model: entries[0].model }
  }
  return null
}

/** 对话/参数（1、2 号功能）是否可用。 */
export const aiConfigComplete = (c: AiConfig): boolean => resolveActiveModel(c, 'llm') !== null

/** 生图（3 号功能）是否可用。 */
export const aiImageComplete = (c: AiConfig): boolean => resolveActiveModel(c, 'image') !== null

export async function fetchAiConfig(): Promise<AiConfig> {
  const raw = await req<Record<string, unknown>>('/api/ai/config')
  return fromServerConfig(raw)
}

export async function saveAiConfigFile(c: AiConfig): Promise<AiConfig> {
  const raw = await req<Record<string, unknown>>('/api/ai/config', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(toServerConfig(c)),
  })
  return fromServerConfig(raw)
}

/** 测试单个接口连通性并拉取可用模型列表（支持 4 种协议）。 */
export const testAiProvider = (p: Pick<AiProvider, 'format' | 'baseUrl' | 'apiKey'>) =>
  post<{ ok: boolean; models: string[] }>('/api/ai/test', {
    config: {
      format: p.format,
      base_url: p.baseUrl.trim(),
      api_key: p.apiKey.trim(),
      model: '',
    },
  })

/** AI 蒙版识别（本地像素级 SAM2 + U²-Net），返回掩码数据。 */
export interface AiMaskResult {
  target: string
  model: string
  mask_png?: string
  width?: number; height?: number
}
export const aiMask = (target: AiMaskTarget) =>
  post<AiMaskResult>('/api/mask/ai', { target, engine: 'local' })

// ---- 本地分割模型（SAM2 + U2Net 家族，ONNX）----
export interface LocalModelsStatus {
  runtime: boolean
  ready: boolean
  models: Record<string, { file: string; ready: boolean; size: number }>
}
export interface LocalModelsProgress extends LocalModelsStatus {
  running: boolean; done: boolean; error: string
  current: string; received: number; total: number
}
export const getLocalModels = () => req<LocalModelsStatus>('/api/ai/models')
export const downloadLocalModels = () => post<{ started: boolean; reason?: string }>('/api/ai/models/download', {})
export const localModelsProgress = () => req<LocalModelsProgress>('/api/ai/models/progress')

export const autoGrade = (mode: 'rule' | 'ai', cfg?: AiConfig, intent?: string) => {
  const active = cfg ? resolveActiveModel(cfg, 'llm') : null
  return post<{ adjustments: Partial<Adjustments>; note: string; model: string }>(
    '/api/auto', {
      mode,
      config: active ? { provider_id: active.providerId, model: active.model } : undefined,
      intent: intent !== undefined ? intent.trim() : undefined,
      strength: cfg ? cfg.strength : undefined,
    })
}

export type DepthRelightPreset = 'studio' | 'atmosphere' | 'warm_cool' | 'cinematic'

export interface DofParams {
  focus: number
  aperture: number
  dof_range: number
  bokeh_highlight: number
}

export interface DofPickResult {
  focus: number
  depth_preview_png: string
}

export interface DofResult extends DofParams {
  serial: number
  active: boolean
  depth_preview_png: string
}

export const aiDofPick = (x: number, y: number, dof_range = 20) =>
  post<DofPickResult>('/api/ai/dof/pick', { x, y, dof_range })

export const aiDofApply = (params: DofParams) =>
  post<DofResult>('/api/ai/dof', params)

export const aiDofClear = () =>
  post<{ serial: number; active: boolean }>('/api/ai/dof/clear', {})

export interface DepthRelightResult {
  preset: string
  model: string
  depth_preview_png: string
  preview_w: number
  preview_h: number
  masks: MaskState[]
}

export const aiDepthRelight = (
  preset: DepthRelightPreset,
  strength = 1.0,
  near_bias = 0.0,
  masks_only = false,
) =>
  post<DepthRelightResult>('/api/ai/depth-relight', { preset, strength, near_bias, masks_only })

export interface ColorMatchResult {
  adjustments: Partial<Adjustments>
  ref_palette: string[]
  src_palette: string[]
  protect_subject: boolean
  note: string
}

export async function aiColorMatch(opts: {
  file?: File
  refId?: number
  strength?: number
  protectSubject?: boolean
}): Promise<ColorMatchResult> {
  const fd = new FormData()
  if (opts.file) fd.append('file', opts.file)
  if (opts.refId != null) fd.append('ref_id', String(opts.refId))
  fd.append('strength', String(opts.strength ?? 0.75))
  fd.append('protect_subject', opts.protectSubject ? 'true' : 'false')
  return req<ColorMatchResult>('/api/ai/color-match', { method: 'POST', body: fd })
}

export const fetchHistogram = () => req<HistData>('/api/histogram')

// ---- WebSocket 帧通道 ----
export interface ServerEvent {
  type: 'busy' | 'saved' | 'error'
  busy?: boolean
  rid?: number
  ok?: boolean
  path?: string
  error?: string
  message?: string
  kind?: string
}

export class RenderSocket {
  private ws: WebSocket | null = null
  private retry = 0
  private closed = false
  onFrame: ((rid: number, isFull: boolean, jpeg: ArrayBuffer) => void) | null = null
  onEvent: ((ev: ServerEvent) => void) | null = null
  onState: ((connected: boolean) => void) | null = null

  connect(): void {
    this.closed = false
    const base = (backendBase || location.origin).replace(/^http/, 'ws')
    const url = `${base}/ws${authToken ? `?token=${encodeURIComponent(authToken)}` : ''}`
    const ws = new WebSocket(url)
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onopen = () => { this.retry = 0; this.onState?.(true) }
    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        if (ev.data.byteLength <= 5) return
        const view = new DataView(ev.data)
        const rid = view.getUint32(0)
        const isFull = view.getUint8(4) === 1
        this.onFrame?.(rid, isFull, ev.data.slice(5))
      } else {
        try { this.onEvent?.(JSON.parse(ev.data as string)) } catch { /* 忽略坏消息 */ }
      }
    }
    ws.onclose = () => {
      this.ws = null
      this.onState?.(false)
      if (!this.closed && this.retry < 8) {
        setTimeout(() => this.connect(), 400 * 2 ** this.retry++)
      }
    }
    ws.onerror = () => ws.close()
  }

  sendRender(rid: number, kind: 'preview' | 'full', adjustments: unknown, edge = 0): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: 'render', rid, kind, edge, adjustments }))
    }
  }

  close(): void {
    this.closed = true
    this.ws?.close()
  }
}
