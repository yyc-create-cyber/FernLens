<script setup lang="ts">
/** 统一 AI 对话与调整窗口：清爽现代的对话与调整界面。
 *  - 顶部极简标题与双分页（对话与调整 / AI 生图），对话区留足呼吸空间；
 *  - 底部输入卡片内集成两个紧凑按钮：「模型」与「思考深度」，点击弹出悬浮小窗选择；
 *  - 思考深度小窗内嵌 Codex 样式仪表盘（ThinkingGauge），拉至「最高」呈现从右向左流动的发光粒子动效。 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { NSwitch } from 'naive-ui'
import Icon from '@/components/Icon'
import ThinkingGauge from '@/components/ThinkingGauge.vue'
import { t, tx } from '@/lib/i18n'
import {
  useEditor, applyAdjustmentDict, applyAiMaskOps, summarizeMasksForAi,
  openSidebarSection, aiConfigured, aiImageConfigured, closeAiChat, notifyCommitted,
  openAiSettings, openFiles, autoAI,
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

type WindowTab = 'chat' | 'image'
type ComposerPopover = null | 'model' | 'thinking'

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
const activeTab = computed<WindowTab>({
  get: () => store.aiWindowTab,
  set: (v) => {
    store.aiWindowTab = v
    activePopover.value = null
  },
})

const composerEl = ref<HTMLDivElement | null>(null)
const listEl = ref<HTMLDivElement | null>(null)
const activePopover = ref<ComposerPopover>(null)
const modelSearch = ref('')

const input = ref('')
const sending = ref(false)
const quickGrading = ref(false)
const messages = reactive<Record<WindowTab, UiMessage[]>>({
  chat: [],
  image: [],
})
const histories: Record<WindowTab, AiChatMessage[]> = {
  chat: [],
  image: [],
}
let seq = 0
let controller: AbortController | null = null

const windowTabs = computed<{ key: WindowTab; label: string }[]>(() => [
  { key: 'chat', label: tx('对话与调整', 'Chat & Adjust') },
  { key: 'image', label: tx('AI 生图', 'Generate') },
])

const quickPrompts = computed(() => {
  if (activeTab.value === 'image') {
    return [
      tx('换成日落雪山背景，保留主体', 'Sunset snowy mountains background'),
      tx('增加电影感暖色逆光氛围', 'Add warm cinematic backlight'),
    ]
  }
  return [
    tx('分析这张照片的光影与构图问题', 'Analyze lighting & composition'),
    tx('调出克制的电影感冷暖色调', 'Subtle cinematic warm-cool grade'),
    tx('提亮主体并略微压暗天空', 'Brighten subject and darken sky'),
  ]
})

const activeMessages = computed(() => messages[activeTab.value])
const currentRole = computed<'llm' | 'image'>(() =>
  activeTab.value === 'image' ? 'image' : 'llm',
)
const availableModels = computed(() => allConfiguredModels(store.aiConfig, currentRole.value))
const filteredModels = computed(() => {
  const q = modelSearch.value.trim().toLowerCase()
  if (!q) return availableModels.value
  return availableModels.value.filter(
    (m) => m.model.toLowerCase().includes(q) || m.providerName.toLowerCase().includes(q),
  )
})
const pickedModelKey = reactive<Record<'llm' | 'image', string>>({ llm: '', image: '' })
const chatThinkingEffort = ref<ThinkingEffort>('')
const allowAutoAdjust = ref(true)
const allowMaskControl = ref(true)

const currentModelKey = computed<string>({
  get() {
    const slot = currentRole.value
    const chosen = pickedModelKey[slot]
    if (chosen && availableModels.value.some((m) => m.key === chosen)) return chosen
    const def = resolveActiveModel(store.aiConfig, slot)
    return def ? encodeModelKey(def) : ''
  },
  set(v: string) {
    pickedModelKey[currentRole.value] = v || ''
  },
})

const currentModelShortName = computed(() => {
  const hit = availableModels.value.find((m) => m.key === currentModelKey.value)
  if (hit) return hit.model
  return tx('选择模型', 'Select Model')
})

const thinkingButtonLabel = computed(() => {
  const v = chatThinkingEffort.value
  if (v === 'off') return tx('关闭', 'Off')
  if (v === 'low') return tx('低', 'Low')
  if (v === 'medium') return tx('中', 'Med')
  if (v === 'high') return tx('高', 'High')
  if (v === 'max') return tx('最高', 'Max')
  return tx('自动', 'Auto')
})

function togglePopover(kind: 'model' | 'thinking'): void {
  activePopover.value = activePopover.value === kind ? null : kind
  if (activePopover.value === 'model') modelSearch.value = ''
}

function selectModel(key: string): void {
  currentModelKey.value = key
  activePopover.value = null
}

function openRoleSettings(): void {
  activePopover.value = null
  openAiSettings(activeTab.value === 'image' ? 'add-image' : 'add-llm', 'providers')
}

const configReady = computed(() => {
  if (currentModelKey.value) return true
  return activeTab.value === 'image' ? aiImageConfigured() : aiConfigured()
})
const canSend = computed(() =>
  !!input.value.trim() && !sending.value && store.loaded && configReady.value,
)

const placeholder = computed(() => {
  if (activeTab.value === 'image') {
    return tx('描述想要重绘的画面…', 'Describe the target image edit…')
  }
  return tx('聊构图光影，或直接吩咐调色与蒙版…', 'Ask about the photo or request color & mask edits…')
})

function scrollToBottom(): void {
  const el = listEl.value
  if (el) el.scrollTop = el.scrollHeight
}

function push(kind: WindowTab, msg: Omit<UiMessage, 'id'>): UiMessage {
  const item: UiMessage = { id: ++seq, ...msg }
  messages[kind].push(item)
  void nextTick(scrollToBottom)
  return item
}

function currentBitmap(original = false): ImageBitmap | null {
  if (original && store.originalBmp) return store.originalBmp
  return store.fullFrame?.bmp ?? store.previewFrame?.bmp ?? store.originalBmp
}

function buildUnifiedSystemPrompt(): string {
  if (!allowAutoAdjust.value) {
    return [
      '你是 FernLens 的照片讨论助手。根据随消息附上的当前渲染图和用户文字，',
      '进行专业、具体、可执行的摄影与调色讨论。回答简洁直接，不要客套。',
      '当前用户关闭了自动改参数开关，请只提供文字建议，不要输出调色 JSON。',
    ].join('')
  }
  const current = JSON.stringify({ ...store.adjustments, masks: undefined })
  const maskPromptLines = (allowMaskControl.value && store.mediaType !== 'video')
    ? [
        'masks（可选数组，用于局部修图与控制蒙版，最多 3 个；仅在需要局部区域分离或用户要求控制蒙版时输出）：',
        '- 新建像素级 AI 语义蒙版：{"action":"add","kind":"ai","ai_target":"subject"|"person"|"background"|"sky"|"depth_near"|"depth_far","name":"名称","invert":false,"feather":0,"adj":{局部参数}}',
        '- 新建线性渐变蒙版：{"action":"add","kind":"linear","name":"名称","x1":0..1,"y1":0..1,"x2":0..1,"y2":0..1,"feather":35,"adj":{局部参数}}',
        '- 新建径向椭圆/光晕/暗角蒙版：{"action":"add","kind":"radial","name":"名称","cx":0..1,"cy":0..1,"radius":0.1..0.8,"aspect":0.5..2,"angle":0,"invert":false,"feather":45,"adj":{局部参数}}',
        '- 新建多边形蒙版：{"action":"add","kind":"polygon","name":"名称","points":[[x,y],...],"feather":30,"adj":{局部参数}}',
        '- 修改已有蒙版：{"action":"update","index":已有索引,"enabled":true,"invert":false,"feather":25,"adj":{要改的局部参数}}',
        '- 删除或清空已有蒙版：{"action":"delete","index":已有索引} 或 {"action":"clear"}',
        `当前已有蒙版列表：${JSON.stringify(summarizeMasksForAi())}`,
      ]
    : ['不要输出 masks 字段，仅输出全局 adjustments。']

  return [
    '你是 FernLens 的统一摄影对话与修图助手，同时负责【讨论分析】与【直接调色修图】。',
    '规则如下：',
    '1. 如果用户是在提问、讨论构图/光影/思路，且没有要求你直接修改照片，请直接用简洁专业的自然语言回答，不要输出 JSON。',
    '2. 如果用户要求调整、修图、调色、套风格、改曝光/色彩/蒙版（包括“按刚才说的调一下”），请先用 1~2 句话说明调整思路，然后在回复末尾附带一个 ```json ... ``` 代码块：',
    '   格式：{"note":"一句话总结","adjustments":{...},"masks":[...]}。',
    `adjustments 与蒙版 adj 可用标量字段：${SCALAR_ADJ_FIELDS.join(', ')}；exposure 范围 -5..5，denoise/sharpen/blackwhite 范围 0..100，其余 -100..100（蒙版 adj 不含 blackwhite）。`,
    PARAM_SENSITIVITY,
    'curves: {"master"|"red"|"green"|"blue": [[x,y], ...]}，x/y 取 0..1。',
    'wheels: {"shadows"|"midtones"|"highlights"|"global": {"hue":0..360,"saturation":-100..100,"luminance":-100..100}}。',
    'pickers: [{"hue":0..360,"span":5..180,"hue_shift":-60..60,"saturation":-100..100,"luminance":-100..100}]。',
    ...maskPromptLines,
    '克制优先：只做用户要求且确实需要的调整，常规项 5~20，关键项 25~35，极少超过 40；曝光通常不超过 ±0.5 EV；曲线轻微 S，宁可少一分也不要过度后期。',
    `AI 调整强度当前为 ${store.aiConfig.strength.toFixed(2)}（JSON 中的所有数值会先乘此系数再应用）。`,
    `当前全局参数：${current}`,
  ].join('\n')
}

function userContent(text: string, dataUrl: string): AiContentPart[] {
  const parts: AiContentPart[] = [{ type: 'text', text }]
  if (dataUrl) parts.push({ type: 'image_url', image_url: { url: dataUrl } })
  return parts
}

function tryExtractAdjustmentJson(rawText: string): {
  parsed: Record<string, unknown> | null
  prose: string
} {
  const fenced = rawText.match(/```(?:json)?\s*([\s\S]*?)```/i)
  const candidateStr = fenced ? fenced[1] : rawText
  const start = candidateStr.indexOf('{')
  const end = candidateStr.lastIndexOf('}')
  if (start < 0 || end <= start) return { parsed: null, prose: rawText.trim() }
  try {
    const parsed: unknown = JSON.parse(candidateStr.slice(start, end + 1))
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { parsed: null, prose: rawText.trim() }
    }
    const obj = parsed as Record<string, unknown>
    const adj = (obj.adjustments && typeof obj.adjustments === 'object' && !Array.isArray(obj.adjustments))
      ? obj.adjustments as Record<string, unknown>
      : obj
    const hasFields = SCALAR_ADJ_FIELDS.some((k) => typeof adj[k] === 'number')
      || (!!adj.curves && typeof adj.curves === 'object')
      || (!!adj.wheels && typeof adj.wheels === 'object')
      || Array.isArray(adj.pickers)
      || Array.isArray(obj.masks)
      || Array.isArray(adj.masks)
    if (!hasFields) return { parsed: null, prose: rawText.trim() }
    const prose = fenced ? rawText.replace(fenced[0], '').trim() : ''
    return { parsed: obj, prose }
  } catch {
    return { parsed: null, prose: rawText.trim() }
  }
}

async function runUnifiedChat(text: string): Promise<void> {
  const bitmap = currentBitmap()
  const dataUrl = bitmap ? await bitmapToDataUrl(bitmap, 1280, 0.86) : ''
  const history = histories.chat
  const requestMessages: AiChatMessage[] = [
    { role: 'system', content: buildUnifiedSystemPrompt() },
    ...history,
    { role: 'user', content: userContent(text, dataUrl) },
  ]
  const selectedRef = decodeModelKey(currentModelKey.value)
  const result = await aiChat(store.aiConfig, requestMessages, {
    providerId: selectedRef.providerId || undefined,
    model: selectedRef.model || undefined,
    thinkingEffort: chatThinkingEffort.value || undefined,
    signal: controller?.signal,
    temperature: 0.45,
  })
  history.push({ role: 'user', content: text })
  history.push({ role: 'assistant', content: result.text })
  if (history.length > 24) history.splice(0, history.length - 24)

  if (!allowAutoAdjust.value) {
    push('chat', { role: 'assistant', text: result.text.trim(), thinking: result.thinking || undefined })
    return
  }

  const { parsed, prose } = tryExtractAdjustmentJson(result.text)
  if (!parsed) {
    push('chat', { role: 'assistant', text: result.text.trim(), thinking: result.thinking || undefined })
    return
  }

  const candidate = parsed.adjustments
  const adj = (candidate && typeof candidate === 'object' && !Array.isArray(candidate))
    ? candidate as Record<string, unknown>
    : parsed
  const rawMasks = (allowMaskControl.value && store.mediaType !== 'video')
    ? (Array.isArray(parsed.masks) ? parsed.masks : (Array.isArray(adj.masks) ? adj.masks : []))
    : []

  const hasGlobalFields = SCALAR_ADJ_FIELDS.some((key) => typeof adj[key] === 'number')
    || (!!adj.curves && typeof adj.curves === 'object')
    || (!!adj.wheels && typeof adj.wheels === 'object')
    || Array.isArray(adj.pickers)

  let resolvedMaskOps = [] as Awaited<ReturnType<typeof resolveAiMaskOps>>['mask_ops']
  if (rawMasks.length) {
    const res = await resolveAiMaskOps(rawMasks, store.aiConfig.strength)
    resolvedMaskOps = res.mask_ops || []
  }

  const snapshot = JSON.parse(JSON.stringify(store.adjustments)) as Adjustments
  const scaled = hasGlobalFields ? scaleAiAdjustments(adj, store.aiConfig.strength) : {}
  if (hasGlobalFields) {
    applyAdjustmentDict(scaled, resolvedMaskOps.length === 0)
  }
  const maskLogs = resolvedMaskOps.length ? applyAiMaskOps(resolvedMaskOps, true) : []

  const note = typeof parsed.note === 'string' && parsed.note.trim() ? parsed.note.trim() : ''
  const replyText = prose || note || (maskLogs.length
    ? tx('已应用 AI 蒙版与参数调整', 'Applied AI mask & parameter adjustments')
    : tx('已应用 AI 调色参数', 'Applied AI adjustments'))

  for (const old of messages.chat) old.snapshot = undefined
  const displayJson: Record<string, unknown> = {}
  if (hasGlobalFields) Object.assign(displayJson, scaled)
  if (resolvedMaskOps.length) {
    displayJson.masks = resolvedMaskOps.map((op) => ({
      ...op,
      mask_png: op.mask_png ? `<pixel_mask ${op.mask_w}x${op.mask_h}>` : undefined,
    }))
  }
  push('chat', {
    role: 'assistant',
    text: replyText,
    thinking: result.thinking || undefined,
    maskLogs: maskLogs.length ? maskLogs : undefined,
    json: displayJson,
    snapshot,
  })
  store.status = maskLogs.length ? `${note || replyText} · ${maskLogs.join('，')}` : (note || replyText)
}

async function onQuickAutoAi(): Promise<void> {
  if (!store.loaded || quickGrading.value || sending.value) return
  quickGrading.value = true
  const snapshot = JSON.parse(JSON.stringify(store.adjustments)) as Adjustments
  try {
    await autoAI()
    for (const old of messages.chat) old.snapshot = undefined
    push('chat', {
      role: 'assistant',
      text: store.status || tx('已完成一键 AI 精修', 'Applied One-Click AI Grade'),
      snapshot,
    })
  } catch (err) {
    push('chat', { role: 'system', text: friendlyError(err), error: true })
  } finally {
    quickGrading.value = false
  }
}

function jumpToMaskTab(): void {
  openSidebarSection('mask')
}

async function runImageEdit(prompt: string): Promise<void> {
  const bitmap = currentBitmap(true)
  if (!bitmap) throw new Error(tx('没有可用的原图', 'No source image available'))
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
    text: tx(`已生成 ${name}，正在加入图库…`, `Generated ${name}, adding to library…`),
    imageUrl: result.objectUrl,
  }).id
  const beforeId = store.currentImageId
  await openFiles([file])
  if (store.currentImageId === beforeId) {
    throw new Error(store.status || tx('生成图加入图库失败', 'Failed to add generated image'))
  }
  const live = messages.image.find((m) => m.id === messageId)
  if (live) live.text = tx(`已生成 ${name}，已加入图库`, `Generated ${name} and added to library`)
  store.status = tx(`AI 生图完成：${name}`, `AI image generated: ${name}`)
}

async function send(presetText?: string): Promise<void> {
  const text = (presetText ?? input.value).trim()
  if (!text || sending.value) return
  if (!store.loaded) {
    store.status = tx('请先打开照片', 'Please open a photo first')
    return
  }
  if (!configReady.value) {
    store.status = tx('请先在接口设置中配置端点', 'Please configure an API provider first')
    openRoleSettings()
    return
  }

  activePopover.value = null
  const slot: WindowTab = activeTab.value
  if (presetText === undefined) input.value = ''
  push(slot, { role: 'user', text })
  sending.value = true
  controller = new AbortController()
  try {
    if (slot === 'image') await runImageEdit(text)
    else await runUnifiedChat(text)
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      push(slot, { role: 'system', text: tx('已停止本次请求', 'Request stopped') })
    } else {
      push(slot, { role: 'system', text: friendlyError(err), error: true })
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
    store.maskSubSelected = null
    if (store.editMode === 'mask') store.editMode = null
  }
  msg.snapshot = undefined
  notifyCommitted()
  store.status = tx('已撤销本次 AI 调整与蒙版改动', 'Undid AI adjustments & masks')
}

function clearCurrent(): void {
  const slot = activeTab.value
  for (const msg of messages[slot]) {
    if (msg.imageUrl?.startsWith('blob:')) URL.revokeObjectURL(msg.imageUrl)
  }
  messages[slot].splice(0)
  histories[slot].splice(0)
}

function friendlyError(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err)
  if (/Failed to fetch|NetworkError|Load failed/i.test(text)) {
    return tx('请求失败：网络不可达，或该接口不允许浏览器跨域（CORS）。', 'Request failed: network unreachable or CORS blocked.')
  }
  return text
}

function prettyJson(value: unknown): string {
  return JSON.stringify(value, null, 2)
}

function cycleThinkingShortcut(): void {
  const order: ThinkingEffort[] = ['off', 'low', 'medium', 'high', 'max', '']
  const cur = order.indexOf(chatThinkingEffort.value)
  chatThinkingEffort.value = order[(cur + 1) % order.length]
}

function onDocPointerDown(e: PointerEvent): void {
  if (!activePopover.value) return
  const target = e.target as Node | null
  if (composerEl.value && target && !composerEl.value.contains(target)) {
    activePopover.value = null
  }
}

function onDocKeyDown(e: KeyboardEvent): void {
  if (!store.aiChatOpen) return
  if (e.key === 'Escape' && activePopover.value) {
    e.stopPropagation()
    activePopover.value = null
    return
  }
  if (
    activeTab.value === 'chat'
    && activePopover.value !== 'thinking'
    && (e.ctrlKey || e.metaKey)
    && !e.shiftKey
    && !e.altKey
    && e.key.toLowerCase() === 't'
  ) {
    e.preventDefault()
    cycleThinkingShortcut()
  }
}

watch(activeTab, () => { void nextTick(scrollToBottom) })
watch(() => store.aiChatOpen, (open) => {
  if (open) void nextTick(scrollToBottom)
  else activePopover.value = null
})

onMounted(() => {
  window.addEventListener('pointerdown', onDocPointerDown, true)
  window.addEventListener('keydown', onDocKeyDown, true)
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', onDocPointerDown, true)
  window.removeEventListener('keydown', onDocKeyDown, true)
  for (const list of Object.values(messages)) {
    for (const msg of list) {
      if (msg.imageUrl?.startsWith('blob:')) URL.revokeObjectURL(msg.imageUrl)
    }
  }
})
</script>

<template>
  <div v-if="store.aiChatOpen" class="ai-chat" role="dialog" aria-label="AI Assistant">
    <!-- 顶部极简标题栏 -->
    <header class="ac-head">
      <div class="ac-title">
        <span class="ac-spark"><Icon name="ai" :size="13" /></span>
        <span>{{ tx('AI 助手', 'AI Assistant') }}</span>
      </div>
      <div class="ac-head-actions">
        <button
          v-if="activeTab === 'chat'"
          type="button"
          class="ac-icon-pill"
          :disabled="!store.loaded || quickGrading || sending"
          :title="tx('一键 AI 智能精修', 'One-click AI Auto Grade')"
          @click="onQuickAutoAi"
        >
          <Icon name="auto" :size="12" />
          <span>{{ quickGrading ? '…' : tx('精修', 'Grade') }}</span>
        </button>
        <button
          v-if="activeMessages.length"
          type="button"
          class="ac-icon-btn"
          :title="t('history.clear')"
          @click="clearCurrent"
        >
          <Icon name="trash" :size="12" />
        </button>
        <button type="button" class="ac-icon-btn" :title="t('aiSet.close')" @click="closeAiChat">
          <Icon name="close" :size="13" />
        </button>
      </div>
    </header>

    <!-- 视频素材小字提示 -->
    <div v-if="store.mediaType === 'video'" class="ac-video-note">
      <Icon name="film" :size="11" />
      <span>{{ tx('当前素材为视频，请确认模型支持视频输入', 'Current media is a video. Please confirm your model supports video input.') }}</span>
    </div>

    <!-- 双分页胶囊栏（对话与调整 / AI 生图） -->
    <div class="ac-tab-wrap">
      <div class="ac-tabs">
        <button
          v-for="m in windowTabs"
          :key="m.key"
          type="button"
          class="ac-tab"
          :class="{ on: activeTab === m.key }"
          @click="activeTab = m.key"
        >{{ m.label }}</button>
      </div>
    </div>

    <!-- 对话内容流 -->
    <div ref="listEl" class="ac-list">
      <div v-if="!activeMessages.length" class="ac-empty">
        <div class="ac-empty-orb">
          <Icon name="ai" :size="20" :stroke="1.5" />
        </div>
        <p class="ac-empty-title">
          {{ activeTab === 'image' ? tx('AI 创意重绘', 'AI Image Edit') : tx('需要怎么调整这张照片？', 'How would you like to edit this photo?') }}
        </p>
        <p class="ac-empty-sub">
          {{ activeTab === 'image'
            ? tx('描述目标画面，生成后自动加入图库', 'Describe the target look; results join your library automatically')
            : tx('可直接探讨光影构图，或一句话调整参数与局部蒙版', 'Discuss composition or adjust exposure, colors & masks in one flow') }}
        </p>
        <div v-if="store.loaded" class="ac-prompts">
          <button
            v-for="p in quickPrompts"
            :key="p"
            type="button"
            class="ac-prompt-chip"
            :disabled="sending"
            @click="send(p)"
          >{{ p }}</button>
        </div>
      </div>

      <div
        v-for="m in activeMessages"
        :key="m.id"
        class="ac-row"
        :class="m.role"
      >
        <div class="ac-bubble" :class="{ error: m.error }">
          <details v-if="m.thinking" class="ac-think-trace">
            <summary>{{ tx('思考过程', 'Thinking') }}</summary>
            <div class="ac-think-body">{{ m.thinking }}</div>
          </details>
          <img v-if="m.imageUrl" :src="m.imageUrl" class="ac-image" alt="AI Generated" />
          <div v-if="m.text" class="ac-text">{{ m.text }}</div>
          <div v-if="m.maskLogs?.length" class="ac-mask-logs">
            <span v-for="(lg, idx) in m.maskLogs" :key="idx" class="ac-mask-badge">
              <Icon name="mask" :size="10" /> {{ lg }}
            </span>
          </div>
          <details v-if="m.json" class="ac-json-details">
            <summary>{{ tx('参数详情', 'Parameters') }}</summary>
            <pre class="ac-json">{{ prettyJson(m.json) }}</pre>
          </details>
          <div v-if="m.snapshot || m.maskLogs?.length" class="ac-bubble-actions">
            <button v-if="m.maskLogs?.length" type="button" class="mini" @click="jumpToMaskTab">
              {{ tx('查看蒙版', 'Inspect Masks') }}
            </button>
            <button v-if="m.snapshot" type="button" class="mini" @click="undo(m)">
              {{ tx('撤销调整', 'Undo') }}
            </button>
          </div>
        </div>
      </div>

      <div v-if="sending" class="ac-row assistant">
        <div class="ac-bubble ac-thinking"><span /><span /><span /></div>
      </div>
    </div>

    <!-- 底部输入卡片（左下两个按钮：模型 + 思考深度，点击弹出小窗） -->
    <div ref="composerEl" class="ac-composer-wrap">
      <!-- 悬浮小窗 1：模型选择 -->
      <div v-if="activePopover === 'model'" class="ac-popover model-pop" role="dialog">
        <div class="pop-head">
          <span>{{ activeTab === 'image' ? tx('选择生图模型', 'Select Image Model') : tx('选择语言模型', 'Select Model') }}</span>
          <button type="button" class="pop-link" @click="openRoleSettings">
            <Icon name="settings" :size="11" /> {{ tx('管理接口', 'Manage') }}
          </button>
        </div>
        <input
          v-if="availableModels.length > 5"
          v-model="modelSearch"
          type="text"
          class="pop-search"
          :placeholder="tx('搜索模型…', 'Search models…')"
        />
        <div v-if="filteredModels.length" class="pop-model-list">
          <button
            v-for="item in filteredModels"
            :key="item.key"
            type="button"
            class="pop-model-item"
            :class="{ on: item.key === currentModelKey }"
            @click="selectModel(item.key)"
          >
            <span class="pm-check">{{ item.key === currentModelKey ? '✓' : '' }}</span>
            <span class="pm-info">
              <span class="pm-name">{{ item.model }}</span>
              <span class="pm-prov">{{ item.providerName }}</span>
            </span>
          </button>
        </div>
        <div v-else class="pop-empty">
          <p>{{ tx('尚未配置可用模型', 'No configured models yet') }}</p>
          <button type="button" class="mini" @click="openRoleSettings">
            + {{ activeTab === 'image' ? tx('添加生图接口', 'Add Image API') : tx('添加语言接口', 'Add LLM API') }}
          </button>
        </div>
      </div>

      <!-- 悬浮小窗 2：思考深度（Codex 样式仪表盘 + 从右向左流动粒子） -->
      <div v-if="activePopover === 'thinking' && activeTab === 'chat'" class="ac-popover think-pop" role="dialog">
        <ThinkingGauge
          v-model="chatThinkingEffort"
          :enable-shortcut="true"
        />
        <div class="pop-divider" />
        <div class="pop-toggles">
          <label class="pop-toggle-row">
            <span>{{ tx('允许自动调整参数', 'Auto-apply edits') }}</span>
            <NSwitch v-model:value="allowAutoAdjust" size="small" />
          </label>
          <label class="pop-toggle-row" :class="{ disabled: !allowAutoAdjust || store.mediaType === 'video' }">
            <span>{{ tx('允许控制局部蒙版', 'Control local masks') }}</span>
            <NSwitch
              :value="store.mediaType === 'video' ? false : allowMaskControl"
              :disabled="!allowAutoAdjust || store.mediaType === 'video'"
              size="small"
              @update:value="(v: boolean) => allowMaskControl = v"
            />
          </label>
        </div>
      </div>

      <!-- 输入卡片主体 -->
      <div class="ac-composer">
        <textarea
          v-model="input"
          rows="2"
          :placeholder="placeholder"
          :disabled="sending"
          @keydown.enter.exact.prevent="send()"
        />
        <div class="ac-composer-bar">
          <div class="ac-composer-tools">
            <!-- 按钮 1：调整模型 -->
            <button
              type="button"
              class="ac-pill-btn"
              :class="{ open: activePopover === 'model', warn: !configReady }"
              :title="tx('切换模型', 'Switch Model')"
              @click="togglePopover('model')"
            >
              <Icon name="sliders" :size="12" />
              <span class="ac-pill-text">{{ currentModelShortName }}</span>
              <Icon name="chevron" :size="11" class="ac-pill-chev" />
            </button>

            <!-- 按钮 2：调整思考深度 -->
            <button
              v-if="activeTab === 'chat'"
              type="button"
              class="ac-pill-btn"
              :class="{
                open: activePopover === 'thinking',
                'think-active': chatThinkingEffort && chatThinkingEffort !== 'off',
                'think-max': chatThinkingEffort === 'max',
              }"
              :title="tx('调整思考深度 (Ctrl+T)', 'Adjust Thinking Effort (Ctrl+T)')"
              @click="togglePopover('thinking')"
            >
              <span class="think-dot" />
              <span class="ac-pill-text">{{ thinkingButtonLabel }}</span>
              <Icon name="chevron" :size="11" class="ac-pill-chev" />
            </button>
          </div>

          <div class="ac-composer-send">
            <button v-if="sending" type="button" class="ac-stop-btn" :title="tx('停止', 'Stop')" @click="cancel">
              <span class="stop-sq" />
            </button>
            <button
              v-else
              type="button"
              class="ac-send-btn"
              :disabled="!canSend"
              :title="tx('发送 (Enter)', 'Send (Enter)')"
              @click="send()"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M12 19V5M6 11l6-6 6 6" />
              </svg>
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-chat {
  position: fixed;
  right: 14px;
  top: 72px;
  bottom: 36px;
  z-index: 30;
  width: 396px;
  max-width: calc(100vw - 28px);
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--glass-modal);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-border);
  border-radius: 16px;
  box-shadow: var(--glass-modal-shadow);
  overflow: visible;
}

.ac-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 44px;
  padding: 0 12px 0 14px;
}
.ac-video-note {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 12px 8px;
  padding: 5px 9px;
  border-radius: 7px;
  background: rgba(245, 158, 11, 0.12);
  box-shadow: inset 0 0 0 1px rgba(245, 158, 11, 0.32);
  color: var(--warn);
  font-size: 10.5px;
  line-height: 1.4;
}
.ac-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.ac-spark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 8px;
  background: var(--accent-soft);
  color: var(--accent);
}
.ac-head-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}
.ac-icon-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 9px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.14s var(--ease);
}
.ac-icon-pill:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--line-2);
}
.ac-icon-pill:disabled { opacity: 0.35; cursor: default; }
.ac-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--text-3);
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}
.ac-icon-btn:hover { background: var(--surface-2); color: var(--text); }

.ac-tab-wrap {
  flex: none;
  padding: 0 12px 8px;
  border-bottom: 1px solid var(--line);
}
.ac-tabs {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 2px;
  padding: 3px;
  border-radius: 10px;
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--line);
}
.ac-tab {
  height: 26px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text-3);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s var(--ease);
}
.ac-tab:hover { color: var(--text-2); }
.ac-tab.on {
  background: var(--raise);
  color: var(--text);
  font-weight: 600;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.14);
}

.ac-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 14px 10px;
}
.ac-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 100%;
  padding: 24px 12px;
  text-align: center;
}
.ac-empty-orb {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 14px;
  background: var(--accent-soft);
  color: var(--accent);
  box-shadow: inset 0 0 0 1px var(--accent-line);
  margin-bottom: 12px;
}
.ac-empty-title { margin: 0; font-size: 13.5px; font-weight: 600; color: var(--text); }
.ac-empty-sub {
  margin: 5px 0 0;
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--text-3);
  max-width: 280px;
}
.ac-prompts {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  max-width: 300px;
  margin-top: 18px;
}
.ac-prompt-chip {
  padding: 8px 12px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
  transition: all 0.15s var(--ease);
}
.ac-prompt-chip:hover:not(:disabled) {
  background: var(--surface-2);
  border-color: var(--accent-line);
  color: var(--text);
  transform: translateY(-1px);
}

.ac-row { display: flex; margin-bottom: 10px; }
.ac-row:last-child { margin-bottom: 0; }
.ac-row.user { justify-content: flex-end; }
.ac-row.system { justify-content: center; }
.ac-row.assistant { justify-content: flex-start; }

.ac-bubble {
  max-width: 88%;
  padding: 9px 12px;
  border-radius: 14px;
  background: var(--surface-1);
  border: 1px solid var(--line);
  color: var(--text);
  font-size: 12px;
  line-height: 1.62;
  white-space: pre-wrap;
  word-break: break-word;
}
.ac-row.user .ac-bubble {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--text);
  border-bottom-right-radius: 5px;
}
.ac-row.assistant .ac-bubble { border-bottom-left-radius: 5px; }
.ac-row.system .ac-bubble {
  max-width: 100%;
  padding: 4px 10px;
  background: transparent;
  border: 0;
  color: var(--text-3);
  font-size: 11px;
  text-align: center;
}
.ac-bubble.error { color: var(--danger); }
.ac-text { white-space: pre-wrap; }
.ac-image { display: block; max-width: 100%; margin-bottom: 8px; border-radius: 9px; background: var(--well); }

.ac-think-trace {
  margin-bottom: 7px;
  padding: 6px 9px;
  border-radius: 8px;
  background: var(--well);
  border: 1px solid var(--line);
  font-size: 11px;
  color: var(--text-3);
}
.ac-think-trace summary { cursor: pointer; font-weight: 600; color: var(--text-2); user-select: none; }
.ac-think-body {
  margin-top: 6px;
  max-height: 300px;
  overflow-y: auto;
  white-space: pre-wrap;
  line-height: 1.55;
  color: var(--text-2);
}

.ac-mask-logs { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 7px; }
.ac-mask-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border-radius: 6px;
  font-size: 10px;
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.ac-json-details { margin-top: 7px; font-size: 10.5px; color: var(--text-3); }
.ac-json-details summary { cursor: pointer; user-select: none; font-weight: 500; color: var(--text-2); }
.ac-json {
  max-height: 180px;
  margin: 6px 0 0;
  padding: 7px 8px;
  overflow: auto;
  border-radius: 7px;
  background: var(--well);
  color: var(--text-2);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 10px;
  line-height: 1.55;
  white-space: pre;
}
.ac-bubble-actions { display: flex; gap: 6px; margin-top: 8px; }

.ac-thinking { display: inline-flex; gap: 4px; padding: 11px 14px; }
.ac-thinking span {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--text-3);
  animation: ac-bounce 1s infinite ease-in-out;
}
.ac-thinking span:nth-child(2) { animation-delay: 0.14s; }
.ac-thinking span:nth-child(3) { animation-delay: 0.28s; }
@keyframes ac-bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: 0.45; }
  30% { transform: translateY(-3px); opacity: 1; }
}

/* 底部输入卡片 + 悬浮弹出小窗 */
.ac-composer-wrap {
  position: relative;
  flex: none;
  padding: 8px 12px 12px;
}

