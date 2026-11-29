<script setup lang="ts">
/** AI 对话框：三种模式共用一套前端直连接口（不新增后端路由）。
 *  1. 讨论 —— 视觉模型围绕当前画面聊天，不改参数。
 *  2. 参数 —— 视觉模型返回调色 JSON，前端解析后直接应用，可一键撤销。
 *  3. 生图 —— 把原图 + 提示词发给图像编辑模型，结果作为新图片加入图库。
 */
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { NSelect, NSwitch } from 'naive-ui'
import Icon from '@/components/Icon'
import { t, tx } from '@/lib/i18n'
import {
  useEditor, applyAdjustmentDict, applyAiMaskOps, summarizeMasksForAi, setActiveTab,
  aiConfigured, aiImageConfigured, closeAiChat, notifyCommitted,
  openAiSettings, openFiles,
} from '@/stores/editor'
import { aiChat, aiImageEdit, bitmapToDataUrl, bitmapToJpegBlob } from '@/api/ai'
import type { AiChatMessage, AiContentPart } from '@/api/ai'
import {
  allConfiguredModels, decodeModelKey, encodeModelKey, resolveActiveModel, resolveAiMaskOps,
} from '@/api/client'
import type { ThinkingEffort } from '@/api/client'
import { SCALAR_ADJ_FIELDS, scaleAiAdjustments } from '@/api/types'
import { PARAM_SENSITIVITY } from '@/lib/aiPrompt'
import type { Adjustments } from '@/api/types'

type ChatMode = 'chat' | 'adjust' | 'image'

interface UiMessage {
  id: number
  role: 'user' | 'assistant' | 'system'
  text: string
  thinking?: string
  maskLogs?: string[]
  imageUrl?: string
  json?: Record<string, unknown>
  snapshot?: Adjustments
  error?: boolean
}

const store = useEditor()
const mode = ref<ChatMode>('chat')
const input = ref('')
const sending = ref(false)
const listEl = ref<HTMLDivElement | null>(null)
const messages = reactive<Record<ChatMode, UiMessage[]>>({
  chat: [],
  adjust: [],
  image: [],
})
const histories: Record<ChatMode, AiChatMessage[]> = {
  chat: [],
  adjust: [],
  image: [],
}
let seq = 0
let controller: AbortController | null = null

const modes = computed<{ key: ChatMode; label: string }[]>(() => [
  { key: 'chat', label: tx('讨论', 'Discuss') },
  { key: 'adjust', label: tx('参数', 'Adjust') },
  { key: 'image', label: tx('生图', 'Generate') },
])

const activeMessages = computed(() => messages[mode.value])
const currentRole = computed<'llm' | 'image'>(() => (mode.value === 'image' ? 'image' : 'llm'))
const availableModels = computed(() => allConfiguredModels(store.aiConfig, currentRole.value))
const modelSelectOptions = computed(() =>
  availableModels.value.map((m) => ({ label: m.label, value: m.key })),
)
const pickedModelKey = reactive<Record<'llm' | 'image', string>>({ llm: '', image: '' })
const chatThinkingEffort = ref<ThinkingEffort>('')
const allowMaskControl = ref(true)

const thinkingSelectOptions = computed<{ label: string; value: ThinkingEffort }[]>(() => [
  { value: '', label: tx('思考：跟随接口', 'Think: Default') },
  { value: 'off', label: tx('思考：关闭', 'Think: Off') },
  { value: 'low', label: tx('思考：轻度', 'Think: Low') },
  { value: 'medium', label: tx('思考：中度', 'Think: Med') },
  { value: 'high', label: tx('思考：深度', 'Think: High') },
  { value: 'max', label: tx('思考：极致', 'Think: Max') },
])

const currentModelKey = computed<string>({
  get() {
    const slot = currentRole.value
    const chosen = pickedModelKey[slot]
    if (chosen && availableModels.value.some((m) => m.key === chosen)) return chosen
    const def = resolveActiveModel(store.aiConfig, slot)
    return def ? encodeModelKey(def) : ''
  },
  set(v: string) {
    const slot = currentRole.value
    pickedModelKey[slot] = v || ''
  },
})

