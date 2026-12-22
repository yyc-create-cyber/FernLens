<script setup lang="ts">
/** 独立 AI 接口配置面板（读写程序目录 api.json）：
 *  - 顶部双 Tab：1) 接口配置面板（主视图） 2) 调色偏好与本地模型引擎；
 *  - 接口配置总览提供「添加语言模型接口」与「添加生图模型接口」两个清晰入口，并分组展示已配置接口；
 *  - 点击进入接口配置页：预制常用接口（只需填写 API Key）+ 自定义接口 +
 *    「填写 URL」「选择接口格式」「填写 API Key」「拉取/选择模型」「模型设置」五块完整流程。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { NButton, NInput, NInputNumber, NModal, NSelect, NSlider, NSwitch } from 'naive-ui'
import { useEditor, saveAiConfig, refreshLocalAI, initAiConfig } from '@/stores/editor'
import { isEn, t, tx } from '@/lib/i18n'
import Icon from '@/components/Icon'
import {
  AI_FORMAT_META,
  AI_STRENGTH_MAX,
  AI_STRENGTH_MIN,
  allConfiguredModels,
  cloneAiConfig,
  cloneAiProvider,
  decodeModelKey,
  emptyAiConfig,
  encodeModelKey,
  testAiProvider,
  downloadLocalModels,
  localModelsProgress,
} from '@/api/client'
import type { AiApiFormat, AiConfig, AiProvider, ThinkingEffort } from '@/api/client'
import {
  createProviderFromPreset,
  findPreset,
  presetsForKind,
} from '@/lib/aiPresets'
import type { AiPreset } from '@/lib/aiPresets'

const store = useEditor()

// ---- 顶层 Tab 与视图状态 ----
const mainTab = ref<'providers' | 'prefs'>('providers')
const view = ref<'hub' | 'editor'>('hub')

// ---- 配置草稿与持久化 ----
const draft = ref<AiConfig>(emptyAiConfig())
const saving = ref(false)
const saveErr = ref('')
const saveNotice = ref('')

// ---- 编辑器状态（添加 / 编辑单个接口）----
const editorKind = ref<'llm' | 'image'>('llm')
const editingId = ref<string | null>(null) // null = 新增，string = 编辑已有接口
const editingProvider = ref<AiProvider | null>(null)
const showPresetPicker = ref(true)
const setAsDefaultOnSave = ref(true)
const testing = ref(false)
const testOk = ref<boolean | null>(null)
const testMessage = ref('')
const manualModelInput = ref('')
const modelFilter = ref('')

// 模型设置辅助：是否启用自定义 Temperature / Top-P
const customTempEnabled = computed({
  get: () => editingProvider.value?.settings.temperature !== undefined && editingProvider.value?.settings.temperature !== null,
  set: (on: boolean) => {
    if (!editingProvider.value) return
    editingProvider.value.settings.temperature = on ? 0.4 : null
  },
})

const customTopPEnabled = computed({
  get: () => editingProvider.value?.settings.topP !== undefined && editingProvider.value?.settings.topP !== null,
  set: (on: boolean) => {
    if (!editingProvider.value) return
    editingProvider.value.settings.topP = on ? 0.9 : null
  },
})

const FORMAT_OPTIONS_LLM: { label: string; value: AiApiFormat }[] = [
  { value: 'openai-chat', label: 'OpenAI Chat (/chat/completions)' },
  { value: 'openai-responses', label: 'OpenAI Responses (/responses)' },
  { value: 'anthropic', label: 'Anthropic (/v1/messages)' },
  { value: 'gemini', label: 'Google Gemini (generateContent)' },
]

const FORMAT_OPTIONS_IMAGE: { label: string; value: AiApiFormat }[] = [
  { value: 'openai-image', label: 'OpenAI Images (/images/edits)' },
  { value: 'gemini', label: 'Google Gemini (generateContent)' },
  { value: 'volcengine-image', label: '字节跳动火山方舟 (/images/generations)' },
  { value: 'dashscope-image', label: '通义千问 / 万相 (DashScope)' },
  { value: 'openai-chat', label: 'OpenAI Chat 多模态 / OpenRouter (/chat/completions)' },
  { value: 'anthropic', label: 'Anthropic (/v1/messages · 兼容中转)' },
]

const currentFormatOptions = computed(() =>
  editorKind.value === 'image' ? FORMAT_OPTIONS_IMAGE : FORMAT_OPTIONS_LLM,
)

const IMAGE_SIZE_OPTIONS = computed(() => [
  { label: tx('自动（模型默认）', 'Auto (Model Default)'), value: '' },
  { label: tx('自适应原图 (adaptive · 火山方舟)', 'Adaptive (Volcengine)'), value: 'adaptive' },
  { label: '1024 × 1024 (1:1)', value: '1024x1024' },
  { label: '1536 × 1024 (3:2)', value: '1536x1024' },
  { label: '1024 × 1536 (2:3)', value: '1024x1536' },
  { label: '2048 × 2048 (2K)', value: '2048x2048' },
  { label: '2K', value: '2K' },
])

const IMAGE_ASPECT_OPTIONS = computed(() => [
  { label: tx('跟随原图 / 自动', 'Auto / Match Source'), value: '' },
  { label: '1:1', value: '1:1' },
  { label: '3:2', value: '3:2' },
  { label: '2:3', value: '2:3' },
  { label: '4:3', value: '4:3' },
  { label: '3:4', value: '3:4' },
  { label: '16:9', value: '16:9' },
  { label: '9:16', value: '9:16' },
])

const IMAGE_QUALITY_OPTIONS = computed(() => [
  { label: tx('自动', 'Auto'), value: '' },
  { label: tx('标准 (standard / medium)', 'Medium / Standard'), value: 'medium' },
  { label: tx('高画质 (high)', 'High'), value: 'high' },
  { label: tx('快速 (low)', 'Low / Fast'), value: 'low' },
  { label: 'HD (DALL·E)', value: 'hd' },
])

const IMAGE_OUTPUT_FMT_OPTIONS = computed(() => [
  { label: tx('自动', 'Auto'), value: '' },
  { label: 'PNG', value: 'png' },
  { label: 'JPEG', value: 'jpeg' },
  { label: 'WebP', value: 'webp' },
])

const MAX_TOKENS_QUICK = [1024, 2048, 4096, 8192]
const THINKING_BUDGET_QUICK = [1024, 4096, 8192, 16384, 24576]

const THINKING_STEPS: { value: ThinkingEffort; zh: string; en: string }[] = [
  { value: '', zh: '自动', en: 'Auto' },
  { value: 'off', zh: '关闭', en: 'Off' },
  { value: 'low', zh: '低', en: 'Low' },
  { value: 'medium', zh: '中', en: 'Med' },
  { value: 'high', zh: '高', en: 'High' },
  { value: 'max', zh: '最高', en: 'Max' },
]

function thinkingStepIndex(val: ThinkingEffort | undefined): number {
  const v = val ?? ''
  const idx = THINKING_STEPS.findIndex((s) => s.value === v)
  return idx >= 0 ? idx : 0
}

function thinkingStepLabel(val: ThinkingEffort | undefined): string {
  const item = THINKING_STEPS[thinkingStepIndex(val)]
  return tx(item.zh, item.en)
}

// ---- 本地引擎 ----
const local = computed(() => store.localAI)
const localReady = computed(() => !!local.value?.ready)
const downloading = ref(false)
const dlCurrent = ref('')
const dlPercent = ref(0)
const dlError = ref('')
let pollTimer: ReturnType<typeof setInterval> | null = null

function stopPoll(): void {
  if (pollTimer !== null) { clearInterval(pollTimer); pollTimer = null }
}

async function pollProgress(): Promise<void> {
  try {
    const p = await localModelsProgress()
    if (p.total > 0) dlPercent.value = Math.round(p.received / p.total * 100)
    dlCurrent.value = p.current
    dlError.value = p.error
    if (!p.running) {
      stopPoll()
      downloading.value = false
      await refreshLocalAI()
    }
  } catch { /* 轮询失败静默重试 */ }
}

async function onDownload(): Promise<void> {
  if (downloading.value) return
  try {
    await downloadLocalModels()
    downloading.value = true
    dlError.value = ''
    pollTimer = setInterval(() => void pollProgress(), 1000)
  } catch (err) {
    dlError.value = err instanceof Error ? err.message : String(err)
  }
}

