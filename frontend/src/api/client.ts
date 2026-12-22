/** REST + WebSocket 客户端。
 *  - backend/token 来自页面 URL 参数（Electron 以 ?backend=http://127.0.0.1:PORT&token=xx 打开）；
 *    缺省 = 同源（开发模式走 vite 代理）。
 */
import type { Adjustments, AiMaskOp, AiMaskTarget, MaskState } from './types'

const qs = new URLSearchParams(location.search)
export const backendBase = (qs.get('backend') ?? '').replace(/\/+$/, '')
export const authToken = qs.get('token') ?? ''

let activeClientTabId = 'default'
export function setClientTabId(tabId: string): void {
  activeClientTabId = (tabId || 'default').trim() || 'default'
}
export function getClientTabId(): string {
  return activeClientTabId
}

export function authUrl(path: string, withTab = false): string {
  let out = backendBase + path
  const append = (k: string, v: string) => {
    const sep = out.includes('?') ? '&' : '?'
    out += `${sep}${k}=${encodeURIComponent(v)}`
  }
  if (authToken) append('token', authToken)
  if (withTab) append('tab_id', activeClientTabId)
  return out
}

function mergeTabHeader(init?: RequestInit): RequestInit {
  const headers = new Headers(init?.headers)
  headers.set('X-Tab-Id', activeClientTabId)
  return { ...init, headers }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(authUrl(path), mergeTabHeader(init))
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
export type MediaType = 'none' | 'photo' | 'video'

export interface LutInfo {
  name: string
  size: number
  enabled: boolean
  strength: number
}

export interface VideoItem {
  id: number
  name: string
  width: number
  height: number
  fps: number
  frame_count: number
  duration: number
  trim_start: number
  trim_end: number
  current_time: number
  serial: number
  current: boolean
}

export interface VideoExportStatus {
  job_id: string
  status: 'running' | 'done' | 'error'
  progress: number
  done_frames: number
  total_frames: number
  error: string
  filename: string
  output_path: string
}

export interface Meta {
  app: string
  version: string
  rawpy: boolean
  gpu: boolean
  gpu_device?: string
  ffmpeg?: boolean
  media_type?: MediaType
  lut?: LutInfo | null
  width: number
  height: number
}
export interface HistData { master: number[]; red: number[]; green: number[]; blue: number[] }
export interface PickResult {
  r: number
  g: number
  b: number
  hue: number
  valid?: boolean
  invalid_reason?: 'black' | 'white' | ''
}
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
  const res = await fetch(authUrl('/api/open-upload'), mergeTabHeader({ method: 'POST', body: fd }))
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
export const getLibrary = () => req<{ images: LibraryItem[]; media_type?: MediaType }>('/api/library')
export const selectLibrary = (id: number) =>
  post<{ id: number; name: string; width: number; height: number; serial: number; dof?: DofParams | null }>(
    '/api/library/select', { id })
export const removeLibrary = (id: number) =>
  post<{ images: LibraryItem[]; media_type?: MediaType }>('/api/library/remove', { id })
export const thumbUrl = (id: number, serial: number) => {
  const base = authUrl(`/api/library/${id}/thumb`, true)
  return base + (base.includes('?') ? '&' : '?') + `v=${serial}`
}
export const originalUrl = (id: number) => authUrl(`/api/library/${id}/original`, true)

// ---- 多标签页管理 ----
export const selectTabApi = (tab_id: string) =>
  post<{
    tab_id: string
    media_type: MediaType
    images: LibraryItem[]
    videos: VideoItem[]
    current_video: VideoItem | null
    lut: LutInfo | null
  }>('/api/tabs/select', { tab_id })

export const closeTabApi = (tab_id: string) =>
  post<{ ok: boolean }>('/api/tabs/close', { tab_id })

// ---- 视频导入 / 预览 / 截切 / 合并 / LUT 烧入 ----
export async function openVideoUpload(file: File): Promise<{
  video: VideoItem
  videos: VideoItem[]
  media_type: MediaType
  lut: LutInfo | null
}> {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(authUrl('/api/video/open-upload'), mergeTabHeader({ method: 'POST', body: fd }))
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.json()
}

export const openVideoPath = (path: string) =>
  post<{ video: VideoItem; videos: VideoItem[]; media_type: MediaType; lut: LutInfo | null }>(
    '/api/video/open', { path })

export const getVideoLibrary = () =>
  req<{ videos: VideoItem[]; current: VideoItem | null; media_type: MediaType; lut: LutInfo | null; ffmpeg?: boolean }>(
    '/api/video/library')

export const selectVideoApi = (id: number, time?: number) =>
  post<{ video: VideoItem; videos: VideoItem[]; time: number; serial: number }>(
    '/api/video/select', { id, time })

export const removeVideoApi = (id: number) =>
  post<{ videos: VideoItem[]; current: VideoItem | null; media_type: MediaType }>(
    '/api/video/remove', { id })

export const seekVideoApi = (time: number) =>
  post<{ time: number; frame_index: number; serial: number; width: number; height: number }>(
    '/api/video/seek', { time })

export const setVideoTrimApi = (id: number | null, start: number, end: number) =>
  post<{ video: VideoItem; videos: VideoItem[] }>('/api/video/set-trim', { id, start, end })

export const trimVideoApi = (id: number | null, start: number, end: number, replace = false, name = '') =>
  post<{ video: VideoItem; videos: VideoItem[] }>('/api/video/trim', { id, start, end, replace, name })

export const mergeVideosApi = (ids: number[], name = '') =>
  post<{ video: VideoItem; videos: VideoItem[] }>('/api/video/merge', { ids, name })

export const videoThumbUrl = (id: number, serial: number) => {
  const base = authUrl(`/api/video/${id}/thumb`, true)
  return base + (base.includes('?') ? '&' : '?') + `v=${serial}`
}

export async function uploadLutApi(file: File): Promise<{ lut: LutInfo }> {
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(authUrl('/api/lut/upload'), mergeTabHeader({ method: 'POST', body: fd }))
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.json()
}

export const configLutApi = (opts: { enabled?: boolean; strength?: number }) =>
  post<{ lut: LutInfo | null }>('/api/lut/config', opts)

export const clearLutApi = () => post<{ lut: null }>('/api/lut/clear', {})

export async function exportLutCubeApi(adjustments: Adjustments, size = 33, title = 'FernLens Grade'): Promise<void> {
  const res = await fetch(authUrl('/api/lut/export'), mergeTabHeader({
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ adjustments, size, title }),
  }))
  if (!res.ok) {
    let detail = `${res.status}`
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${title.replace(/[\\/:*?"<>|]+/g, '_') || 'fernlens-grade'}.cube`
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

export const startVideoExportApi = (payload: {
  video_ids?: number[]
  adjustments: Adjustments
  use_lut?: boolean
  lut_strength?: number
  output_path?: string
}) => post<VideoExportStatus>('/api/video/export', payload)

export const videoExportStatusApi = (jobId: string) =>
  req<VideoExportStatus>(`/api/video/export/status/${encodeURIComponent(jobId)}`)

export const videoExportDownloadUrl = (jobId: string) =>
  authUrl(`/api/video/export/download/${encodeURIComponent(jobId)}`)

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
  const res = await fetch(authUrl('/api/render'), mergeTabHeader({
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ adjustments, format }),
  }))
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
  openVideoDialog?: () => Promise<string[] | null>
  saveImageDialog: (defaultName: string) => Promise<string | null>
  saveVideoDialog?: (defaultName: string) => Promise<string | null>
  writeFile: (filePath: string, bytes: Uint8Array) => Promise<boolean>
  openExternal?: (url: string) => Promise<boolean>
}

export const native: NativeBridge | null =
  (window as unknown as { fernlensNative?: NativeBridge }).fernlensNative ?? null

export function openExternalUrl(url: string): void {
  if (native?.openExternal) {
    void native.openExternal(url)
  } else {
    window.open(url, '_blank', 'noopener,noreferrer')
  }
}

function extFromPath(filePath: string): string {
  const base = filePath.split(/[/\\]/).pop() || ''
  const dot = base.lastIndexOf('.')
  const ext = dot >= 0 ? base.slice(dot + 1).toLowerCase() : 'png'
  if (ext === 'jpeg') return 'jpg'
  if (ext === 'jpg' || ext === 'png' || ext === 'webp' || ext === 'tif' || ext === 'tiff') return ext
  return 'png'
}

/** Electron：按已知路径直接渲染并写回（用于「文件 → 保存」）。 */
export async function saveDesktopToPath(adjustments: Adjustments, filePath: string): Promise<string | null> {
  if (!native || !filePath) return null
  const format = extFromPath(filePath)
  const bytes = await renderBytes(adjustments, format)
  await native.writeFile(filePath, new Uint8Array(bytes))
  return filePath
}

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
  const format = extFromPath(path)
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
export const rotateGeometry = (clockwise: boolean, masks: MaskState[], turns = 1) =>
  post<{ masks: MaskState[]; width: number; height: number }>(
    '/api/geometry/rotate', { clockwise, turns, masks })
export const flipGeometry = (horizontal: boolean, masks: MaskState[]) =>
  post<{ masks: MaskState[]; width: number; height: number }>(
    '/api/geometry/flip', { horizontal, masks })

export const pickAt = (x: number, y: number, patch = 5) =>
  post<PickResult>('/api/pick', { x, y, patch })

export type AiApiFormat =
  | 'openai-chat'
  | 'openai-responses'
  | 'anthropic'
  | 'gemini'
  | 'openai-image'
  | 'volcengine-image'
  | 'dashscope-image'

export type AiProviderKind = 'llm' | 'image' | 'both'
export type ThinkingEffort = '' | 'off' | 'low' | 'medium' | 'high' | 'max'

export interface AiProviderSettings {
  temperature?: number | null
  maxTokens?: number | null
  topP?: number | null
  timeout?: number | null
  thinkingEffort?: ThinkingEffort
  thinkingBudget?: number | null
  systemPrompt?: string
  size?: string
  quality?: string
  aspectRatio?: string
  outputFormat?: string
}

export const AI_FORMAT_META: Record<AiApiFormat, {
  label: string
  shortLabel: string
  defaultUrl: string
  modelHint: string
  roles: ('llm' | 'image')[]
}> = {
  'openai-chat': {
    label: 'OpenAI Chat (/chat/completions)',
    shortLabel: 'OpenAI Chat',
    defaultUrl: 'https://api.openai.com/v1',
    modelHint: 'gpt-4o / deepseek-chat / qwen-vl-max',
    roles: ['llm', 'image'],
  },
  'openai-responses': {
    label: 'OpenAI Responses (/responses)',
    shortLabel: 'OpenAI Responses',
    defaultUrl: 'https://api.openai.com/v1',
    modelHint: 'gpt-4.1 / gpt-5 / o3',
    roles: ['llm'],
  },
  'anthropic': {
    label: 'Anthropic (/v1/messages)',
    shortLabel: 'Anthropic',
    defaultUrl: 'https://api.anthropic.com',
    modelHint: 'claude-sonnet-4-5 / claude-3-7-sonnet-latest',
    roles: ['llm', 'image'],
  },
  'gemini': {
    label: 'Google Gemini (generateContent)',
    shortLabel: 'Gemini',
    defaultUrl: 'https://generativelanguage.googleapis.com/v1beta',
    modelHint: 'gemini-2.5-flash / gemini-2.5-flash-image-preview',
    roles: ['llm', 'image'],
  },
  'openai-image': {
    label: 'OpenAI Images (/images/edits)',
    shortLabel: 'OpenAI Image',
    defaultUrl: 'https://api.openai.com/v1',
    modelHint: 'gpt-image-1 / dall-e-2 / dall-e-3',
    roles: ['image'],
  },
  'volcengine-image': {
    label: '字节跳动火山方舟 (/images/generations)',
    shortLabel: 'Volcengine',
    defaultUrl: 'https://ark.cn-beijing.volces.com/api/v3',
    modelHint: 'doubao-seededit-3-0-i2i-250628 / doubao-seedream-4-0-250828',
    roles: ['image'],
  },
  'dashscope-image': {
    label: '通义百炼生图 (DashScope Multimodal / Wanx)',
    shortLabel: 'DashScope',
    defaultUrl: 'https://dashscope.aliyuncs.com/api/v1',
    modelHint: 'qwen-image-edit / wanx2.1-imageedit',
    roles: ['image'],
  },
}

export interface AiProvider {
  id: string
  name: string
  kind: AiProviderKind
  preset: string
  format: AiApiFormat
  baseUrl: string
  apiKey: string
  models: string[]
  availableModels: string[]
  enabled: boolean
  settings: AiProviderSettings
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

export function newAiProvider(
  format: AiApiFormat = 'openai-chat',
  index = 1,
  kind: AiProviderKind = 'llm',
  preset = 'custom',
): AiProvider {
  const id = `prov_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
  return {
    id,
    name: `${AI_FORMAT_META[format].shortLabel} #${index}`,
    kind,
    preset,
    format,
    baseUrl: preset === 'custom' ? '' : AI_FORMAT_META[format].defaultUrl,
    apiKey: '',
    models: [],
    availableModels: [],
    enabled: true,
    settings: {},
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

export function cloneAiProvider(p: AiProvider): AiProvider {
  return {
    ...p,
    models: [...p.models],
    availableModels: [...p.availableModels],
    settings: { ...(p.settings || {}) },
  }
}

export function cloneAiConfig(c: AiConfig): AiConfig {
  return {
    version: c.version || 2,
    providers: c.providers.map((p) => cloneAiProvider(p)),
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
  if (s === 'openai-image' || s === 'openai_image' || s === 'images' || s === 'dalle') return 'openai-image'
  if (s === 'volcengine-image' || s === 'volcengine_image' || s === 'volcengine' || s === 'bytedance' || s === 'ark') {
    return 'volcengine-image'
  }
  if (s === 'dashscope-image' || s === 'dashscope_image' || s === 'dashscope' || s === 'qwen-image' || s === 'wanx') {
    return 'dashscope-image'
  }
  return 'openai-chat'
}

function normalizeKind(raw: unknown): AiProviderKind {
  const s = String(raw ?? '').trim().toLowerCase()
  if (s === 'llm' || s === 'chat' || s === 'text' || s === 'language') return 'llm'
  if (s === 'image' || s === 'img' || s === 'image-gen') return 'image'
  return 'both'
}

function fromServerSettings(raw: unknown): AiProviderSettings {
  if (!raw || typeof raw !== 'object') return {}
  const o = raw as Record<string, unknown>
  const out: AiProviderSettings = {}
  const num = (v: unknown): number | null => {
    if (v === null || v === undefined || v === '') return null
    const n = Number(v)
    return Number.isFinite(n) ? n : null
  }
  const t = num(o.temperature)
  if (t !== null) out.temperature = t
  const mt = num(o.max_tokens ?? o.maxTokens)
  if (mt !== null) out.maxTokens = mt
  const tp = num(o.top_p ?? o.topP)
  if (tp !== null) out.topP = tp
  const to = num(o.timeout)
  if (to !== null) out.timeout = to
  const te = String(o.thinking_effort ?? o.thinkingEffort ?? '').trim().toLowerCase()
  if (te === 'off' || te === 'low' || te === 'medium' || te === 'high' || te === 'max') {
    out.thinkingEffort = te
  }
  const tb = num(o.thinking_budget ?? o.thinkingBudget)
  if (tb !== null) out.thinkingBudget = tb
  const sp = String(o.system_prompt ?? o.systemPrompt ?? '').trim()
  if (sp) out.systemPrompt = sp
  const sz = String(o.size ?? '').trim()
  if (sz) out.size = sz
  const q = String(o.quality ?? '').trim()
  if (q) out.quality = q
  const ar = String(o.aspect_ratio ?? o.aspectRatio ?? '').trim()
  if (ar) out.aspectRatio = ar
  const ofmt = String(o.output_format ?? o.outputFormat ?? '').trim()
  if (ofmt) out.outputFormat = ofmt
  return out
}

function toServerSettings(s: AiProviderSettings | undefined): Record<string, unknown> {
  if (!s) return {}
  const out: Record<string, unknown> = {}
  if (s.temperature !== null && s.temperature !== undefined) out.temperature = s.temperature
  if (s.maxTokens !== null && s.maxTokens !== undefined) out.max_tokens = s.maxTokens
  if (s.topP !== null && s.topP !== undefined) out.top_p = s.topP
  if (s.timeout !== null && s.timeout !== undefined) out.timeout = s.timeout
  if (s.thinkingEffort) out.thinking_effort = s.thinkingEffort
  if (s.thinkingBudget !== null && s.thinkingBudget !== undefined) out.thinking_budget = s.thinkingBudget
  if (s.systemPrompt?.trim()) out.system_prompt = s.systemPrompt.trim()
  if (s.size?.trim()) out.size = s.size.trim()
  if (s.quality?.trim()) out.quality = s.quality.trim()
  if (s.aspectRatio?.trim()) out.aspect_ratio = s.aspectRatio.trim()
  if (s.outputFormat?.trim()) out.output_format = s.outputFormat.trim()
  return out
}

function fromServerConfig(raw: Record<string, unknown>): AiConfig {
  const arr = Array.isArray(raw.providers) ? raw.providers : []
  const providers: AiProvider[] = arr
    .filter((it): it is Record<string, unknown> => !!it && typeof it === 'object')
    .map((p, idx) => ({
      id: String(p.id || `prov_${idx + 1}`),
      name: String(p.name || `Provider #${idx + 1}`),
      kind: normalizeKind(p.kind),
      preset: String(p.preset ?? ''),
      format: normalizeFormat(p.format),
      baseUrl: String(p.base_url ?? p.baseUrl ?? ''),
      apiKey: String(p.api_key ?? p.apiKey ?? ''),
      models: Array.isArray(p.models) ? p.models.map((m) => String(m)).filter(Boolean) : [],
      availableModels: Array.isArray(p.available_models ?? p.availableModels)
        ? ((p.available_models ?? p.availableModels) as unknown[]).map((m) => String(m)).filter(Boolean)
        : [],
      enabled: p.enabled !== false,
      settings: fromServerSettings(p.settings),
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
      kind: p.kind || 'both',
      preset: p.preset || '',
      format: p.format,
      base_url: p.baseUrl.trim(),
      api_key: p.apiKey.trim(),
      models: p.models.map((m) => m.trim()).filter(Boolean),
      available_models: p.availableModels.map((m) => m.trim()).filter(Boolean),
      enabled: p.enabled,
      settings: toServerSettings(p.settings),
    })),
  }
}

export const aiProviderReady = (p: AiProvider | null | undefined): boolean =>
  !!(p && p.enabled && p.baseUrl.trim() && p.apiKey.trim() && p.models.length > 0)

export interface ConfiguredModelEntry {
  key: string
  providerId: string
  providerName: string
  kind: AiProviderKind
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

export function allConfiguredModels(c: AiConfig, role?: 'llm' | 'image'): ConfiguredModelEntry[] {
  const out: ConfiguredModelEntry[] = []
  for (const p of c.providers) {
    if (!p.enabled || !p.baseUrl.trim() || !p.apiKey.trim()) continue
    const kind = p.kind || 'both'
    if (role === 'llm' && kind === 'image') continue
    if (role === 'image' && kind === 'llm') continue
    for (const m of p.models) {
      const model = m.trim()
      if (!model) continue
      const fmtLabel = AI_FORMAT_META[p.format]?.shortLabel ?? p.format
      out.push({
        key: `${p.id}::${model}`,
        providerId: p.id,
        providerName: p.name || fmtLabel,
        kind,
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
  const allEntries = allConfiguredModels(c)
  if (ref.providerId && ref.model) {
    const hit = allEntries.find((e) => e.providerId === ref.providerId && e.model === ref.model)
    if (hit) return { providerId: hit.providerId, model: hit.model }
  }
  if (role === 'llm') {
    const llmEntries = allConfiguredModels(c, 'llm')
    if (llmEntries.length > 0) {
      return { providerId: llmEntries[0].providerId, model: llmEntries[0].model }
    }
  } else if (role === 'image') {
    const imgEntry = allEntries.find((e) => e.kind === 'image' || e.kind === 'both')
    if (imgEntry) {
      return { providerId: imgEntry.providerId, model: imgEntry.model }
    }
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

/** 测试单个接口连通性并拉取可用模型列表（支持多协议）。 */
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

export const resolveAiMaskOps = (masks: unknown[], strength = AI_STRENGTH_DEFAULT) =>
  post<{ mask_ops: AiMaskOp[] }>('/api/ai/masks/resolve', { masks, strength })

export const autoGrade = (
  mode: 'rule' | 'ai',
  cfg?: AiConfig,
  intent?: string,
  extra?: {
    existingMasks?: unknown[]
    allowMasks?: boolean
    thinkingEffort?: ThinkingEffort
    thinkingBudget?: number | null
  },
) => {
  const active = cfg ? resolveActiveModel(cfg, 'llm') : null
  return post<{
    adjustments: Partial<Adjustments>
    mask_ops?: AiMaskOp[]
    note: string
    model: string
    thinking?: string
  }>(
    '/api/auto', {
      mode,
      config: active ? { provider_id: active.providerId, model: active.model } : undefined,
      intent: intent !== undefined ? intent.trim() : undefined,
      strength: cfg ? cfg.strength : undefined,
      existing_masks: extra?.existingMasks,
      allow_masks: extra?.allowMasks,
      thinking_effort: extra?.thinkingEffort || undefined,
      thinking_budget: extra?.thinkingBudget ?? undefined,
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
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private subscribedTabId = activeClientTabId
  onFrame: ((rid: number, isFull: boolean, jpeg: ArrayBuffer) => void) | null = null
  onEvent: ((ev: ServerEvent) => void) | null = null
  onState: ((connected: boolean) => void) | null = null

  connect(): void {
    this.closed = false
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    if (this.ws) {
      const old = this.ws
      this.ws = null
      old.onclose = null
      old.onerror = null
      try { old.close() } catch { /* 忽略 */ }
    }
    const base = (backendBase || location.origin).replace(/^http/, 'ws')
    const params = new URLSearchParams()
    if (authToken) params.set('token', authToken)
    if (this.subscribedTabId) params.set('tab_id', this.subscribedTabId)
    const qs = params.toString()
    const url = `${base}/ws${qs ? `?${qs}` : ''}`
    const ws = new WebSocket(url)
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onopen = () => {
      this.retry = 0
      this.subscribe(this.subscribedTabId)
      this.onState?.(true)
    }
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
      if (this.ws !== ws) return
      this.ws = null
      this.onState?.(false)
      if (!this.closed && this.retry < 8) {
        const delay = 400 * 2 ** this.retry++
        this.reconnectTimer = setTimeout(() => {
          this.reconnectTimer = null
          this.connect()
        }, delay)
      }
    }
    ws.onerror = () => ws.close()
  }

  subscribe(tabId: string): void {
    this.subscribedTabId = tabId || 'default'
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: 'subscribe', tab_id: this.subscribedTabId }))
    }
  }

  sendRender(rid: number, kind: 'preview' | 'full', adjustments: unknown, edge = 0): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({
        type: 'render', rid, kind, edge, adjustments, tab_id: activeClientTabId,
      }))
    }
  }

  close(): void {
    this.closed = true
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    const ws = this.ws
    this.ws = null
    if (ws) {
      ws.onclose = null
      ws.close()
    }
  }
}
