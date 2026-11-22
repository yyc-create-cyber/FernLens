<script setup lang="ts">
/** AI 接口管理弹窗：
 *  - 配置读写程序目录 `api.json`（不再依赖环境变量）；
 *  - 支持无限个接口（providers），自由选择 OpenAI Chat / OpenAI Responses / Anthropic / Gemini；
 *  - 每个接口支持拉取并多选/手动添加多个模型；
 *  - 指定默认对话/调色模型与默认生图模型，同时保留本地 HuggingFace ONNX 引擎管理。 */
import { computed, reactive, ref, watch } from 'vue'
import { NButton, NInput, NModal, NSelect, NSlider, NSwitch } from 'naive-ui'
import { useEditor, saveAiConfig, refreshLocalAI, initAiConfig } from '@/stores/editor'
import { t, tx } from '@/lib/i18n'
import Icon from '@/components/Icon'
import {
  AI_FORMAT_META,
  AI_STRENGTH_MAX,
  AI_STRENGTH_MIN,
  allConfiguredModels,
  cloneAiConfig,
  decodeModelKey,
  emptyAiConfig,
  encodeModelKey,
  newAiProvider,
  testAiProvider,
  downloadLocalModels,
  localModelsProgress,
} from '@/api/client'
import type { AiApiFormat, AiConfig, AiProvider } from '@/api/client'

const store = useEditor()

const draft = ref<AiConfig>(emptyAiConfig())
const saving = ref(false)
const saveErr = ref('')

// 每个接口的展开/折叠、测试状态、手动添加模型输入框、模型列表搜索词
const expanded = reactive<Record<string, boolean>>({})
const testing = reactive<Record<string, boolean>>({})
const testMessage = reactive<Record<string, string>>({})
const testOk = reactive<Record<string, boolean | null>>({})
const manualModelInput = reactive<Record<string, string>>({})
const modelFilter = reactive<Record<string, string>>({})

const FORMAT_OPTIONS: { label: string; value: AiApiFormat }[] = [
  { value: 'openai-chat', label: 'OpenAI Chat (/chat/completions)' },
  { value: 'openai-responses', label: 'OpenAI Responses (/responses)' },
  { value: 'anthropic', label: 'Anthropic (/v1/messages)' },
  { value: 'gemini', label: 'Gemini (generateContent)' },
]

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

function resetUiMaps(cfg: AiConfig): void {
  for (const k of Object.keys(expanded)) delete expanded[k]
  for (const k of Object.keys(testing)) delete testing[k]
  for (const k of Object.keys(testMessage)) delete testMessage[k]
  for (const k of Object.keys(testOk)) delete testOk[k]
  for (const k of Object.keys(manualModelInput)) delete manualModelInput[k]
  for (const k of Object.keys(modelFilter)) delete modelFilter[k]
  if (cfg.providers.length === 1) {
    expanded[cfg.providers[0].id] = true
  } else if (cfg.providers.length > 0 && cfg.activeLlm.providerId) {
    expanded[cfg.activeLlm.providerId] = true
  }
}

watch(() => store.aiSettingsOpen, async (open) => {
  if (open) {
    saveErr.value = ''
    await initAiConfig()
    const copy = cloneAiConfig(store.aiConfig)
    draft.value = copy
    resetUiMaps(copy)
    void refreshLocalAI()
  } else {
    stopPoll()
    downloading.value = false
  }
})

// ---- 所有已配置模型（供默认对话模型 & 默认生图模型下拉选择）----
const allModels = computed(() => allConfiguredModels(draft.value))
const modelSelectOptions = computed(() =>
  allModels.value.map((m) => ({ label: m.label, value: m.key })),
)

const activeLlmKey = computed({
  get: () => encodeModelKey(draft.value.activeLlm),
  set: (v: string | null) => {
    draft.value.activeLlm = v ? decodeModelKey(v) : { providerId: '', model: '' }
  },
})

const activeImageKey = computed({
  get: () => encodeModelKey(draft.value.activeImage),
  set: (v: string | null) => {
    draft.value.activeImage = v ? decodeModelKey(v) : { providerId: '', model: '' }
  },
})