watch(() => store.aiSettingsOpen, async (open) => {
  if (open) {
    saveErr.value = ''
    saveNotice.value = ''
    mainTab.value = store.aiSettingsTab || 'providers'
    await initAiConfig()
    draft.value = cloneAiConfig(store.aiConfig)
    if (store.aiSettingsMode === 'add-llm') {
      mainTab.value = 'providers'
      openAddProvider('llm')
    } else if (store.aiSettingsMode === 'add-image') {
      mainTab.value = 'providers'
      openAddProvider('image')
    } else {
      view.value = 'hub'
      editingProvider.value = null
      editingId.value = null
    }
    store.aiSettingsMode = 'hub'
    void refreshLocalAI()
  } else {
    stopPoll()
    downloading.value = false
  }
})

onBeforeUnmount(() => stopPoll())

// ---- 分组列表与默认模型选择 ----
const llmProviders = computed(() =>
  draft.value.providers.filter((p) => p.kind !== 'image'),
)
const imageProviders = computed(() =>
  draft.value.providers.filter((p) => p.kind === 'image' || p.kind === 'both'),
)

const llmModelOptions = computed(() =>
  allConfiguredModels(draft.value, 'llm').map((m) => ({ label: m.label, value: m.key })),
)
const imageModelOptions = computed(() =>
  allConfiguredModels(draft.value, 'image').map((m) => ({ label: m.label, value: m.key })),
)

const activeLlmKey = computed({
  get: () => encodeModelKey(draft.value.activeLlm),
  set: (v: string | null) => {
    draft.value.activeLlm = v ? decodeModelKey(v) : { providerId: '', model: '' }
    void persistDraft(tx('已更新默认语言模型', 'Updated default LLM'))
  },
})

const activeImageKey = computed({
  get: () => encodeModelKey(draft.value.activeImage),
  set: (v: string | null) => {
    draft.value.activeImage = v ? decodeModelKey(v) : { providerId: '', model: '' }
    void persistDraft(tx('已更新默认生图模型', 'Updated default Image model'))
  },
})

// ---- 当前编辑接口对应的预设信息 ----
const currentPresets = computed(() => presetsForKind(editorKind.value))
const activePreset = computed<AiPreset | undefined>(() =>
  findPreset(editingProvider.value?.preset),
)

function presetName(preset: AiPreset): string {
  return isEn.value ? preset.nameEn : preset.name
}
function presetDesc(preset: AiPreset): string {
  return isEn.value ? preset.descEn : preset.desc
}

function providerStatus(p: AiProvider): { ok: boolean; text: string; tone: 'ok' | 'warn' | 'off' } {
  if (!p.enabled) return { ok: false, text: tx('已禁用', 'Disabled'), tone: 'off' }
  if (!p.baseUrl.trim()) return { ok: false, text: tx('待填 URL', 'No URL'), tone: 'warn' }
  if (!p.apiKey.trim()) return { ok: false, text: tx('待填 Key', 'Need Key'), tone: 'warn' }
  if (!p.models.length) return { ok: false, text: tx('待选模型', 'No Model'), tone: 'warn' }
  return { ok: true, text: tx('已就绪', 'Ready'), tone: 'ok' }
}

function providerBadge(p: AiProvider): { label: string; color: string } {
  const pre = findPreset(p.preset)
  if (pre) return { label: pre.badge, color: pre.color }
  if (p.format === 'anthropic') return { label: 'CL', color: '#d97706' }
  if (p.format === 'gemini') return { label: 'GM', color: '#2563eb' }
  if (p.format === 'volcengine-image') return { label: 'BD', color: '#0ea5e9' }
  if (p.format === 'dashscope-image') return { label: 'QW', color: '#6366f1' }
  return { label: 'AI', color: '#10a37f' }
}

function isProviderActiveDefault(p: AiProvider, role: 'llm' | 'image'): boolean {
  const ref = role === 'image' ? draft.value.activeImage : draft.value.activeLlm
  return !!ref.providerId && ref.providerId === p.id
}

// ---- 导航：进入新增 / 编辑 / 返回总览 ----
function resetTestState(): void {
  testing.value = false
  testOk.value = null
  testMessage.value = ''
  manualModelInput.value = ''
  modelFilter.value = ''
  saveErr.value = ''
}

function openAddProvider(kind: 'llm' | 'image'): void {
  editorKind.value = kind
  editingId.value = null
  const presets = presetsForKind(kind)
  const existingCount = draft.value.providers.filter((p) =>
    kind === 'image' ? p.kind === 'image' : p.kind !== 'image',
  ).length
  editingProvider.value = createProviderFromPreset(presets[0], existingCount + 1)
  showPresetPicker.value = true
  setAsDefaultOnSave.value = kind === 'image'
    ? !draft.value.activeImage.providerId
    : !draft.value.activeLlm.providerId
  resetTestState()
  view.value = 'editor'
}

function openEditProvider(p: AiProvider, preferredKind?: 'llm' | 'image'): void {
  const k: 'llm' | 'image' = preferredKind
    ? preferredKind
    : (p.kind === 'image' ? 'image' : 'llm')
  editorKind.value = k
  editingId.value = p.id
  editingProvider.value = cloneAiProvider(p)
  showPresetPicker.value = false
  setAsDefaultOnSave.value = isProviderActiveDefault(p, k)
  resetTestState()
  view.value = 'editor'
}

function backToHub(): void {
  view.value = 'hub'
  editingProvider.value = null
  editingId.value = null
  resetTestState()
}

function applyPreset(preset: AiPreset): void {
  if (!editingProvider.value) return
  const curKey = editingProvider.value.apiKey
  const curId = editingProvider.value.id
  const curEnabled = editingProvider.value.enabled
  const existingCount = draft.value.providers.length + 1
  const fresh = createProviderFromPreset(preset, existingCount)
  fresh.id = curId
  fresh.apiKey = curKey
  fresh.enabled = curEnabled
  editingProvider.value = fresh
  resetTestState()
}

function onFormatChange(nextFmt: AiApiFormat): void {
  const p = editingProvider.value
  if (!p) return
  const prevDefault = AI_FORMAT_META[p.format]?.defaultUrl
  p.format = nextFmt
  if (!p.baseUrl.trim() || p.baseUrl.trim() === prevDefault) {
    p.baseUrl = AI_FORMAT_META[nextFmt].defaultUrl
  }
  p.availableModels = []
  testOk.value = null
  testMessage.value = ''
}

function resetPresetUrl(): void {
  if (!editingProvider.value || !activePreset.value?.baseUrl) return
  editingProvider.value.baseUrl = activePreset.value.baseUrl
  testOk.value = null
  testMessage.value = ''
}

// ---- 模型拉取与选择 ----
async function onTestAndFetch(): Promise<void> {
  const p = editingProvider.value
  if (!p || testing.value) return
  if (!p.baseUrl.trim() || !p.apiKey.trim()) {
    testOk.value = false
    testMessage.value = tx('请先填写 URL 与 API Key', 'Please enter URL and API Key first')
    return
  }
  testing.value = true
  testOk.value = null
  testMessage.value = tx('正在测试连接并拉取模型列表…', 'Testing connection & fetching models…')
  try {
    const r = await testAiProvider(p)
    if (editingProvider.value !== p) return
    p.availableModels = r.models
    testOk.value = true
    testMessage.value = r.models.length
      ? tx(`连接成功，拉取到 ${r.models.length} 个模型，可在下方勾选`, `Connected: ${r.models.length} models fetched`)
      : tx('连接成功，但接口未返回模型列表，可直接勾选推荐模型或手动输入', 'Connected, no models returned; pick recommended or add manually')
  } catch (err) {
    if (editingProvider.value !== p) return
    testOk.value = false
    testMessage.value = err instanceof Error ? err.message : String(err)
  } finally {
    if (editingProvider.value === p) testing.value = false
  }
}

function toggleModel(model: string): void {
  const p = editingProvider.value
  if (!p) return
  const idx = p.models.indexOf(model)
  if (idx >= 0) {
    p.models.splice(idx, 1)
  } else {
    p.models.push(model)
  }
}

function makePrimaryModel(model: string): void {
  const p = editingProvider.value
  if (!p) return
  const idx = p.models.indexOf(model)
  if (idx > 0) {
    p.models.splice(idx, 1)
    p.models.unshift(model)
  } else if (idx < 0) {
    p.models.unshift(model)
  }
}

function addManualModels(): void {
  const p = editingProvider.value
  if (!p) return
  const raw = manualModelInput.value.trim()
  if (!raw) return
  const parts = raw.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean)
  for (const m of parts) {
    if (!p.models.includes(m)) p.models.push(m)
  }
  manualModelInput.value = ''
}

const filteredAvailableModels = computed(() => {
  const p = editingProvider.value
  if (!p) return []
  const q = modelFilter.value.trim().toLowerCase()
  if (!q) return p.availableModels
  return p.availableModels.filter((m) => m.toLowerCase().includes(q))
})

function selectAllFiltered(): void {
  const p = editingProvider.value
  if (!p) return
  for (const m of filteredAvailableModels.value) {
    if (!p.models.includes(m)) p.models.push(m)
  }
}