.ac-popover {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: calc(100% + 2px);
  z-index: 45;
  padding: 12px 13px;
  border-radius: 14px;
  background: var(--glass-popover);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-border);
  box-shadow: var(--glass-modal-shadow);
  animation: pop-up 0.14s var(--ease);
}
@keyframes pop-up {
  from { opacity: 0; transform: translateY(6px) scale(0.985); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}

.pop-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-2);
}
.pop-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 0;
  background: transparent;
  color: var(--accent);
  font-size: 11px;
  cursor: pointer;
  padding: 2px 4px;
  border-radius: 5px;
}
.pop-link:hover { background: var(--accent-soft); }

.pop-search {
  width: 100%;
  height: 28px;
  padding: 0 9px;
  margin-bottom: 7px;
  border-radius: 8px;
  border: 1px solid var(--line-2);
  background: var(--well);
  color: var(--text);
  font: inherit;
  font-size: 11.5px;
  outline: none;
}
.pop-search:focus { border-color: var(--accent-line); }

.pop-model-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 210px;
  overflow-y: auto;
}
.pop-model-item {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 6px 8px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition: background 0.12s var(--ease);
}
.pop-model-item:hover { background: var(--surface-2); }
.pop-model-item.on { background: var(--accent-soft); }
.pm-check {
  width: 14px;
  flex: none;
  font-size: 11px;
  font-weight: 700;
  color: var(--accent);
  text-align: center;
}
.pm-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.pm-name {
  font-size: 12px;
  font-weight: 500;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pm-prov { font-size: 10px; color: var(--text-3); }
.pop-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px 8px;
  text-align: center;
}
.pop-empty p { margin: 0; font-size: 11.5px; color: var(--text-3); }

