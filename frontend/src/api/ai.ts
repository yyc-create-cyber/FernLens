/** 多协议 AI 调用接口（统一经由本机服务端读写 api.json 并转发至 OpenAI Chat / OpenAI Responses / Anthropic / Gemini）：
 *  1) aiChat      —— 多模态对话；讨论模式返回文本，参数模式返回 JSON。
 *  2) aiImageEdit —— 原图 + 提示词交给生图/图像编辑模型。
 */
import { authUrl, resolveActiveModel } from './client'
import type { AiConfig, ThinkingEffort } from './client'

export type AiRole = 'system' | 'user' | 'assistant'

export interface AiTextPart {
  type: 'text'
  text: string
}

export interface AiImagePart {
  type: 'image_url'
  image_url: { url: string }
}

export type AiContentPart = AiTextPart | AiImagePart

export interface AiChatMessage {
  role: AiRole
  content: string | AiContentPart[]
}

export interface AiChatOptions {
  providerId?: string
  model?: string
  temperature?: number
  maxTokens?: number
  thinkingEffort?: ThinkingEffort
  thinkingBudget?: number | null
  signal?: AbortSignal
}

export interface AiChatResult {
  text: string
  thinking: string
  model: string
  format: string
  providerId: string
  raw: unknown
}

export interface AiImageOptions {
  providerId?: string
  model?: string
  signal?: AbortSignal
  size?: string
}

export interface AiImageResult {
  blob: Blob
  objectUrl: string
  model: string
  format: string
  raw: unknown
}

async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json()
    const detail = body?.detail ?? body?.error?.message ?? body?.message
    if (typeof detail === 'string' && detail) return detail
    return JSON.stringify(body).slice(0, 400)
  } catch {
    return `${res.status} ${res.statusText}`
  }
}

/** 多模态对话。messages 按统一格式传入，由服务端依据 api.json 中选定接口的协议进行转换。 */
export async function aiChat(
  cfg: AiConfig,
  messages: AiChatMessage[],
  opts: AiChatOptions = {},
): Promise<AiChatResult> {
  const fallback = resolveActiveModel(cfg, 'llm')
  const providerId = opts.providerId || fallback?.providerId || ''
  const model = opts.model || fallback?.model || ''
  if (!providerId || !model) {
    throw new Error('未配置对话模型：请在「AI 接口管理」中添加接口并选择模型')
  }

  const res = await fetch(authUrl('/api/ai/chat'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      messages,
      provider_id: providerId,
      model,
      temperature: opts.temperature ?? 0.7,
      max_tokens: opts.maxTokens ?? 2048,
      thinking_effort: opts.thinkingEffort || '',
      thinking_budget: opts.thinkingBudget ?? null,
    }),
    signal: opts.signal,
  })
  if (!res.ok) throw new Error(await readError(res))

  const raw = (await res.json()) as {
    text?: string
    thinking?: string
    model?: string
    format?: string
    provider_id?: string
  }
  const text = String(raw?.text ?? '')
  if (!text.trim()) throw new Error('AI 没有返回文本内容')
  return {
    text,
    thinking: String(raw?.thinking ?? ''),
    model: raw?.model || model,
    format: raw?.format || '',
    providerId: raw?.provider_id || providerId,
    raw,
  }
}

/** 图像编辑：把原图与提示词发给后端，由选定的 OpenAI 或 Gemini 接口执行。 */
export async function aiImageEdit(
  cfg: AiConfig,
  prompt: string,
  image: Blob,
  opts: AiImageOptions = {},
): Promise<AiImageResult> {
  const fallback = resolveActiveModel(cfg, 'image')
  const providerId = opts.providerId || fallback?.providerId || ''
  const model = opts.model || fallback?.model || ''
  if (!providerId || !model) {
    throw new Error('未配置生图模型：请在「AI 接口管理」中选择默认生图模型')
  }

  const fd = new FormData()
  fd.append('prompt', prompt)
  fd.append('image', image, 'source.jpg')
  fd.append('provider_id', providerId)
  fd.append('model', model)
  if (opts.size) fd.append('size', opts.size)

  const res = await fetch(authUrl('/api/ai/image-edit'), {
    method: 'POST',
    body: fd,
    signal: opts.signal,
  })
  if (!res.ok) throw new Error(await readError(res))

  const blob = await res.blob()
  return {
    blob,
    objectUrl: URL.createObjectURL(blob),
    model: res.headers.get('X-Ai-Model') || model,
    format: res.headers.get('X-Ai-Format') || '',
    raw: null,
  }
}

/** ImageBitmap -> 压缩 JPEG Blob（用于上传/生图）。 */
export async function bitmapToJpegBlob(
  bitmap: ImageBitmap,
  maxEdge = 1280,
  quality = 0.86,
): Promise<Blob> {
  const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height))
  const w = Math.max(1, Math.round(bitmap.width * scale))
  const h = Math.max(1, Math.round(bitmap.height * scale))
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('无法创建图像画布')
  ctx.drawImage(bitmap, 0, 0, w, h)
  return await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob)
      else reject(new Error('图像编码失败'))
    }, 'image/jpeg', quality)
  })
}

/** Blob -> data URL（多模态消息里用）。 */
export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error ?? new Error('读取图像失败'))
    reader.readAsDataURL(blob)
  })
}

/** ImageBitmap -> 压缩 JPEG data URL（对话/参数模式附图）。 */
export async function bitmapToDataUrl(
  bitmap: ImageBitmap,
  maxEdge = 1280,
  quality = 0.86,
): Promise<string> {
  return await blobToDataUrl(await bitmapToJpegBlob(bitmap, maxEdge, quality))
}