function clearSelectedModels(): void {
  if (!editingProvider.value) return
  editingProvider.value.models = []
}

// ---- 持久化操作 ----
async function persistDraft(notice?: string): Promise<boolean> {
  if (saving.value) return false
  saving.value = true
  saveErr.value = ''
  try {
    await saveAiConfig(draft.value)
    draft.value = cloneAiConfig(store.aiConfig)
    if (notice) {
      saveNotice.value = notice
      store.status = notice
    }
    return true
  } catch (err) {
    saveErr.value = err instanceof Error ? err.message : String(err)
    return false
  } finally {
    saving.value = false
  }
}

async function onSaveProvider(): Promise<void> {
  const p = editingProvider.value
  if (!p) return
  if (!p.baseUrl.trim()) {
    saveErr.value = tx('请填写接口 URL', 'Please enter the API Base URL')
    return
  }
  if (!p.models.length) {
    saveErr.value = tx('请至少选择或输入一个模型 ID', 'Please select or enter at least one model ID')
    return
  }

  const next = cloneAiProvider(p)
  next.name = next.name.trim() || (activePreset.value ? presetName(activePreset.value) : AI_FORMAT_META[next.format].shortLabel)
  next.baseUrl = next.baseUrl.trim()
  next.apiKey = next.apiKey.trim()
  if (editingId.value === null) {
    next.kind = editorKind.value
    draft.value.providers.push(next)
  } else {
    const idx = draft.value.providers.findIndex((item) => item.id === editingId.value)
    if (idx >= 0) draft.value.providers.splice(idx, 1, next)
    else draft.value.providers.push(next)
  }

  const primaryModel = next.models[0]
  if (setAsDefaultOnSave.value && primaryModel) {
    if (editorKind.value === 'image') {
      draft.value.activeImage = { providerId: next.id, model: primaryModel }
    } else {
      draft.value.activeLlm = { providerId: next.id, model: primaryModel }
    }
  } else {
    // 若当前默认模型指向该接口但模型已被移除，自动修正
    if (draft.value.activeLlm.providerId === next.id && !next.models.includes(draft.value.activeLlm.model)) {
      draft.value.activeLlm = primaryModel ? { providerId: next.id, model: primaryModel } : { providerId: '', model: '' }
    }
    if (draft.value.activeImage.providerId === next.id && !next.models.includes(draft.value.activeImage.model)) {
      draft.value.activeImage = primaryModel ? { providerId: next.id, model: primaryModel } : { providerId: '', model: '' }
    }
  }

  const ok = await persistDraft(
    tx(`已保存接口「${next.name}」到 api.json`, `Saved provider "${next.name}" to api.json`),
  )
  if (ok) {
    backToHub()
  }
}

async function onToggleEnabled(p: AiProvider, val: boolean): Promise<void> {
  p.enabled = val
  await persistDraft(val ? tx(`已启用「${p.name}」`, `Enabled "${p.name}"`) : tx(`已禁用「${p.name}」`, `Disabled "${p.name}"`))
}

async function onDeleteProvider(p: AiProvider): Promise<void> {
  const idx = draft.value.providers.findIndex((x) => x.id === p.id)
  if (idx < 0) return
  draft.value.providers.splice(idx, 1)
  if (draft.value.activeLlm.providerId === p.id) {
    draft.value.activeLlm = { providerId: '', model: '' }
  }
  if (draft.value.activeImage.providerId === p.id) {
    draft.value.activeImage = { providerId: '', model: '' }
  }
  await persistDraft(tx(`已删除接口「${p.name}」`, `Deleted provider "${p.name}"`))
}

async function onSavePrefs(): Promise<void> {
  await persistDraft(tx('AI 调色偏好已保存到 api.json', 'AI grading preferences saved'))
}
</script>