function openRoleSettings(): void {
  openAiSettings(mode.value === 'image' ? 'add-image' : 'add-llm')
}

/** 1 讨论 / 2 参数 走对话模型，3 生图 走图生图模型（均支持在面板内直接切换任意接口/模型）。 */
const configReady = computed(() => {
  if (currentModelKey.value) return true
  return mode.value === 'image' ? aiImageConfigured() : aiConfigured()
})
const canSend = computed(() =>
  !!input.value.trim() && !sending.value && store.loaded && configReady.value)

const modeDesc = computed(() => {
  if (mode.value === 'chat') return '围绕当前画面讨论构图、光影与调色思路，不会改动参数。'
  if (mode.value === 'adjust') {
    return allowMaskControl.value
      ? '描述想要的效果，AI 可同时调整全局参数与创建/编辑局部蒙版（天空/人物/主体/渐变/光晕），支持一键撤销。'
      : '描述想要的效果，AI 返回全局调色 JSON 并直接应用，可一键撤销。'
  }
  return '把原图发给生图模型，按描述重绘，并作为新图片加入图库。'
})

const placeholder = computed(() => {
  if (mode.value === 'chat') return '例如：这张照片的光影问题在哪？怎么调更有氛围？'
  if (mode.value === 'adjust') return '例如：压暗天空偏青蓝，把人物主体提亮加一点暖色与清晰度'
  return '例如：把背景换成雪山日落，保留人物和构图'
})

const emptyText = computed(() => {
  if (mode.value === 'chat') return '问点什么，比如「这张照片的问题在哪」'
  if (mode.value === 'adjust') return '描述想要的效果，AI 会直接改参数'
  return '描述要改成的画面，AI 会重绘原图并加入图库'
})

const hint = computed(() => {
  if (!configReady.value) {
    return mode.value === 'image' ? '未配置图生图端点' : '未配置对话模型端点'
  }
  return 'Enter 发送 · Shift+Enter 换行'
})

function scrollToBottom(): void {
  const el = listEl.value
  if (el) el.scrollTop = el.scrollHeight
}

function push(kind: ChatMode, msg: Omit<UiMessage, 'id'>): UiMessage {
  const item: UiMessage = { id: ++seq, ...msg }
  messages[kind].push(item)
  void nextTick(scrollToBottom)
  return item
}

function currentBitmap(original = false): ImageBitmap | null {
  if (original && store.originalBmp) return store.originalBmp
  return store.fullFrame?.bmp ?? store.previewFrame?.bmp ?? store.originalBmp
}