.pop-divider { height: 1px; margin: 11px 0 9px; background: var(--line); }
.pop-toggles { display: flex; flex-direction: column; gap: 7px; }
.pop-toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--text-2);
  cursor: pointer;
}
.pop-toggle-row.disabled { opacity: 0.45; }

.ac-composer {
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  background: var(--well);
  border: 1px solid var(--line-2);
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
  transition: border-color 0.16s var(--ease), box-shadow 0.16s var(--ease);
}
.ac-composer:focus-within {
  border-color: var(--accent-line);
  box-shadow: 0 0 0 2px var(--accent-soft);
}
.ac-composer textarea {
  display: block;
  width: 100%;
  resize: none;
  padding: 10px 12px 4px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 12px;
  line-height: 1.55;
}
.ac-composer textarea::placeholder { color: var(--text-3); }

.ac-composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 8px 8px;
}
.ac-composer-tools {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1;
}

.ac-pill-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 27px;
  max-width: 175px;
  padding: 0 9px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.14s var(--ease);
}
.ac-pill-btn:hover,
.ac-pill-btn.open {
  background: var(--surface-2);
  border-color: var(--accent-line);
  color: var(--text);
}
.ac-pill-btn.warn { border-color: rgba(251, 191, 36, 0.45); }
.ac-pill-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ac-pill-chev { opacity: 0.65; flex: none; }