<template>
  <NModal :show="store.aiSettingsOpen" @update:show="(v: boolean) => store.aiSettingsOpen = v">
    <div class="api-panel glass-modal-surface" role="dialog" aria-modal="true">
      <!-- 顶栏 -->
      <header class="panel-head">
        <div class="head-left">
          <div class="head-title-row">
            <Icon name="settings" :size="16" />
            <h3>{{ tx('接口配置面板', 'API Provider Settings') }}</h3>
            <span class="file-pill">api.json</span>
          </div>
          <p class="head-desc">
            {{ tx(
              '独立管理语言模型与生图模型接口，内置常用官方接口预设，填入 API Key 即可使用，配置自动保存至程序目录 api.json。',
              'Manage Language and Image Generation providers separately. Pick a built-in preset and enter your API Key — saved to api.json.'
            ) }}
          </p>
        </div>
        <button type="button" class="mini square" :title="t('aiSet.close')" @click="store.aiSettingsOpen = false">
          <Icon name="close" :size="13" />
        </button>
      </header>

      <!-- 顶层导航 Tab -->
      <nav class="panel-tabs">
        <button
          type="button"
          class="ptab"
          :class="{ on: mainTab === 'providers' }"
          @click="mainTab = 'providers'"
        >
          <Icon name="sliders" :size="13" />
          <span>{{ tx('接口配置', 'API Providers') }}</span>
          <span class="tab-count">{{ draft.providers.length }}</span>
        </button>
        <button
          type="button"
          class="ptab"
          :class="{ on: mainTab === 'prefs' }"
          @click="mainTab = 'prefs'"
        >
          <Icon name="ai" :size="13" />
          <span>{{ tx('调色偏好与本地引擎', 'Grading & Local Engine') }}</span>
        </button>
      </nav>

      <!-- ================= TAB 1: 接口配置面板 ================= -->
      <div v-if="mainTab === 'providers'" class="panel-body">
        <!-- 视图 A: 总览（双入口 + 默认模型 + 分组列表） -->
        <template v-if="view === 'hub'">
          <!-- 两个清晰的添加入口 -->
          <section class="add-entry-grid">
            <button type="button" class="entry-card llm" @click="openAddProvider('llm')">
              <div class="entry-icon llm">
                <Icon name="chat" :size="18" />
              </div>
              <div class="entry-main">
                <div class="entry-title-row">
                  <span class="entry-title">{{ tx('添加语言模型接口', 'Add Language Model API') }}</span>
                  <span class="entry-cta">+ {{ tx('添加', 'Add') }}</span>
                </div>
                <p class="entry-desc">
                  {{ tx('用于 AI 智能调色、多模态照片讨论与参数生成', 'For AI Grading, multimodal chat & adjustment generation') }}
                </p>
                <div class="entry-tags">
                  <span>OpenAI</span>
                  <span>Anthropic</span>
                  <span>Gemini</span>
                  <span>DeepSeek</span>
                  <span>OpenRouter</span>
                  <span>{{ tx('自定义', 'Custom') }}</span>
                </div>
              </div>
            </button>

            <button type="button" class="entry-card image" @click="openAddProvider('image')">
              <div class="entry-icon image">
                <Icon name="image" :size="18" />
              </div>
              <div class="entry-main">
                <div class="entry-title-row">
                  <span class="entry-title">{{ tx('添加生图模型接口', 'Add Image Model API') }}</span>
                  <span class="entry-cta">+ {{ tx('添加', 'Add') }}</span>
                </div>
                <p class="entry-desc">
                  {{ tx('用于 AI 图生图、局部重绘与创意画面生成', 'For AI image editing, restyling & generation') }}
                </p>
                <div class="entry-tags">
                  <span>OpenAI</span>
                  <span>Anthropic</span>
                  <span>Gemini</span>
                  <span>{{ tx('字节跳动', 'ByteDance') }}</span>
                  <span>{{ tx('通义千问', 'Qwen') }}</span>
                  <span>{{ tx('自定义', 'Custom') }}</span>
                </div>
              </div>
            </button>
          </section>

          <!-- 当前默认工作模型 -->
          <section class="glass-card active-bar">
            <div class="active-bar-head">
              <span class="sec-title">{{ tx('当前默认工作模型', 'Active Default Models') }}</span>
              <span v-if="saveNotice" class="save-ok">{{ saveNotice }}</span>
            </div>
            <div class="defaults-grid">
              <label class="field-col">
                <span class="f-label-top">{{ tx('默认语言模型（AI 调色 / 讨论）', 'Default LLM (Grading / Chat)') }}</span>
                <NSelect
                  v-model:value="activeLlmKey"
                  :options="llmModelOptions"
                  filterable
                  clearable
                  size="small"
                  :placeholder="llmModelOptions.length ? tx('选择默认语言模型', 'Select default LLM') : tx('请先点击上方添加语言模型接口', 'Add an LLM provider above')"
                />
              </label>
              <label class="field-col">
                <span class="f-label-top">{{ tx('默认生图模型（图生图 / 重绘）', 'Default Image Model') }}</span>
                <NSelect
                  v-model:value="activeImageKey"
                  :options="imageModelOptions"
                  filterable
                  clearable
                  size="small"
                  :placeholder="imageModelOptions.length ? tx('选择默认生图模型', 'Select default Image model') : tx('请先点击上方添加生图模型接口', 'Add an Image provider above')"
                />
              </label>
            </div>
          </section>

          <!-- 已配置：语言模型接口列表 -->
          <section class="group-section">
            <div class="group-head">
              <span class="sec-title">
                <Icon name="chat" :size="13" />
                {{ tx('语言模型接口', 'Language Model Providers') }}
                <span class="count-pill">{{ llmProviders.length }}</span>
              </span>
              <button type="button" class="mini" @click="openAddProvider('llm')">
                + {{ tx('新增语言接口', 'Add LLM') }}
              </button>
            </div>

            <div v-if="!llmProviders.length" class="empty-box glass-card">
              <span>{{ tx('尚未配置语言模型接口。点击上方「添加语言模型接口」，选择 OpenAI / Anthropic / Gemini / DeepSeek / OpenRouter 等预制接口并填入 Key 即可。', 'No LLM providers configured yet. Click "Add Language Model API" above to get started.') }}</span>
            </div>

            <div v-else class="provider-list">
              <div
                v-for="p in llmProviders"
                :key="p.id"
                class="prov-card glass-card"
                :class="{ disabled: !p.enabled }"
                @click="openEditProvider(p, 'llm')"
              >
                <span class="brand-dot" :style="{ background: providerBadge(p).color }">
                  {{ providerBadge(p).label }}
                </span>
                <div class="prov-info">
                  <div class="prov-top">
                    <span class="prov-name">{{ p.name }}</span>
                    <span class="fmt-pill">{{ AI_FORMAT_META[p.format]?.shortLabel ?? p.format }}</span>
                    <span v-if="p.settings?.thinkingEffort" class="fmt-pill">
                      {{ tx(`思考:${p.settings.thinkingEffort}`, `Think:${p.settings.thinkingEffort}`) }}
                    </span>
                    <span v-if="isProviderActiveDefault(p, 'llm')" class="def-pill">
                      {{ tx('默认', 'Default') }}
                    </span>
                    <span class="state-pill" :class="providerStatus(p).tone">
                      {{ providerStatus(p).text }}
                    </span>
                  </div>
                  <div class="prov-sub">
                    <span class="prov-url" :title="p.baseUrl">{{ p.baseUrl || tx('未填写 URL', 'No URL') }}</span>
                    <span class="sep-dot">·</span>
                    <span class="prov-models">
                      {{ p.models.length ? p.models.slice(0, 3).join(', ') + (p.models.length > 3 ? ` +${p.models.length - 3}` : '') : tx('未选择模型', 'No models') }}
                    </span>
                  </div>
                </div>
                <div class="prov-actions" @click.stop>
                  <NSwitch :value="p.enabled" size="small" @update:value="(v: boolean) => onToggleEnabled(p, v)" />
                  <button type="button" class="mini" @click="openEditProvider(p, 'llm')">
                    <Icon name="edit" :size="11" /> {{ tx('配置', 'Edit') }}
                  </button>
                  <button type="button" class="mini square danger" :title="tx('删除接口', 'Delete')" @click="onDeleteProvider(p)">
                    <Icon name="trash" :size="12" />
                  </button>
                </div>
              </div>
            </div>
          </section>

          <!-- 已配置：生图模型接口列表 -->
          <section class="group-section">
            <div class="group-head">
              <span class="sec-title">
                <Icon name="image" :size="13" />
                {{ tx('生图模型接口', 'Image Model Providers') }}
                <span class="count-pill">{{ imageProviders.length }}</span>
              </span>
              <button type="button" class="mini" @click="openAddProvider('image')">
                + {{ tx('新增生图接口', 'Add Image') }}
              </button>
            </div>

            <div v-if="!imageProviders.length" class="empty-box glass-card">
              <span>{{ tx('尚未配置生图模型接口。点击上方「添加生图模型接口」，选择 OpenAI / Google Gemini / Anthropic / 字节跳动 / 通义千问等预制接口并填入 Key 即可。', 'No Image providers configured yet. Click "Add Image Model API" above to get started.') }}</span>
            </div>

            <div v-else class="provider-list">
              <div
                v-for="p in imageProviders"
                :key="'img-' + p.id"
                class="prov-card glass-card"
                :class="{ disabled: !p.enabled }"
                @click="openEditProvider(p, 'image')"
              >
                <span class="brand-dot" :style="{ background: providerBadge(p).color }">
                  {{ providerBadge(p).label }}
                </span>
                <div class="prov-info">
                  <div class="prov-top">
                    <span class="prov-name">{{ p.name }}</span>
                    <span class="fmt-pill">{{ AI_FORMAT_META[p.format]?.shortLabel ?? p.format }}</span>
                    <span v-if="isProviderActiveDefault(p, 'image')" class="def-pill img">
                      {{ tx('默认生图', 'Default Img') }}
                    </span>
                    <span class="state-pill" :class="providerStatus(p).tone">
                      {{ providerStatus(p).text }}
                    </span>
                  </div>
                  <div class="prov-sub">
                    <span class="prov-url" :title="p.baseUrl">{{ p.baseUrl || tx('未填写 URL', 'No URL') }}</span>
                    <span class="sep-dot">·</span>
                    <span class="prov-models">
                      {{ p.models.length ? p.models.slice(0, 3).join(', ') + (p.models.length > 3 ? ` +${p.models.length - 3}` : '') : tx('未选择模型', 'No models') }}
                    </span>
                  </div>
                </div>
                <div class="prov-actions" @click.stop>
                  <NSwitch :value="p.enabled" size="small" @update:value="(v: boolean) => onToggleEnabled(p, v)" />
                  <button type="button" class="mini" @click="openEditProvider(p, 'image')">
                    <Icon name="edit" :size="11" /> {{ tx('配置', 'Edit') }}
                  </button>
                  <button type="button" class="mini square danger" :title="tx('删除接口', 'Delete')" @click="onDeleteProvider(p)">
                    <Icon name="trash" :size="12" />
                  </button>
                </div>
              </div>
            </div>
          </section>
        </template>

        <!-- 视图 B: 添加 / 配置单个接口面板 -->
        <template v-else-if="editingProvider">
          <div class="editor-head">
            <button type="button" class="back-btn" @click="backToHub">
              <Icon name="arrowLeft" :size="13" />
              <span>{{ tx('返回接口列表', 'Back to Providers') }}</span>
            </button>
            <div class="editor-title-wrap">
              <span class="role-badge" :class="editorKind">
                {{ editorKind === 'image' ? tx('生图模型接口', 'Image API') : tx('语言模型接口', 'LLM API') }}
              </span>
              <span class="editor-title">
                {{ editingId ? tx(`配置接口 · ${editingProvider.name}`, `Edit · ${editingProvider.name}`) : (editorKind === 'image' ? tx('添加生图模型接口', 'Add Image Model API') : tx('添加语言模型接口', 'Add Language Model API')) }}
              </span>
            </div>
            <button
              v-if="editingId"
              type="button"
              class="mini"
              @click="showPresetPicker = !showPresetPicker"
            >
              {{ showPresetPicker ? tx('收起预设', 'Hide Presets') : tx('切换预制接口', 'Switch Preset') }}
            </button>
          </div>

          <!-- 0. 预制接口 / 自定义接口快速选择 -->
          <section v-if="showPresetPicker" class="glass-card form-card">
            <div class="step-head">
              <span class="step-title">{{ tx('选择预制接口或自定义接口', 'Choose a Built-in Preset or Custom') }}</span>
              <span class="step-sub">{{ tx('预制接口已填好地址、协议与推荐模型，只需输入 API Key', 'Presets pre-fill URL, format & models — just paste your API Key') }}</span>
            </div>
            <div class="preset-grid">
              <button
                v-for="pre in currentPresets"
                :key="pre.id"
                type="button"
                class="preset-pill"
                :class="{ active: editingProvider.preset === pre.id, custom: pre.isCustom }"
                :title="presetDesc(pre)"
                @click="applyPreset(pre)"
              >
                <span class="pre-dot" :style="{ background: pre.color }">{{ pre.badge }}</span>
                <span class="pre-name">{{ presetName(pre) }}</span>
              </button>
            </div>
            <div v-if="activePreset" class="preset-callout" :class="{ warn: !!activePreset.note }">
              <span v-if="!activePreset.isCustom">
                {{ tx(
                  `已选择「${activePreset.name}」预设：${activePreset.desc}。您只需在下方填写自己的 API Key 即可保存使用。`,
                  `Preset "${activePreset.nameEn}": ${activePreset.descEn}. Just enter your API Key below.`
                ) }}
              </span>
              <span v-else>
                {{ tx(
                  '自定义接口模式：请依次填写接口 URL、选择协议格式、填入 API Key 并拉取或输入模型 ID。',
                  'Custom provider mode: enter Base URL, pick protocol format, enter API Key, and fetch or add models.'
                ) }}
              </span>
              <p v-if="activePreset.note" class="preset-note">
                {{ isEn ? activePreset.noteEn : activePreset.note }}
              </p>
            </div>
          </section>

          <!-- 1. 填写 URL & 选择接口格式 -->
          <section class="glass-card form-card">
            <div class="step-head">
              <span class="step-num">1</span>
              <span class="step-title">{{ tx('填写 URL 与选择接口格式', 'Base URL & API Format') }}</span>
            </div>

            <div class="row-2">
              <label class="field-col">
                <span class="f-label-top">{{ tx('接口名称', 'Display Name') }}</span>
                <NInput
                  v-model:value="editingProvider.name"
                  size="small"
                  :placeholder="tx('例如：OpenAI 官方 / 主力中转', 'Provider name')"
                />
              </label>

              <label class="field-col">
                <span class="f-label-top">{{ tx('选择接口格式', 'API Format') }}</span>
                <NSelect
                  :value="editingProvider.format"
                  :options="currentFormatOptions"
                  size="small"
                  @update:value="onFormatChange"
                />
              </label>
            </div>

            <label class="field-col mt-8">
              <div class="label-row">
                <span class="f-label-top">{{ tx('接口 URL (Base URL)', 'Base URL') }}</span>
                <button
                  v-if="activePreset?.baseUrl && editingProvider.baseUrl !== activePreset.baseUrl"
                  type="button"
                  class="link-btn"
                  @click="resetPresetUrl"
                >
                  {{ tx('恢复预设地址', 'Reset Preset URL') }}
                </button>
              </div>
              <NInput
                v-model:value="editingProvider.baseUrl"
                size="small"
                :placeholder="activePreset?.urlPlaceholder || AI_FORMAT_META[editingProvider.format].defaultUrl"
                @input="() => { testOk = null; testMessage = '' }"
              />
            </label>
          </section>

          <!-- 2. 填写 API Key -->
          <section class="glass-card form-card" :class="{ 'highlight-key': !editingProvider.apiKey.trim() }">
            <div class="step-head">
              <span class="step-num">2</span>
              <span class="step-title">{{ tx('填写 API Key', 'API Key') }}</span>
              <span v-if="!editingProvider.apiKey.trim()" class="key-needed-pill">
                <Icon name="key" :size="11" />
                {{ tx('必填 · 仅保存在本地 api.json', 'Required · stored locally in api.json') }}
              </span>
            </div>

            <div class="key-row">
              <NInput
                v-model:value="editingProvider.apiKey"
                type="password"
                show-password-on="click"
                size="small"
                :placeholder="activePreset?.keyPlaceholder || 'sk-... / AIza...'"
              />
              <NButton size="small" secondary :loading="testing" @click="onTestAndFetch">
                {{ tx('测试连接并拉取模型', 'Test & Fetch Models') }}
              </NButton>
            </div>
            <p v-if="testMessage" class="test-msg" :class="{ ok: testOk === true, bad: testOk === false }">
              {{ testMessage }}
            </p>
          </section>

          <!-- 3. 拉取 / 选择模型 -->
          <section class="glass-card form-card">
            <div class="step-head">
              <span class="step-num">3</span>
              <span class="step-title">{{ tx('拉取 / 选择模型', 'Fetch & Select Models') }}</span>
              <span class="step-sub">{{ tx(`已选 ${editingProvider.models.length} 个`, `${editingProvider.models.length} selected`) }}</span>
              <button v-if="editingProvider.models.length" type="button" class="mini ml-auto" @click="clearSelectedModels">
                {{ tx('清空已选', 'Clear') }}
              </button>
            </div>

            <!-- 已选模型 -->
            <div v-if="editingProvider.models.length" class="selected-chips">
              <div v-for="(m, idx) in editingProvider.models" :key="m" class="model-chip" :class="{ primary: idx === 0 }">
                <span class="chip-name" :title="m">{{ m }}</span>
                <button
                  v-if="idx > 0"
                  type="button"
                  class="chip-btn"
                  :title="tx('设为该接口首选模型', 'Set as primary model')"
                  @click="makePrimaryModel(m)"
                >
                  {{ tx('置顶', 'Primary') }}
                </button>
                <span v-else class="chip-primary-tag">{{ tx('首选', 'Primary') }}</span>
                <button type="button" class="chip-del" :title="tx('移除', 'Remove')" @click="toggleModel(m)">×</button>
              </div>
            </div>
            <p v-else class="m-empty">
              {{ tx('暂未选择模型：可点击下方预置推荐模型、点击「测试连接并拉取模型」或手动输入模型 ID。', 'No models selected yet. Pick a recommended model, fetch online, or type manually below.') }}
            </p>

            <!-- 预置推荐模型快捷勾选 -->
            <div v-if="activePreset?.recommendedModels.length" class="rec-block">
              <div class="sub-label">{{ tx('预置推荐模型（点击即选）', 'Recommended Models (Click to Toggle)') }}</div>
              <div class="rec-pills">
                <button
                  v-for="rm in activePreset.recommendedModels"
                  :key="rm"
                  type="button"
                  class="fetch-pill"
                  :class="{ on: editingProvider.models.includes(rm) }"
                  @click="toggleModel(rm)"
                >
                  <span class="check-dot">{{ editingProvider.models.includes(rm) ? '✓' : '+' }}</span>
                  <span class="fetch-name">{{ rm }}</span>
                </button>
              </div>
            </div>

            <!-- 手动添加模型 ID -->
            <div class="manual-add">
              <NInput
                v-model:value="manualModelInput"
                size="small"
                :placeholder="tx(`手动输入模型 ID（多个用逗号分隔），如 ${AI_FORMAT_META[editingProvider.format].modelHint}`, 'Add model IDs manually (comma-separated)')"
                @keydown.enter.prevent="addManualModels"
              />
              <NButton size="small" secondary @click="addManualModels">
                {{ tx('添加模型', 'Add') }}
              </NButton>
            </div>

            <!-- 已拉取的在线模型列表 -->
            <div v-if="editingProvider.availableModels.length" class="fetched-wrap">
              <div class="fetched-bar">
                <NInput
                  v-model:value="modelFilter"
                  size="tiny"
                  clearable
                  :placeholder="tx(`筛选已拉取的 ${editingProvider.availableModels.length} 个模型…`, `Filter ${editingProvider.availableModels.length} fetched models…`)"
                />
                <button type="button" class="mini" @click="selectAllFiltered">
                  {{ tx('全选当前', 'Select All') }}
                </button>
              </div>
              <div class="fetched-grid">
                <button
                  v-for="m in filteredAvailableModels"
                  :key="m"
                  type="button"
                  class="fetch-pill"
                  :class="{ on: editingProvider.models.includes(m) }"
                  :title="m"
                  @click="toggleModel(m)"
                >
                  <span class="check-dot">{{ editingProvider.models.includes(m) ? '✓' : '+' }}</span>
                  <span class="fetch-name">{{ m }}</span>
                </button>
              </div>
            </div>
          </section>

          <!-- 4. 模型设置 -->
          <section class="glass-card form-card">
            <div class="step-head">
              <span class="step-num">4</span>
              <span class="step-title">{{ tx('模型设置', 'Model Settings') }}</span>
              <span class="step-sub">{{ tx('可选，留空将自动使用最佳默认参数', 'Optional — leave blank for smart defaults') }}</span>
            </div>

            <!-- 语言模型参数 -->
            <template v-if="editorKind === 'llm'">
              <!-- 默认思考深度（简洁线点式滑条） -->
              <div class="thinking-box">
                <div class="setting-head">
                  <span class="f-label-top">{{ tx('默认思考深度', 'Default Thinking Depth') }}</span>
                  <span class="hint-inline">{{ thinkingStepLabel(editingProvider.settings.thinkingEffort) }}</span>
                </div>

                <div class="think-line-wrap" role="radiogroup" :aria-label="tx('默认思考深度', 'Default Thinking Depth')">
                  <div class="think-line-rail">
                    <div
                      class="think-line-fill"
                      :style="{ width: `${(thinkingStepIndex(editingProvider.settings.thinkingEffort) / (THINKING_STEPS.length - 1)) * 100}%` }"
                    />
                  </div>
                  <div class="think-line-nodes">
                    <button
                      v-for="(step, idx) in THINKING_STEPS"
                      :key="step.value || 'auto'"
                      type="button"
                      role="radio"
                      class="think-node"
                      :aria-checked="(editingProvider.settings.thinkingEffort ?? '') === step.value"
                      :class="{
                        on: (editingProvider.settings.thinkingEffort ?? '') === step.value,
                        passed: idx <= thinkingStepIndex(editingProvider.settings.thinkingEffort),
                      }"
                      @click="editingProvider.settings.thinkingEffort = step.value"
                    >
                      <span class="think-node-dot" />
                      <span class="think-node-label">{{ tx(step.zh, step.en) }}</span>
                    </button>
                  </div>
                </div>

                <span class="setting-hint">
                  {{ tx('适配 OpenAI / Anthropic / Gemini / DeepSeek / 通义等推理参数，不支持的模型自动降级', 'Maps to reasoning_effort / thinking budget; auto-falls back if unsupported') }}
                </span>

                <div
                  v-if="editingProvider.settings.thinkingEffort && editingProvider.settings.thinkingEffort !== 'off'"
                  class="budget-row"
                >
                  <span class="f-label-top">{{ tx('自定义思考 Token 预算（可选，适用于 Claude / Gemini）', 'Custom Thinking Token Budget (Optional, Claude / Gemini)') }}</span>
                  <div class="budget-controls">
                    <NInputNumber
                      :value="editingProvider.settings.thinkingBudget ?? null"
                      clearable
                      :min="256"
                      :max="65536"
                      :step="1024"
                      size="small"
                      :placeholder="tx('留空按档位自动分配', 'Auto by effort level')"
                      @update:value="(v: number | null) => { if (editingProvider) editingProvider.settings.thinkingBudget = v }"
                    />
                    <div class="quick-toks">
                      <button
                        v-for="bg in THINKING_BUDGET_QUICK"
                        :key="bg"
                        type="button"
                        class="mini"
                        :class="{ on: editingProvider.settings.thinkingBudget === bg }"
                        @click="editingProvider.settings.thinkingBudget = editingProvider.settings.thinkingBudget === bg ? null : bg"
                      >{{ bg }}</button>
                    </div>
                  </div>
                </div>
              </div>

              <div class="settings-grid">
                <div class="setting-item">
                  <div class="setting-head">
                    <span class="f-label-top">Temperature ({{ tx('采样温度', 'Creativity') }})</span>
                    <div class="setting-toggle">
                      <span class="hint-inline">
                        {{ customTempEnabled ? (editingProvider.settings.temperature ?? 0.4).toFixed(2) : tx('按场景自动', 'Auto') }}
                      </span>
                      <NSwitch v-model:value="customTempEnabled" size="small" />
                    </div>
                  </div>
                  <NSlider
                    v-if="customTempEnabled"
                    :value="editingProvider.settings.temperature ?? 0.4"
                    :min="0"
                    :max="2"
                    :step="0.05"
                    :tooltip="false"
                    @update:value="(v: number) => { if (editingProvider) editingProvider.settings.temperature = v }"
                  />
                  <span v-else class="setting-hint">
                    {{ tx('AI 调色参数默认 0.2（更稳定），讨论模式默认 0.7', '0.2 for grading params, 0.7 for photo chat') }}
                  </span>
                </div>

                <div class="setting-item">
                  <div class="setting-head">
                    <span class="f-label-top">Top-P ({{ tx('核采样', 'Nucleus') }})</span>
                    <div class="setting-toggle">
                      <span class="hint-inline">
                        {{ customTopPEnabled ? (editingProvider.settings.topP ?? 0.9).toFixed(2) : tx('模型默认', 'Default') }}
                      </span>
                      <NSwitch v-model:value="customTopPEnabled" size="small" />
                    </div>
                  </div>
                  <NSlider
                    v-if="customTopPEnabled"
                    :value="editingProvider.settings.topP ?? 0.9"
                    :min="0.05"
                    :max="1"
                    :step="0.05"
                    :tooltip="false"
                    @update:value="(v: number) => { if (editingProvider) editingProvider.settings.topP = v }"
                  />
                  <span v-else class="setting-hint">
                    {{ tx('保持关闭由服务端决定，避免与温度冲突', 'Leave off unless needed to avoid conflicts with temperature') }}
                  </span>
                </div>

                <div class="setting-item">
                  <span class="f-label-top">{{ tx('最大输出 Token (max_tokens)', 'Max Output Tokens') }}</span>
                  <div class="tok-row">
                    <NInputNumber
                      :value="editingProvider.settings.maxTokens ?? 2048"
                      :min="128"
                      :max="128000"
                      :step="256"
                      size="small"
                      @update:value="(v: number | null) => { if (editingProvider) editingProvider.settings.maxTokens = v }"
                    />
                    <div class="quick-toks">
                      <button
                        v-for="tk in MAX_TOKENS_QUICK"
                        :key="tk"
                        type="button"
                        class="mini"
                        :class="{ on: editingProvider.settings.maxTokens === tk }"
                        @click="editingProvider.settings.maxTokens = tk"
                      >{{ tk }}</button>
                    </div>
                  </div>
                </div>

                <div class="setting-item">
                  <span class="f-label-top">{{ tx('请求超时（秒）', 'Request Timeout (s)') }}</span>
                  <NInputNumber
                    :value="editingProvider.settings.timeout ?? 90"
                    :min="10"
                    :max="600"
                    :step="10"
                    size="small"
                    @update:value="(v: number | null) => { if (editingProvider) editingProvider.settings.timeout = v }"
                  />
                </div>
              </div>

              <label class="field-col mt-8">
                <span class="f-label-top">{{ tx('附加系统提示词（可选，作用于该接口的所有对话/调色）', 'Extra System Prompt (Optional)') }}</span>
                <NInput
                  :value="editingProvider.settings.systemPrompt ?? ''"
                  type="textarea"
                  :autosize="{ minRows: 2, maxRows: 3 }"
                  size="small"
                  maxlength="1000"
                  :placeholder="tx('例如：回答尽量精炼，调色偏好克制的富士胶片风格', 'Optional extra instructions for this provider')"
                  @update:value="(v: string) => { if (editingProvider) editingProvider.settings.systemPrompt = v }"
                />
              </label>
            </template>

            <!-- 生图模型参数 -->
            <template v-else>
              <div class="settings-grid">
                <label class="field-col">
                  <span class="f-label-top">{{ tx('输出尺寸 (Size)', 'Output Size') }}</span>
                  <NSelect
                    :value="editingProvider.settings.size ?? ''"
                    :options="IMAGE_SIZE_OPTIONS"
                    size="small"
                    @update:value="(v: string) => { if (editingProvider) editingProvider.settings.size = v }"
                  />
                </label>

                <label class="field-col">
                  <span class="f-label-top">{{ tx('画面比例 (Aspect Ratio · Gemini 等)', 'Aspect Ratio (Gemini, etc.)') }}</span>
                  <NSelect
                    :value="editingProvider.settings.aspectRatio ?? ''"
                    :options="IMAGE_ASPECT_OPTIONS"
                    size="small"
                    @update:value="(v: string) => { if (editingProvider) editingProvider.settings.aspectRatio = v }"
                  />
                </label>

                <label class="field-col">
                  <span class="f-label-top">{{ tx('生成画质 (Quality)', 'Quality') }}</span>
                  <NSelect
                    :value="editingProvider.settings.quality ?? ''"
                    :options="IMAGE_QUALITY_OPTIONS"
                    size="small"
                    @update:value="(v: string) => { if (editingProvider) editingProvider.settings.quality = v }"
                  />
                </label>

                <label class="field-col">
                  <span class="f-label-top">{{ tx('输出格式 (Format)', 'Output Format') }}</span>
                  <NSelect
                    :value="editingProvider.settings.outputFormat ?? ''"
                    :options="IMAGE_OUTPUT_FMT_OPTIONS"
                    size="small"
                    @update:value="(v: string) => { if (editingProvider) editingProvider.settings.outputFormat = v }"
                  />
                </label>

                <label class="field-col">
                  <span class="f-label-top">{{ tx('请求超时（秒）', 'Request Timeout (s)') }}</span>
                  <NInputNumber
                    :value="editingProvider.settings.timeout ?? 120"
                    :min="15"
                    :max="600"
                    :step="15"
                    size="small"
                    @update:value="(v: number | null) => { if (editingProvider) editingProvider.settings.timeout = v }"
                  />
                </label>
              </div>
            </template>
          </section>
        </template>
      </div>

      <!-- ================= TAB 2: 调色偏好与本地引擎 ================= -->
      <div v-else class="panel-body">
        <section class="glass-card form-card">
          <div class="step-head">
            <span class="step-title">{{ tx('AI 调色默认偏好', 'AI Grading Defaults') }}</span>
            <span class="step-sub">{{ tx('作用于顶栏「AI 调色」与助手参数调整', 'Applies to AI Grade & Assistant parameter mode') }}</span>
          </div>

          <label class="field-col">
            <span class="f-label-top">{{ tx('默认精修要求（Prompt）', 'Default Style Prompt') }}</span>
            <NInput
              v-model:value="draft.intent"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 4 }"
              :placeholder="tx('可选，例如：暖调黄昏电影感 / 日系通透胶片 / 高反差黑白', 'Optional style prompt for AI Grade')"
              size="small"
              maxlength="600"
              show-count
            />
          </label>

          <div class="strength-row mt-10">
            <div class="label-row">
              <span class="f-label-top">{{ tx('AI 参数强度缩放', 'AI Strength Scale') }}</span>
              <b class="strength-val">{{ Math.round(draft.strength * 100) }}%</b>
            </div>
            <NSlider
              v-model:value="draft.strength"
              :min="AI_STRENGTH_MIN"
              :max="AI_STRENGTH_MAX"
              :step="0.05"
              :tooltip="false"
            />
            <span class="setting-hint">
              {{ tx('统一缩放 AI 返回的调色幅度（默认 60%），数值越小越克制自然。', 'Scales all AI-suggested slider values (default 60%) to prevent over-processing.') }}
            </span>
          </div>

          <div class="prefs-save-row">
            <NButton size="small" type="primary" :loading="saving" @click="onSavePrefs">
              {{ tx('保存偏好', 'Save Preferences') }}
            </NButton>
            <span v-if="saveNotice" class="save-ok">{{ saveNotice }}</span>
          </div>
        </section>

        <!-- 本地像素级引擎 -->
        <section class="glass-card form-card">
          <div class="le-title">
            {{ t('aiSet.tabLocal') }}
            <span v-if="localReady" class="le-ok">{{ tx('已就绪 · 默认本地运行', 'Ready · Offline Local') }}</span>
          </div>
          <p class="le-desc">{{ t('aiSet.localDesc') }}</p>
          <template v-if="local">
            <div v-for="(st, key) in local.models" :key="key" class="le-model">
              <span :class="st.ready ? 'le-dot ok' : 'le-dot'" />
              <span class="le-name">{{ st.file }}</span>
              <span class="le-size">{{ (st.size / 1024 / 1024).toFixed(1) }} MB</span>
            </div>
          </template>
          <p v-if="local && !local.runtime" class="le-warn">
            onnxruntime not installed: pip install onnxruntime
          </p>
          <div class="le-actions">
            <NButton size="small" :loading="downloading" :disabled="localReady || !local?.runtime" @click="onDownload">
              {{ localReady ? tx('全部模型已就绪', 'All Models Ready') : t('aiSet.downloadAll') }}
            </NButton>
          </div>
          <div v-if="downloading" class="le-progress">
            <div class="bar"><div class="fill" :style="{ width: dlPercent + '%' }" /></div>
            <span class="pct">{{ dlPercent }}%</span>
            <span class="cur">{{ dlCurrent }}</span>
          </div>
          <p v-if="dlError" class="le-warn">{{ dlError }}</p>
        </section>
      </div>

      <!-- 底部操作栏 -->
      <footer class="panel-foot">
        <p v-if="saveErr" class="save-err">{{ saveErr }}</p>

        <template v-if="mainTab === 'providers' && view === 'editor'">
          <label class="default-check">
            <NSwitch v-model:value="setAsDefaultOnSave" size="small" />
            <span>
              {{ editorKind === 'image' ? tx('保存后设为默认生图模型', 'Set as default Image model') : tx('保存后设为默认语言模型', 'Set as default LLM') }}
            </span>
          </label>
          <span class="spacer" />
          <NButton size="small" @click="backToHub">{{ tx('取消', 'Cancel') }}</NButton>
          <NButton size="small" type="primary" :loading="saving" @click="onSaveProvider">
            <Icon name="check" :size="13" style="margin-right: 4px" />
            {{ tx('保存接口', 'Save Provider') }}
          </NButton>
        </template>

        <template v-else>
          <span class="save-hint">{{ tx('接口改动将实时同步写入 api.json', 'Changes sync directly to api.json') }}</span>
          <span class="spacer" />
          <NButton size="small" type="primary" @click="store.aiSettingsOpen = false">
            {{ tx('完成', 'Done') }}
          </NButton>
        </template>
      </footer>
    </div>
  </NModal>