function systemPrompt(kind: 'chat' | 'adjust'): string {
  if (kind === 'chat') {
    return [
      '你是 FernLens 的照片讨论助手。根据随消息附上的当前渲染图和用户文字，',
      '进行专业、具体、可执行的摄影与调色讨论。回答中文，简洁直接，不要客套。',
      '用户问怎么调时，给出明确的方向和参数建议；不要输出 JSON，不要改图片。',
    ].join('')
  }
  const current = JSON.stringify({ ...store.adjustments, masks: undefined })
  const maskPromptLines = allowMaskControl.value
    ? [
        'masks（可选数组，用于局部修图与控制蒙版，最多 3 个；仅在需要局部区域分离或用户要求控制蒙版时输出）：',
        '- 新建像素级 AI 语义蒙版：{"action":"add","kind":"ai","ai_target":"subject"|"person"|"background"|"sky"|"depth_near"|"depth_far","name":"名称","invert":false,"feather":0,"adj":{局部参数}}',
        '- 新建线性渐变蒙版：{"action":"add","kind":"linear","name":"名称","x1":0..1,"y1":0..1,"x2":0..1,"y2":0..1,"feather":35,"adj":{局部参数}}（起点权重1→终点权重0）',
        '- 新建径向椭圆/光晕/暗角蒙版：{"action":"add","kind":"radial","name":"名称","cx":0..1,"cy":0..1,"radius":0.1..0.8,"aspect":0.5..2,"angle":0,"invert":false,"feather":45,"adj":{局部参数}}',
        '- 新建多边形蒙版：{"action":"add","kind":"polygon","name":"名称","points":[[x,y],...],"feather":30,"adj":{局部参数}}',
        '- 修改已有蒙版：{"action":"update","index":已有索引,"enabled":true,"invert":false,"feather":25,"adj":{要改的局部参数}}',
        '- 删除或清空已有蒙版：{"action":"delete","index":已有索引} 或 {"action":"clear"}',
        `当前已有蒙版列表：${JSON.stringify(summarizeMasksForAi())}`,
      ]
    : ['不要输出 masks 字段，仅输出全局 adjustments。']

  return [
    '你是 FernLens 的调色与蒙版修图助手。根据图片和用户要求，输出一个严格的 JSON 对象。',
    '格式：{"note":"一句话说明","adjustments":{...},"masks":[...]}。只输出 JSON，不要 markdown，不要解释。',
    `adjustments 与蒙版 adj 可用标量字段：${SCALAR_ADJ_FIELDS.join(', ')}；exposure 范围 -5..5，denoise/sharpen/blackwhite 范围 0..100，其余 -100..100（蒙版 adj 不含 blackwhite）。`,
    PARAM_SENSITIVITY,
    'curves: {"master"|"red"|"green"|"blue": [[x,y], ...]}，x/y 取 0..1。',
    'wheels: {"shadows"|"midtones"|"highlights"|"global": {"hue":0..360,"saturation":-100..100,"luminance":-100..100}}。',
    'pickers: [{"hue":0..360,"span":5..180,"hue_shift":-60..60,"saturation":-100..100,"luminance":-100..100}]。',
    ...maskPromptLines,
    '克制优先：只做用户要求且确实需要的调整，常规项 5~20，确有问题的关键项 25~35，极少超过 40；',
    '曝光通常不超过 ±0.5 EV；曲线用轻微 S（中点位移 ≤0.12），不要四个通道全给强曲线；',
    '颜色分级只做点睛（单轮 saturation/luminance 多在 5~20）；同一影调区间不要叠加三种以上手段；',
    '没有要求就留 0，宁可少一分也不要过度后期。',
    `AI 调整强度当前为 ${store.aiConfig.strength.toFixed(2)}（你返回的所有数值会先乘这个系数再应用）。`,
    `当前全局参数：${current}`,
  ].join('\n')
}

function userContent(text: string, dataUrl: string): AiContentPart[] {
  const parts: AiContentPart[] = [{ type: 'text', text }]
  if (dataUrl) parts.push({ type: 'image_url', image_url: { url: dataUrl } })
  return parts
}

async function runChat(kind: 'chat' | 'adjust', text: string): Promise<void> {
  const bitmap = currentBitmap()
  const dataUrl = bitmap ? await bitmapToDataUrl(bitmap, 1280, 0.86) : ''
  const history = histories[kind]
  const requestMessages: AiChatMessage[] = [
    { role: 'system', content: systemPrompt(kind) },
    ...history,
    { role: 'user', content: userContent(text, dataUrl) },
  ]
  const selectedRef = decodeModelKey(currentModelKey.value)
  const result = await aiChat(store.aiConfig, requestMessages, {
    providerId: selectedRef.providerId || undefined,
    model: selectedRef.model || undefined,
    thinkingEffort: chatThinkingEffort.value || undefined,
    signal: controller?.signal,
    temperature: kind === 'adjust' ? 0.2 : 0.7,
  })
  history.push({ role: 'user', content: text })
  history.push({ role: 'assistant', content: result.text })
  if (history.length > 24) history.splice(0, history.length - 24)

  if (kind === 'chat') {
    push('chat', { role: 'assistant', text: result.text.trim(), thinking: result.thinking || undefined })
    return
  }
  await applyJson(result.text, result.thinking)
}

function extractJson(text: string): Record<string, unknown> {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/i)
  const body = fenced ? fenced[1] : text
  const start = body.indexOf('{')
  const end = body.lastIndexOf('}')
  if (start < 0 || end <= start) throw new Error('没有找到 JSON')
  const parsed: unknown = JSON.parse(body.slice(start, end + 1))
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('JSON 不是对象')
  }
  return parsed as Record<string, unknown>
}