function addProvider(fmt: AiApiFormat = 'openai-chat'): void {
  const p = newAiProvider(fmt, draft.value.providers.length + 1)
  draft.value.providers.push(p)
  expanded[p.id] = true
}

function removeProvider(index: number): void {
  const removed = draft.value.providers[index]
  draft.value.providers.splice(index, 1)
  if (removed) {
    if (draft.value.activeLlm.providerId === removed.id) {
      draft.value.activeLlm = { providerId: '', model: '' }
    }
    if (draft.value.activeImage.providerId === removed.id) {
      draft.value.activeImage = { providerId: '', model: '' }
    }
  }
}

function onFormatChange(p: AiProvider, nextFmt: AiApiFormat): void {
  const prevDefault = AI_FORMAT_META[p.format]?.defaultUrl
  p.format = nextFmt
  if (!p.baseUrl.trim() || p.baseUrl.trim() === prevDefault) {
    p.baseUrl = AI_FORMAT_META[nextFmt].defaultUrl
  }
  p.availableModels = []
  testOk[p.id] = null
  testMessage[p.id] = ''
}

function toggleExpand(id: string): void {
  expanded[id] = !expanded[id]
}

async function onTest(p: AiProvider): Promise<void> {
  if (testing[p.id]) return
  if (!p.baseUrl.trim() || !p.apiKey.trim()) {
    testOk[p.id] = false
    testMessage[p.id] = tx('请先填写 URL 与 API Key', 'Enter URL and API Key first')
    return
  }
  testing[p.id] = true
  testOk[p.id] = null
  testMessage[p.id] = tx('正在测试连接并拉取模型…', 'Testing connection…')
  try {
    const r = await testAiProvider(p)
    p.availableModels = r.models
    testOk[p.id] = true
    testMessage[p.id] = r.models.length
      ? tx(`连接成功，共获取 ${r.models.length} 个模型，可在下方勾选多个`, `Connected: ${r.models.length} models fetched`)
      : tx('连接成功，但接口未返回模型列表，请手动输入添加', 'Connected, no models returned; add manually below')
  } catch (err) {
    testOk[p.id] = false
    testMessage[p.id] = err instanceof Error ? err.message : String(err)
  } finally {
    testing[p.id] = false
  }
}

function ensureAutoActive(p: AiProvider, model: string): void {
  if (!draft.value.activeLlm.providerId || !draft.value.activeLlm.model) {
    draft.value.activeLlm = { providerId: p.id, model }
  }
}

function toggleModel(p: AiProvider, model: string): void {
  const idx = p.models.indexOf(model)
  if (idx >= 0) {
    p.models.splice(idx, 1)
    if (draft.value.activeLlm.providerId === p.id && draft.value.activeLlm.model === model) {
      draft.value.activeLlm = p.models.length ? { providerId: p.id, model: p.models[0] } : { providerId: '', model: '' }
    }
    if (draft.value.activeImage.providerId === p.id && draft.value.activeImage.model === model) {
      draft.value.activeImage = { providerId: '', model: '' }
    }
  } else {
    p.models.push(model)
    ensureAutoActive(p, model)
  }
}

function addManualModels(p: AiProvider): void {
  const raw = (manualModelInput[p.id] || '').trim()
  if (!raw) return
  const parts = raw.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean)
  for (const m of parts) {
    if (!p.models.includes(m)) {
      p.models.push(m)
      ensureAutoActive(p, m)
    }
  }
  manualModelInput[p.id] = ''
}

function filteredAvailable(p: AiProvider): string[] {
  const q = (modelFilter[p.id] || '').trim().toLowerCase()
  if (!q) return p.availableModels
  return p.availableModels.filter((m) => m.toLowerCase().includes(q))
}

function selectAllFiltered(p: AiProvider): void {
  for (const m of filteredAvailable(p)) {
    if (!p.models.includes(m)) {
      p.models.push(m)
      ensureAutoActive(p, m)
    }
  }
}