</template>

<style scoped>
.api-panel {
  width: min(820px, 95vw);
  height: min(690px, 89vh);
  display: flex;
  flex-direction: column;
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--r-3);
  box-shadow: var(--glass-modal-shadow);
  overflow: hidden;
}

.panel-head {
  flex: none;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 15px 18px 11px;
  border-bottom: 1px solid var(--line);
}
.head-left { min-width: 0; }
.head-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--accent);
}
.head-title-row h3 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 700;
  color: var(--text);
  letter-spacing: 0.2px;
}
.head-desc {
  margin: 5px 0 0;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.5;
}
.file-pill {
  padding: 1px 7px;
  border-radius: 999px;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 10px;
  color: var(--accent-text);
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
}

.panel-tabs {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 18px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-1);
}
.ptab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 29px;
  padding: 0 12px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--text-3);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s var(--ease);
}
.ptab:hover { color: var(--text-2); background: var(--surface-2); }
.ptab.on {
  color: var(--accent-text);
  background: var(--accent-soft);
  border-color: var(--accent-line);
}
.tab-count {
  padding: 0 5px;
  border-radius: 999px;
  font-size: 10px;
  background: var(--surface-2);
  color: var(--text-2);
}

.panel-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 18px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.glass-card {
  border-radius: var(--r-2);
  background: var(--surface-1);
  border: 1px solid var(--line);
}