async function applyJson(rawText: string, thinking?: string): Promise<void> {
  let parsed: Record<string, unknown>
  try {
    parsed = extractJson(rawText)
  } catch {
    push('adjust', { role: 'assistant', text: rawText.trim(), thinking: thinking || undefined, error: true })
    throw new Error('AI 返回的不是合法 JSON，未应用任何调整')
  }

  const candidate = parsed.adjustments
  const adj = (candidate && typeof candidate === 'object' && !Array.isArray(candidate))
    ? candidate as Record<string, unknown>
    : parsed
  const rawMasks = allowMaskControl.value
    ? (Array.isArray(parsed.masks) ? parsed.masks : (Array.isArray(adj.masks) ? adj.masks : []))
    : []

  const hasGlobalFields = SCALAR_ADJ_FIELDS.some((key) => typeof adj[key] === 'number')
    || (!!adj.curves && typeof adj.curves === 'object')
    || (!!adj.wheels && typeof adj.wheels === 'object')
    || Array.isArray(adj.pickers)

  if (!hasGlobalFields && !rawMasks.length) {
    throw new Error('AI 返回的 JSON 没有可应用的全局参数或蒙版指令')
  }

  // 先解析蒙版（若包含 AI 语义目标，由后端调用本地像素级分割或回退几何蒙版）
  let resolvedMaskOps = [] as Awaited<ReturnType<typeof resolveAiMaskOps>>['mask_ops']
  if (rawMasks.length) {
    const res = await resolveAiMaskOps(rawMasks, store.aiConfig.strength)
    resolvedMaskOps = res.mask_ops || []
  }

  // 快照完整状态（含已有蒙版），确保一键撤销同时恢复全局参数与蒙版列表
  const snapshot = JSON.parse(JSON.stringify(store.adjustments)) as Adjustments
  const scaled = hasGlobalFields ? scaleAiAdjustments(adj, store.aiConfig.strength) : {}
  if (hasGlobalFields) {
    applyAdjustmentDict(scaled, resolvedMaskOps.length === 0)
  }
  const maskLogs = resolvedMaskOps.length ? applyAiMaskOps(resolvedMaskOps, true) : []

  const note = typeof parsed.note === 'string' && parsed.note.trim()
    ? parsed.note.trim()
    : (maskLogs.length ? '已应用 AI 蒙版与参数调整' : '已应用 AI 参数')
  // 只保留最近一次 AI 调整的撤销入口，避免旧快照覆盖后续修改。
  for (const old of messages.adjust) old.snapshot = undefined
  const displayJson: Record<string, unknown> = {}
  if (hasGlobalFields) Object.assign(displayJson, scaled)
  if (resolvedMaskOps.length) {
    displayJson.masks = resolvedMaskOps.map((op) => ({
      ...op,
      mask_png: op.mask_png ? `<pixel_mask ${op.mask_w}x${op.mask_h}>` : undefined,
    }))
  }
  push('adjust', {
    role: 'assistant',
    text: note,
    thinking: thinking || undefined,
    maskLogs: maskLogs.length ? maskLogs : undefined,
    json: displayJson,
    snapshot,
  })
  store.status = maskLogs.length ? `${note} · ${maskLogs.join('，')}` : note
}

function jumpToMaskTab(): void {
  setActiveTab('mask')
}

async function runImageEdit(prompt: string): Promise<void> {
  const bitmap = currentBitmap(true)
  if (!bitmap) throw new Error('没有可用的原图')
  const source = await bitmapToJpegBlob(bitmap, 1536, 0.92)
  const selectedRef = decodeModelKey(currentModelKey.value)
  const result = await aiImageEdit(store.aiConfig, prompt, source, {
    providerId: selectedRef.providerId || undefined,
    model: selectedRef.model || undefined,
    signal: controller?.signal,
  })
  const ext = result.blob.type.includes('jpeg') ? 'jpg'
    : result.blob.type.includes('webp') ? 'webp' : 'png'
  const stamp = new Date().toISOString().replace(/[:T]/g, '-').slice(0, 19)
  const name = `AI-${stamp}.${ext}`
  const file = new File([result.blob], name, { type: result.blob.type || 'image/png' })
  const messageId = push('image', {
    role: 'assistant',
    text: `已生成 ${name}，正在加入图库…`,
    imageUrl: result.objectUrl,
  }).id
  const beforeId = store.currentImageId
  await openFiles([file])
  if (store.currentImageId === beforeId) {
    throw new Error(store.status || '生成图加入图库失败')
  }
  const live = messages.image.find((m) => m.id === messageId)
  if (live) live.text = `已生成 ${name}，已加入图库`
  store.status = `AI 生图完成：${name}`
}