.think-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-3);
  flex: none;
  transition: background 0.18s var(--ease), box-shadow 0.18s var(--ease);
}
.ac-pill-btn.think-active .think-dot {
  background: #16a34a;
  box-shadow: 0 0 6px rgba(22, 163, 74, 0.55);
}
.ac-pill-btn.think-max {
  border-color: rgba(2, 132, 199, 0.5);
  background: linear-gradient(90deg, rgba(16, 185, 129, 0.14), rgba(0, 116, 255, 0.16));
  color: var(--text);
}
.ac-pill-btn.think-max .think-dot {
  background: #0ea5e9;
  box-shadow: 0 0 8px rgba(14, 165, 233, 0.85);
}

.ac-composer-send { flex: none; }
.ac-send-btn,
.ac-stop-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 50%;
  cursor: pointer;
  transition: transform 0.13s var(--ease), opacity 0.13s var(--ease);
}
.ac-send-btn {
  background: var(--solid-bg);
  color: var(--solid-text);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.22);
}
.ac-send-btn:hover:not(:disabled) { transform: scale(1.06); }
.ac-send-btn:disabled { opacity: 0.32; cursor: default; }
.ac-stop-btn { background: var(--surface-2); border: 1px solid var(--line-2); }
.stop-sq { width: 9px; height: 9px; border-radius: 2px; background: var(--text); }
</style>