/* ---------- 双添加入口卡片 ---------- */
.add-entry-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.entry-card {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 13px 14px;
  border-radius: 10px;
  border: 1.5px solid var(--line-2);
  background: var(--surface-1);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s var(--ease), background 0.16s var(--ease), transform 0.14s var(--ease);
}
.entry-card:hover {
  border-color: var(--accent);
  background: var(--accent-soft);
  transform: translateY(-1px);
}
.entry-icon {
  flex: none;
  width: 36px;
  height: 36px;
  border-radius: 9px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.entry-icon.llm {
  background: rgba(59, 130, 246, 0.18);
  color: var(--accent);
  border: 1px solid rgba(59, 130, 246, 0.35);
}
.entry-icon.image {
  background: rgba(16, 185, 129, 0.18);
  color: var(--success);
  border: 1px solid rgba(16, 185, 129, 0.35);
}
.entry-main { flex: 1; min-width: 0; }
.entry-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.entry-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text);
}
.entry-cta {
  flex: none;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.entry-desc {
  margin: 4px 0 8px;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.45;
}
.entry-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.entry-tags span {
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10px;
  color: var(--text-2);
  background: var(--surface-2);
}

/* ---------- 默认模型区 ---------- */
.active-bar { padding: 11px 13px 12px; }
.active-bar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.sec-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}
.save-ok { font-size: 11px; color: var(--success); }
.defaults-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.field-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.f-label-top {
  font-size: 11px;
  font-weight: 500;
  color: var(--text-2);
}
.count-pill {
  padding: 0 6px;
  border-radius: 999px;
  font-size: 10px;
  background: var(--surface-2);
  color: var(--text-2);
}