async function send(): Promise<void> {
  const text = input.value.trim()
  if (!text || sending.value) return
  if (!store.loaded) {
    store.status = '请先打开照片'
    return
  }
  if (!configReady.value) {
    store.status = '请先在接口设置中配置端点'
    openRoleSettings()
    return
  }

  const kind = mode.value
  input.value = ''
  push(kind, { role: 'user', text })
  sending.value = true
  controller = new AbortController()
  try {
    if (kind === 'image') await runImageEdit(text)
    else await runChat(kind, text)
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      push(kind, { role: 'system', text: '已停止本次请求' })
    } else {
      push(kind, { role: 'system', text: friendlyError(err), error: true })
    }
  } finally {
    sending.value = false
    controller = null
    await nextTick()
    scrollToBottom()
  }
}

function cancel(): void {
  controller?.abort()
}

function undo(msg: UiMessage): void {
  if (!msg.snapshot) return
  store.adjustments = msg.snapshot
  if (store.maskSelected !== null && store.maskSelected >= store.adjustments.masks.length) {
    store.maskSelected = null
    if (store.editMode === 'mask') store.editMode = null
  }
  msg.snapshot = undefined
  notifyCommitted()
  store.status = '已撤销本次 AI 调整与蒙版改动'
}

function clearMode(): void {
  const kind = mode.value
  for (const msg of messages[kind]) {
    if (msg.imageUrl?.startsWith('blob:')) URL.revokeObjectURL(msg.imageUrl)
  }
  messages[kind].splice(0)
  histories[kind].splice(0)
}

function friendlyError(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err)
  if (/Failed to fetch|NetworkError|Load failed/i.test(text)) {
    return '请求失败：网络不可达，或该接口不允许浏览器跨域（CORS）。'
  }
  return text
}

function prettyJson(value: unknown): string {
  return JSON.stringify(value, null, 2)
}

watch(mode, () => { void nextTick(scrollToBottom) })
watch(() => store.aiChatOpen, (open) => {
  if (open) void nextTick(scrollToBottom)
})
onBeforeUnmount(() => {
  for (const list of Object.values(messages)) {
    for (const msg of list) {
      if (msg.imageUrl?.startsWith('blob:')) URL.revokeObjectURL(msg.imageUrl)
    }
  }
})
</script>