function clearModels(p: AiProvider): void {
  p.models = []
  if (draft.value.activeLlm.providerId === p.id) draft.value.activeLlm = { providerId: '', model: '' }
  if (draft.value.activeImage.providerId === p.id) draft.value.activeImage = { providerId: '', model: '' }
}

function isDefaultLlm(p: AiProvider, m: string): boolean {
  return draft.value.activeLlm.providerId === p.id && draft.value.activeLlm.model === m
}

function isDefaultImage(p: AiProvider, m: string): boolean {
  return draft.value.activeImage.providerId === p.id && draft.value.activeImage.model === m
}

function setAsDefaultLlm(p: AiProvider, m: string): void {
  draft.value.activeLlm = { providerId: p.id, model: m }
}

function setAsDefaultImage(p: AiProvider, m: string): void {
  draft.value.activeImage = { providerId: p.id, model: m }
}

async function onSave(): Promise<void> {
  if (saving.value) return
  saving.value = true
  saveErr.value = ''
  try {
    // 若用户新增了接口与模型但尚未手动指定默认对话模型，自动选第一个可用模型
    if ((!draft.value.activeLlm.providerId || !draft.value.activeLlm.model) && allModels.value.length > 0) {
      draft.value.activeLlm = {
        providerId: allModels.value[0].providerId,
        model: allModels.value[0].model,
      }
    }
    await saveAiConfig(draft.value)
    store.aiSettingsOpen = false
    store.status = allModels.value.length
      ? tx(`已保存 ${draft.value.providers.length} 个接口（${allModels.value.length} 个模型）到 api.json`, `Saved ${draft.value.providers.length} providers to api.json`)
      : tx('AI 配置已保存至 api.json', 'AI settings saved to api.json')
  } catch (err) {
    saveErr.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <NModal :show="store.aiSettingsOpen" @update:show="(v: boolean) => store.aiSettingsOpen = v">
    <div class="ai-settings glass-modal-surface" role="dialog" aria-modal="true">
      <header class="modal-head">
        <div>
          <h3>{{ t('aiSet.title') }}</h3>
          <p class="desc">
            {{ tx(
              '所有接口与模型配置持久化保存至程序目录 api.json（不读写环境变量）。支持添加任意数量接口，支持 OpenAI Chat、OpenAI Responses、Anthropic、Gemini 四种格式，每个接口可多选多个模型。',
              'All providers & models are stored in api.json (no env vars). Add unlimited providers across OpenAI Chat, OpenAI Responses, Anthropic, and Gemini with multi-model selection.'
            ) }}
          </p>
        </div>
        <span class="file-pill">api.json</span>
      </header>

      <!-- 默认模型分配区 -->
      <section class="glass-card defaults-card">
        <div class="sec-head">
          <span class="sec-title">{{ tx('默认工作模型', 'Active Models') }}</span>
          <span class="sec-sub">{{ tx(`当前共 ${allModels.length} 个可用模型`, `${allModels.length} models ready`) }}</span>
        </div>
        <div class="defaults-grid">
          <label class="field-col">
            <span class="f-label-top">{{ tx('对话 / AI 调色模型', 'Chat / Grading LLM') }}</span>
            <NSelect
              v-model:value="activeLlmKey"
              :options="modelSelectOptions"
              filterable
              clearable
              size="small"
              :placeholder="allModels.length ? tx('选择默认对话/调色模型', 'Select LLM') : tx('请先在下方添加接口并选择模型', 'Add a provider & model below')"
            />
          </label>
          <label class="field-col">
            <span class="f-label-top">{{ tx('图生图模型（可选）', 'Image Edit Model (Optional)') }}</span>
            <NSelect
              v-model:value="activeImageKey"
              :options="modelSelectOptions"
              filterable
              clearable
              size="small"
              :placeholder="tx('选择用于「生图」的模型（OpenAI / Gemini）', 'Select Image Edit model')"
            />
          </label>
        </div>

        <label class="field intent-field">
          <span class="f-label">{{ tx('精修要求', 'Prompt') }}</span>
          <NInput
            v-model:value="draft.intent"
            type="textarea"
            :autosize="{ minRows: 2, maxRows: 3 }"
            :placeholder="tx('可选，例如：暖调黄昏电影感 / 日系通透胶片 / 高反差黑白', 'Optional style prompt for AI Grade')"
            size="small"
            maxlength="600"
            show-count
          />
        </label>

        <label class="field strength-field">
          <span class="f-label">
            {{ tx('AI 强度', 'Strength') }}
            <b class="strength-val">{{ Math.round(draft.strength * 100) }}%</b>
          </span>
          <NSlider
            v-model:value="draft.strength"
            :min="AI_STRENGTH_MIN"
            :max="AI_STRENGTH_MAX"
            :step="0.05"
            :tooltip="false"
          />
        </label>
      </section>

      <!-- 无限接口列表 -->
      <section class="providers-section">
        <div class="providers-bar">
          <div class="sec-title">
            {{ tx('接口列表', 'Providers') }}
            <span class="count-pill">{{ draft.providers.length }}</span>
          </div>
          <div class="quick-adds">
            <NButton size="tiny" type="primary" secondary @click="addProvider('openai-chat')">
              + {{ tx('添加接口', 'Add Provider') }}
            </NButton>
            <button class="mini" type="button" @click="addProvider('openai-responses')">+ Responses</button>
            <button class="mini" type="button" @click="addProvider('anthropic')">+ Anthropic</button>
            <button class="mini" type="button" @click="addProvider('gemini')">+ Gemini</button>
          </div>
        </div>

        <div v-if="!draft.providers.length" class="empty-providers glass-card">
          <p>{{ tx('尚未添加任何 AI 接口。点击上方「+ 添加接口」或按协议快捷创建，可添加任意多个。', 'No providers yet. Click "+ Add Provider" above to add as many as you need.') }}</p>
        </div>

        <div v-for="(p, idx) in draft.providers" :key="p.id" class="ep-block glass-card">
          <div class="ep-head" @click="toggleExpand(p.id)">
            <span class="fmt-badge" :data-fmt="p.format">{{ AI_FORMAT_META[p.format].shortLabel }}</span>
            <span class="ep-title">{{ p.name || tx('未命名接口', 'Unnamed') }}</span>
            <span class="ep-count">{{ p.models.length }} {{ tx('个模型', 'models') }}</span>
            <span class="ep-state" :class="{ ok: p.enabled && p.baseUrl && p.apiKey && p.models.length }">
              {{ !p.enabled ? tx('已禁用', 'Disabled') : (p.baseUrl && p.apiKey && p.models.length ? tx('可用', 'Ready') : tx('待完善', 'Incomplete')) }}
            </span>
            <div class="ep-head-actions" @click.stop>
              <NSwitch v-model:value="p.enabled" size="small" />
              <button class="mini square danger" type="button" :title="tx('删除接口', 'Delete provider')" @click="removeProvider(idx)">
                <Icon name="close" :size="12" />
              </button>
              <button class="mini square" type="button" :title="expanded[p.id] ? tx('收起', 'Collapse') : tx('展开', 'Expand')" @click="toggleExpand(p.id)">
                <Icon name="chevron" :size="12" :class="{ rotated: expanded[p.id] }" />
              </button>
            </div>
          </div>

          <div v-show="expanded[p.id]" class="ep-body">
            <div class="row-2">
              <label class="field">
                <span class="f-label">{{ tx('名称', 'Name') }}</span>
                <NInput v-model:value="p.name" size="small" :placeholder="tx('例如：主力中转 / 官方 Claude', 'Provider label')" />
              </label>
              <label class="field">
                <span class="f-label">{{ tx('格式', 'Format') }}</span>
                <NSelect
                  :value="p.format"
                  :options="FORMAT_OPTIONS"
                  size="small"
                  @update:value="(v: AiApiFormat) => onFormatChange(p, v)"
                />
              </label>
            </div>

            <label class="field">
              <span class="f-label">URL</span>
              <NInput
                v-model:value="p.baseUrl"
                :placeholder="AI_FORMAT_META[p.format].defaultUrl"
                size="small"
                @input="() => { testOk[p.id] = null; testMessage[p.id] = '' }"
              />
            </label>

            <label class="field">
              <span class="f-label">API Key</span>
              <NInput
                v-model:value="p.apiKey"
                type="password"
                show-password-on="click"
                placeholder="sk-... / AIza..."
                size="small"
              />
            </label>

            <div class="ep-foot">
              <NButton size="tiny" :loading="!!testing[p.id]" @click="onTest(p)">
                {{ tx('测试连接并拉取模型', 'Test & Fetch Models') }}
              </NButton>
              <span class="test-msg" :class="{ ok: testOk[p.id] === true, bad: testOk[p.id] === false }">
                {{ testMessage[p.id] || '' }}
              </span>
            </div>

            <!-- 多模型管理区 -->
            <div class="models-box">
              <div class="models-head">
                <span class="m-label">{{ tx('已选模型（可多选，点击 ☆ 设为默认）', 'Selected Models (multi-select)') }}</span>
                <button v-if="p.models.length" class="mini" type="button" @click="clearModels(p)">
                  {{ tx('清空', 'Clear') }}
                </button>
              </div>

              <div v-if="p.models.length" class="selected-chips">
                <div v-for="m in p.models" :key="m" class="model-chip">
                  <span class="chip-name" :title="m">{{ m }}</span>
                  <button
                    type="button"
                    class="chip-btn"
                    :class="{ active: isDefaultLlm(p, m) }"
                    :title="tx('设为默认对话/调色模型', 'Set as default LLM')"
                    @click="setAsDefaultLlm(p, m)"
                  >LLM</button>
                  <button
                    type="button"
                    class="chip-btn"
                    :class="{ active: isDefaultImage(p, m) }"
                    :title="tx('设为默认图生图模型', 'Set as default Image model')"
                    @click="setAsDefaultImage(p, m)"
                  >IMG</button>
                  <button
                    type="button"
                    class="chip-del"
                    :title="tx('移除该模型', 'Remove model')"
                    @click="toggleModel(p, m)"
                  >×</button>
                </div>
              </div>
              <p v-else class="m-empty">
                {{ tx('尚未选择模型：可手动输入添加，或先点击上方「测试连接并拉取模型」后勾选。', 'No models selected yet. Add manually or fetch from endpoint.') }}
              </p>

              <!-- 手动输入添加多个模型 -->
              <div class="manual-add">
                <NInput
                  v-model:value="manualModelInput[p.id]"
                  size="tiny"
                  :placeholder="tx(`手动输入模型 ID（多个可用逗号分隔），如 ${AI_FORMAT_META[p.format].modelHint}`, `Add model IDs (comma-separated)`)"
                  @keydown.enter.prevent="addManualModels(p)"
                />
                <NButton size="tiny" secondary @click="addManualModels(p)">
                  {{ tx('添加模型', 'Add') }}
                </NButton>
              </div>

              <!-- 拉取到的模型多选列表 -->
              <div v-if="p.availableModels.length" class="fetched-wrap">
                <div class="fetched-bar">
                  <NInput
                    v-model:value="modelFilter[p.id]"
                    size="tiny"
                    clearable
                    :placeholder="tx(`筛选已拉取的 ${p.availableModels.length} 个模型…`, `Filter ${p.availableModels.length} models…`)"
                  />
                  <button class="mini" type="button" @click="selectAllFiltered(p)">
                    {{ tx('全选当前', 'Select All') }}
                  </button>
                </div>
                <div class="fetched-grid">
                  <button
                    v-for="m in filteredAvailable(p)"
                    :key="m"
                    type="button"
                    class="fetch-pill"
                    :class="{ on: p.models.includes(m) }"
                    :title="m"
                    @click="toggleModel(p, m)"
                  >
                    <span class="check-dot">{{ p.models.includes(m) ? '✓' : '+' }}</span>
                    <span class="fetch-name">{{ m }}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 本地像素级引擎 -->
      <div class="local-engine glass-card">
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
      </div>

      <p v-if="saveErr" class="save-err">{{ saveErr }}</p>

      <div class="btns">
        <span class="save-hint">{{ tx('保存后将同步写入 api.json', 'Writes directly to api.json') }}</span>
        <span class="spacer" />
        <NButton size="small" @click="store.aiSettingsOpen = false">{{ tx('取消', 'Cancel') }}</NButton>
        <NButton size="small" type="primary" :loading="saving" @click="onSave">{{ tx('保存', 'Save') }}</NButton>
      </div>
    </div>
  </NModal>
</template>

<style scoped>
.ai-settings {
  width: min(720px, 94vw);
  max-height: 88vh;
  overflow-y: auto;
  background: var(--glass-modal);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--glass-border);
  border-radius: var(--r-3);
  padding: 18px 20px 16px;
  box-shadow: var(--glass-modal-shadow);
}

.modal-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
h3 {
  margin: 0 0 6px;
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.3px;
  color: var(--text);
}
.desc {
  margin: 0;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.55;
}
.file-pill {
  flex: none;
  padding: 2px 8px;
  border-radius: 999px;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 10.5px;
  color: var(--accent-text);
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
}

.glass-card {
  border-radius: var(--r-2);
  background: var(--surface-1);
  border: 1px solid var(--line);
}

.defaults-card {
  padding: 12px 13px 10px;
  margin-bottom: 12px;
}
.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 9px;
}
.sec-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text);
}
.sec-sub {
  font-size: 10.5px;
  color: var(--text-3);
}
.count-pill {
  padding: 0 6px;
  border-radius: 999px;
  font-size: 10px;
  background: var(--surface-2);
  color: var(--text-2);
}