/* ---------- 分组接口列表 ---------- */
.group-section { display: flex; flex-direction: column; gap: 7px; }
.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.empty-box {
  padding: 12px 14px;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.55;
}
.provider-list { display: flex; flex-direction: column; gap: 7px; }
.prov-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  cursor: pointer;
  transition: border-color 0.14s var(--ease), background 0.14s var(--ease);
}
.prov-card:hover {
  border-color: var(--accent-line);
  background: var(--surface-2);
}
.prov-card.disabled { opacity: 0.62; }
.brand-dot {
  flex: none;
  width: 30px;
  height: 30px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.3px;
}
.prov-info { flex: 1; min-width: 0; }
.prov-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.prov-name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text);
}
.fmt-pill {
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10px;
  background: var(--surface-2);
  color: var(--text-2);
}
.def-pill {
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 600;
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.def-pill.img {
  background: rgba(16, 185, 129, 0.16);
  color: var(--success);
  border-color: rgba(16, 185, 129, 0.4);
}
.state-pill {
  font-size: 10px;
  font-weight: 600;
}
.state-pill.ok { color: var(--success); }
.state-pill.warn { color: var(--warn); }
.state-pill.off { color: var(--text-3); }
.prov-sub {
  margin-top: 3px;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  color: var(--text-3);
  overflow: hidden;
  white-space: nowrap;
}
.prov-url {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
}
.prov-models {
  overflow: hidden;
  text-overflow: ellipsis;
}
.prov-actions {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
}

/* ---------- 详情配置页（视图 B）---------- */
.editor-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.back-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 27px;
  padding: 0 9px;
  border-radius: 6px;
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
}
.back-btn:hover { border-color: var(--accent-line); color: var(--text); }
.editor-title-wrap {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.role-badge {
  flex: none;
  padding: 2px 7px;
  border-radius: 5px;
  font-size: 10.5px;
  font-weight: 600;
}
.role-badge.llm {
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.role-badge.image {
  background: rgba(16, 185, 129, 0.16);
  color: var(--success);
  border: 1px solid rgba(16, 185, 129, 0.4);
}
.editor-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.form-card { padding: 12px 14px; }
.form-card.highlight-key {
  border-color: var(--accent-line);
  box-shadow: 0 0 0 1px var(--accent-soft);
}
.step-head {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-bottom: 9px;
}
.step-num {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10.5px;
  font-weight: 700;
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.step-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}
.step-sub {
  font-size: 10.5px;
  color: var(--text-3);
}
.ml-auto { margin-left: auto; }
.mt-8 { margin-top: 8px; }
.mt-10 { margin-top: 10px; }

/* 预制接口选择网格 */
.preset-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(146px, 1fr));
  gap: 6px;
}
.preset-pill {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 9px;
  border-radius: 8px;
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  text-align: left;
  transition: all 0.14s var(--ease);
}
.preset-pill:hover {
  border-color: var(--accent-line);
  color: var(--text);
  background: var(--surface-2);
}
.preset-pill.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent-text);
  font-weight: 600;
}
.preset-pill.custom { border-style: dashed; }
.pre-dot {
  flex: none;
  width: 22px;
  height: 22px;
  border-radius: 5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 9.5px;
  font-weight: 700;
}
.pre-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.preset-callout {
  margin-top: 9px;
  padding: 8px 10px;
  border-radius: 7px;
  font-size: 11px;
  line-height: 1.5;
  color: var(--text-2);
  background: var(--surface-2);
  border: 1px solid var(--line);
}
.preset-note {
  margin: 4px 0 0;
  color: var(--warn);
  font-size: 10.5px;
}