<template>
  <div v-show="store.aiChatOpen" class="ai-chat">
    <header class="ac-head">
      <div class="ac-title"><Icon name="chat" :size="14" /> {{ t('aiChat.title') }}</div>
      <div class="ac-actions">
        <button class="mini" :title="t('history.clear')" @click="clearMode">{{ t('history.clear') }}</button>
        <button class="mini square" :title="t('aiSet.close')" @click="closeAiChat">
          <Icon name="close" :size="13" />
        </button>
      </div>
    </header>

    <div class="ac-modes">
      <button
        v-for="m in modes"
        :key="m.key"
        class="ac-mode"
        :class="{ on: mode === m.key }"
        @click="mode = m.key"
      >{{ m.label }}</button>
    </div>

    <div class="ac-model-bar">
      <NSelect
        v-model:value="currentModelKey"
        :options="modelSelectOptions"
        size="tiny"
        filterable
        :placeholder="tx('未配置模型，点击右侧管理', 'No model — click Settings')"
      />
      <NSelect
        v-if="mode !== 'image'"
        v-model:value="chatThinkingEffort"
        :options="thinkingSelectOptions"
        size="tiny"
        class="ac-think-select"
      />
      <button class="mini square" :title="t('app.aiSettings')" @click="openAiSettings('hub')">
        <Icon name="settings" :size="12" />
      </button>
    </div>

    <div v-if="mode === 'adjust'" class="ac-sub-opts">
      <label class="ac-mask-toggle">
        <Icon name="mask" :size="12" />
        <span>{{ tx('允许 AI 控制局部蒙版（天空/人物/主体/渐变/光晕）', 'Allow AI Mask Control') }}</span>
        <NSwitch v-model:value="allowMaskControl" size="small" />
      </label>
    </div>

    <p class="ac-desc">{{ modeDesc }}</p>

    <div ref="listEl" class="ac-list">
      <div v-if="!activeMessages.length" class="ac-empty">
        <Icon name="ai" :size="24" :stroke="1.3" />
        <p>{{ emptyText }}</p>
      </div>

      <div
        v-for="m in activeMessages"
        :key="m.id"
        class="ac-row"
        :class="m.role"
      >
        <div class="ac-bubble" :class="{ error: m.error }">
          <details v-if="m.thinking" class="ac-think-trace">
            <summary>{{ tx('查看思考过程', 'Thinking Trace') }}</summary>
            <div class="ac-think-body">{{ m.thinking }}</div>
          </details>
          <img v-if="m.imageUrl" :src="m.imageUrl" class="ac-image" alt="AI 生成图" />
          <div v-if="m.text" class="ac-text">{{ m.text }}</div>
          <div v-if="m.maskLogs?.length" class="ac-mask-logs">
            <span v-for="(lg, idx) in m.maskLogs" :key="idx" class="ac-mask-badge">
              <Icon name="mask" :size="10" /> {{ lg }}
            </span>
          </div>
          <pre v-if="m.json" class="ac-json">{{ prettyJson(m.json) }}</pre>
          <div v-if="m.snapshot || m.maskLogs?.length" class="ac-actions">
            <button v-if="m.maskLogs?.length" class="mini" @click="jumpToMaskTab">
              {{ tx('查看蒙版', 'Inspect Masks') }}
            </button>
            <button v-if="m.snapshot" class="mini" @click="undo(m)">
              {{ tx('撤销本次调整', 'Undo') }}
            </button>
          </div>
        </div>
      </div>

      <div v-if="sending" class="ac-row assistant">
        <div class="ac-bubble ac-thinking"><span /><span /><span /></div>
      </div>
    </div>

    <div class="ac-input">
      <textarea
        v-model="input"
        rows="2"
        :placeholder="placeholder"
        :disabled="sending"
        @keydown.enter.exact.prevent="send"
      />
      <div class="ac-foot">
        <span class="ac-hint">{{ hint }}</span>
        <button v-if="!configReady" class="mini" @click="openRoleSettings">
          {{ mode === 'image' ? tx('添加生图接口', 'Add Image API') : tx('添加语言接口', 'Add LLM API') }}
        </button>
        <button v-if="sending" class="mini" @click="cancel">{{ tx('停止', 'Stop') }}</button>
        <button class="btn solid" :disabled="!canSend" @click="send">{{ tx('发送', 'Send') }}</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-chat {
  position: fixed;
  right: 12px;
  top: 56px;
  bottom: 34px;
  z-index: 25;
  width: 400px;
  max-width: calc(100vw - 24px);
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--glass-modal);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-border);
  border-radius: var(--r-3);
  box-shadow: var(--glass-modal-shadow);
  overflow: hidden;
}

.ac-head {
  flex: none;
  display: flex;
  align-items: center;
  height: 42px;
  padding: 0 12px;
  border-bottom: 1px solid var(--line);
}
.ac-title {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.3px;
  color: var(--text);
}
.ac-actions { display: flex; align-items: center; gap: 5px; }

.ac-modes {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 8px 12px 0;
}
.ac-mode {
  flex: 1;
  height: 26px;
  border: 0;
  border-radius: var(--r-1);
  background: transparent;
  color: var(--text-3);
  font-size: 11.5px;
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}
.ac-mode:hover { color: var(--text-2); background: var(--surface-1); }
.ac-mode.on {
  background: var(--accent-soft);
  color: var(--accent-text);
  box-shadow: inset 0 0 0 1px var(--accent-line);
}