.defaults-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 10px;
}
.field-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.f-label-top {
  font-size: 11px;
  color: var(--text-2);
}

.field { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.f-label { width: 58px; flex: none; font-size: 11.5px; color: var(--text-2); }
.field :deep(.n-input), .field :deep(.n-select) { flex: 1; min-width: 0; }
.intent-field { align-items: flex-start; margin-bottom: 8px; }
.intent-field .f-label { padding-top: 5px; }
.strength-field { margin-bottom: 2px; }
.strength-field :deep(.n-slider) { flex: 1; }
.strength-val { color: var(--text); font-weight: 600; margin-left: 4px; }

.providers-section {
  margin-bottom: 12px;
}
.providers-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.quick-adds {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
.empty-providers {
  padding: 14px;
  text-align: center;
  color: var(--text-3);
  font-size: 11.5px;
}
.empty-providers p { margin: 0; }

.ep-block {
  padding: 10px 12px;
  margin-bottom: 9px;
}
.ep-head {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  user-select: none;
}
.fmt-badge {
  flex: none;
  padding: 2px 7px;
  border-radius: 5px;
  font-size: 10px;
  font-weight: 600;
  background: var(--accent-soft);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.fmt-badge[data-fmt="anthropic"] {
  background: rgba(245, 158, 11, 0.16);
  color: var(--warn);
  border-color: rgba(245, 158, 11, 0.35);
}
.fmt-badge[data-fmt="gemini"] {
  background: rgba(16, 185, 129, 0.16);
  color: var(--success);
  border-color: rgba(16, 185, 129, 0.35);
}
.ep-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ep-count {
  font-size: 10.5px;
  color: var(--text-3);
}
.ep-state {
  margin-left: auto;
  font-size: 10px;
  color: var(--text-3);
}
.ep-state.ok { color: var(--success); }
.ep-head-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.ep-head-actions :deep(.rotated) {
  transform: rotate(180deg);
}

.ep-body {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}
.row-2 {
  display: grid;
  grid-template-columns: 1fr 1.2fr;
  gap: 10px;
}
.ep-foot {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 10px;
}
.test-msg {
  flex: 1;
  font-size: 10.5px;
  color: var(--text-3);
  line-height: 1.4;
}
.test-msg.ok { color: var(--success); }
.test-msg.bad { color: var(--danger); }

.models-box {
  padding: 9px 10px;
  border-radius: var(--r-2);
  background: var(--surface-1);
  border: 1px solid var(--line);
}
.models-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.m-label { font-size: 11px; font-weight: 600; color: var(--text-2); }
.m-empty { margin: 2px 0 8px; font-size: 10.5px; color: var(--text-3); }

.selected-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}
.model-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  padding: 2px 5px 2px 8px;
  border-radius: 6px;
  background: var(--surface-2);
  border: 1px solid var(--line-2);
  font-size: 11px;
  color: var(--text);
}
.chip-name {
  max-width: 190px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chip-btn {
  border: 1px solid var(--line);
  border-radius: 4px;
  background: transparent;
  color: var(--text-3);
  font-size: 9px;
  font-weight: 700;
  padding: 1px 4px;
  cursor: pointer;
}
.chip-btn:hover { color: var(--text); border-color: var(--line-2); }
.chip-btn.active {
  background: var(--accent-soft);
  color: var(--accent-text);
  border-color: var(--accent-line);
}
.chip-del {
  border: 0;
  background: transparent;
  color: var(--text-3);
  font-size: 13px;
  line-height: 1;
  padding: 0 3px;
  cursor: pointer;
}
.chip-del:hover { color: var(--danger); }

.manual-add {
  display: flex;
  gap: 6px;
  align-items: center;
}
.manual-add :deep(.n-input) { flex: 1; }

.fetched-wrap {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}
.fetched-bar {
  display: flex;
  gap: 6px;
  align-items: center;
  margin-bottom: 6px;
}
.fetched-bar :deep(.n-input) { flex: 1; }
.fetched-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  max-height: 138px;
  overflow-y: auto;
  padding-right: 2px;
}
.fetch-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 240px;
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid var(--line);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 10.5px;
  cursor: pointer;
  transition: all 0.14s var(--ease);
}
.fetch-pill:hover { border-color: var(--line-2); color: var(--text); }
.fetch-pill.on {
  background: var(--accent-soft);
  border-color: var(--accent-line);
  color: var(--accent-text);
}
.check-dot { font-weight: 700; font-size: 10px; }
.fetch-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.local-engine {
  padding: 10px 12px;
  margin-bottom: 10px;
}
.le-title { font-size: 11.5px; color: var(--text-2); margin-bottom: 5px; }
.le-ok { color: var(--success); font-size: 10.5px; margin-left: 6px; }
.le-desc { margin: 0 0 7px; font-size: 10.5px; color: var(--text-3); line-height: 1.55; }
.le-model { display: flex; align-items: center; gap: 7px; font-size: 10.5px; color: var(--text-3); padding: 1.5px 0; }
.le-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--text-3); flex: none; }
.le-dot.ok { background: var(--success); box-shadow: 0 0 6px rgba(78, 214, 166, 0.6); }
.le-name { flex: 1; color: var(--text-2); }
.le-size { color: var(--text-3); }
.le-warn { font-size: 10.5px; color: var(--warn); margin: 5px 0 0; }
.le-actions { margin-top: 8px; }
.le-progress { display: flex; align-items: center; gap: 8px; margin-top: 7px; }
.le-progress .bar {
  flex: 1;
  height: 4px;
  border-radius: 2px;
  background: var(--track);
  overflow: hidden;
}
.le-progress .fill {
  height: 100%;
  border-radius: 2px;
  background: linear-gradient(90deg, var(--accent), var(--accent-hi));
  transition: width 0.3s var(--ease);
}
.le-progress .pct { font-size: 10.5px; color: var(--text-2); width: 34px; text-align: right; }
.le-progress .cur {
  font-size: 10px;
  color: var(--text-3);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.save-err {
  margin: 0 0 8px;
  font-size: 11px;
  color: var(--danger);
}
.btns {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.save-hint { font-size: 10.5px; color: var(--text-3); }
.spacer { flex: 1; }

@media (max-width: 620px) {
  .defaults-grid, .row-2 { grid-template-columns: 1fr; }
}
</style>