.row-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.link-btn {
  border: 0;
  background: transparent;
  color: var(--accent);
  font-size: 10.5px;
  cursor: pointer;
  padding: 0;
}
.link-btn:hover { text-decoration: underline; }

.key-needed-pill {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 10px;
  color: var(--accent-text);
  background: var(--accent-soft);
}
.key-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.key-row :deep(.n-input) { flex: 1; min-width: 0; }
.test-msg {
  margin: 7px 0 0;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.45;
}
.test-msg.ok { color: var(--success); }
.test-msg.bad { color: var(--danger); }

/* 模型选择区 */
.selected-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 9px;
}
.model-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 3px 6px 3px 9px;
  border-radius: 6px;
  background: var(--surface-2);
  border: 1px solid var(--line-2);
  font-size: 11px;
  color: var(--text);
}
.model-chip.primary {
  border-color: var(--accent-line);
  background: var(--accent-soft);
}
.chip-name {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
}
.chip-primary-tag {
  padding: 0 5px;
  border-radius: 4px;
  font-size: 9.5px;
  font-weight: 600;
  color: var(--accent-text);
  background: rgba(59, 130, 246, 0.22);
}
.chip-btn {
  border: 1px solid var(--line-2);
  border-radius: 4px;
  background: transparent;
  color: var(--text-3);
  font-size: 9.5px;
  padding: 0 5px;
  height: 18px;
  cursor: pointer;
}
.chip-btn:hover { color: var(--text); border-color: var(--accent-line); }
.chip-del {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 13px;
  line-height: 1;
  padding: 0 2px;
  cursor: pointer;
}
.chip-del:hover { color: var(--danger); }
.m-empty {
  margin: 0 0 9px;
  font-size: 11px;
  color: var(--text-3);
}

.rec-block { margin-bottom: 9px; }
.sub-label {
  font-size: 10.5px;
  color: var(--text-3);
  margin-bottom: 5px;
}
.rec-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.manual-add {
  display: flex;
  gap: 7px;
  align-items: center;
}
.manual-add :deep(.n-input) { flex: 1; min-width: 0; }

.fetched-wrap {
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid var(--line);
}
.fetched-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 7px;
}
.fetched-bar :deep(.n-input) { flex: 1; }
.fetched-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  max-height: 140px;
  overflow-y: auto;
}
.fetch-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  cursor: pointer;
  transition: all 0.12s var(--ease);
}
.fetch-pill:hover { border-color: var(--accent-line); color: var(--text); }
.fetch-pill.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
}
.check-dot { font-weight: 700; font-size: 10.5px; }
.fetch-name {
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
}

/* 模型设置区 */
.thinking-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 11px;
  margin-bottom: 12px;
  border-radius: 8px;
  background: var(--surface-2);
  border: 1px solid var(--line);
}
.think-line-wrap {
  position: relative;
  padding: 6px 8px 2px;
  user-select: none;
}
.think-line-rail {
  position: absolute;
  left: 22px;
  right: 22px;
  top: 13px;
  height: 2px;
  border-radius: 2px;
  background: var(--line-2);
  pointer-events: none;
}
.think-line-fill {
  height: 100%;
  border-radius: 2px;
  background: var(--accent);
  transition: width 0.16s var(--ease);
}
.think-line-nodes {
  position: relative;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
}
.think-node {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  min-width: 30px;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
}
.think-node-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--panel-solid);
  border: 2px solid var(--line-3);
  transition: transform 0.14s var(--ease), border-color 0.14s var(--ease), background 0.14s var(--ease), box-shadow 0.14s var(--ease);
}
.think-node:hover .think-node-dot {
  border-color: var(--accent);
  transform: scale(1.14);
}
.think-node.passed .think-node-dot {
  border-color: var(--accent);
}
.think-node.on .think-node-dot {
  background: var(--accent);
  border-color: var(--accent);
  transform: scale(1.18);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.think-node-label {
  font-size: 10.5px;
  color: var(--text-3);
  white-space: nowrap;
  transition: color 0.14s var(--ease);
}
.think-node:hover .think-node-label { color: var(--text-2); }
.think-node.on .think-node-label {
  color: var(--text);
  font-weight: 600;
}
.budget-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-top: 6px;
  border-top: 1px dashed var(--line-2);
}
.budget-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.budget-controls :deep(.n-input-number) { width: 170px; }

.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 14px;
}
.setting-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.setting-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.setting-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.hint-inline {
  font-size: 11px;
  font-weight: 600;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.setting-hint {
  font-size: 10.5px;
  color: var(--text-3);
  line-height: 1.4;
}
.tok-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.quick-toks {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.quick-toks .mini.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
}

/* Tab 2: 调色偏好与本地引擎 */
.strength-row { display: flex; flex-direction: column; gap: 5px; }
.strength-val { font-size: 12px; color: var(--text); }
.prefs-save-row {
  margin-top: 10px;
  display: flex;
  align-items: center;
  gap: 10px;
}
.le-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  margin-bottom: 5px;
}
.le-ok {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--success);
}
.le-desc {
  margin: 0 0 9px;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.5;
}
.le-model {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  color: var(--text-2);
  padding: 3px 0;
}
.le-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-3);
}
.le-dot.ok { background: var(--success); }
.le-name { flex: 1; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
.le-size { color: var(--text-3); font-variant-numeric: tabular-nums; }
.le-warn { margin: 6px 0 0; font-size: 11px; color: var(--danger); }
.le-actions { margin-top: 9px; }
.le-progress {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: var(--text-2);
}
.le-progress .bar {
  flex: 1;
  height: 6px;
  border-radius: 99px;
  background: var(--surface-2);
  overflow: hidden;
}
.le-progress .fill {
  height: 100%;
  background: var(--accent);
  transition: width 0.2s linear;
}
.le-progress .cur { color: var(--text-3); max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 底部栏 */
.panel-foot {
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 11px 18px;
  border-top: 1px solid var(--line);
  background: var(--surface-1);
}
.default-check {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 11.5px;
  color: var(--text-2);
  cursor: pointer;
}
.save-hint { font-size: 11px; color: var(--text-3); }
.save-err {
  width: 100%;
  margin: 0 0 2px;
  font-size: 11px;
  color: var(--danger);
}
.spacer { flex: 1; }

@media (max-width: 680px) {
  .add-entry-grid,
  .defaults-grid,
  .row-2,
  .settings-grid {
    grid-template-columns: 1fr;
  }
}
</style>