.ac-desc {
  flex: none;
  margin: 6px 12px 6px;
  font-size: 10.5px;
  line-height: 1.55;
  color: var(--text-3);
}
.ac-model-bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 7px 12px 0;
}
.ac-model-bar :deep(.n-select) {
  flex: 1;
  min-width: 0;
}
.ac-model-bar :deep(.ac-think-select) {
  flex: 0 0 112px;
}
.ac-sub-opts {
  flex: none;
  padding: 6px 12px 0;
}
.ac-mask-toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border-radius: 7px;
  background: var(--surface-1);
  border: 1px solid var(--line);
  font-size: 10.5px;
  color: var(--text-2);
  cursor: pointer;
}
.ac-mask-toggle span {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ac-think-trace {
  margin-bottom: 6px;
  padding: 5px 7px;
  border-radius: 6px;
  background: var(--surface-1);
  border: 1px solid var(--line);
  font-size: 10.5px;
  color: var(--text-3);
}
.ac-think-trace summary {
  cursor: pointer;
  font-weight: 600;
  color: var(--text-2);
  user-select: none;
}
.ac-think-body {
  margin-top: 5px;
  max-height: 150px;
  overflow-y: auto;
  white-space: pre-wrap;
  line-height: 1.5;
}
.ac-mask-logs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}
.ac-mask-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border-radius: 5px;
  font-size: 10px;
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}

.ac-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 12px 10px;
}
.ac-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 38px 12px;
  color: var(--text-3);
  text-align: center;
}
.ac-empty p { margin: 0; font-size: 11px; line-height: 1.6; }

.ac-row { display: flex; margin-top: 8px; }
.ac-row.user { justify-content: flex-end; }
.ac-row.system { justify-content: center; }
.ac-row.assistant { justify-content: flex-start; }
.ac-bubble {
  max-width: 88%;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--panel-2);
  color: var(--text);
  font-size: 11.5px;
  line-height: 1.68;
  white-space: pre-wrap;
  word-break: break-word;
}
.ac-row.user .ac-bubble {
  background: var(--accent-soft);
  color: var(--accent-text);
  box-shadow: inset 0 0 0 1px var(--accent-line);
}
.ac-row.system .ac-bubble {
  max-width: 100%;
  padding: 4px 8px;
  background: transparent;
  color: var(--text-3);
  font-size: 10.5px;
  text-align: center;
}
.ac-bubble.error { color: var(--danger); }
.ac-text { white-space: pre-wrap; }
.ac-image {
  display: block;
  max-width: 100%;
  margin-bottom: 7px;
  border-radius: var(--r-1);
  background: var(--well);
}
.ac-json {
  max-height: 180px;
  margin: 7px 0 0;
  padding: 7px 8px;
  overflow: auto;
  border-radius: var(--r-1);
  background: var(--well);
  color: var(--text-2);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 10px;
  line-height: 1.55;
  white-space: pre;
}
.ac-actions { display: flex; gap: 5px; margin-top: 7px; }

.ac-thinking { display: inline-flex; gap: 4px; padding: 10px 12px; }
.ac-thinking span {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--text-3);
  animation: ac-bounce 1s infinite ease-in-out;
}
.ac-thinking span:nth-child(2) { animation-delay: 0.12s; }
.ac-thinking span:nth-child(3) { animation-delay: 0.24s; }
@keyframes ac-bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: 0.5; }
  30% { transform: translateY(-3px); opacity: 1; }
}

.ac-input {
  flex: none;
  padding: 9px 10px 10px;
  border-top: 1px solid var(--line);
  background: var(--surface-1);
}
.ac-input textarea {
  display: block;
  width: 100%;
  resize: none;
  padding: 8px 9px;
  border: 1px solid var(--line);
  border-radius: var(--r-2);
  outline: none;
  background: var(--well);
  color: var(--text);
  font: inherit;
  font-size: 11.5px;
  line-height: 1.55;
}
.ac-input textarea::placeholder { color: var(--text-3); }
.ac-input textarea:focus { border-color: var(--accent-line); }
.ac-foot {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 7px;
}
.ac-hint {
  flex: 1;
  font-size: 10px;
  color: var(--text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
