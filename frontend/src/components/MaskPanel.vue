<script setup lang="ts">
/** 蒙版面板：AI 识别 / 手动新建 / 蒙版增减子区域（添加/减去） / 羽化 / 反向 / 几何参数。
 *  支持在任意已有蒙版内叠加（+）或减去（-）新的 AI/手动区域，或直接加减列表中其他已有蒙版。 */
import { computed, ref } from 'vue'
import { NSwitch } from 'naive-ui'
import MiniSlider from '@/components/MiniSlider.vue'
import Icon from '@/components/Icon'
import { HINT } from '@/lib/hints'
import { vTip } from '@/lib/tip'
import { t, tx } from '@/lib/i18n'
import {
  useEditor, notifyCommitted, maskGeometryChanged, maskGeometryCommitted,
  addMask, selectMask, deleteMask, undoBrushStroke, clearBrushStrokes,
  exitMaskEdit, toggleMaskOverlay, revealMaskOverlay, setMaskHover,
  undoPolygonPoint, clearPolygonPoints, confirmPolygonMask,
  cancelPolygonDrawing, redrawPolygonMask,
  addAiMask, addMaskSubRegion, addAiMaskSubRegion, combineExistingMaskInto,
  selectMaskSubRegion, deleteMaskSubRegion, toggleMaskSubOp, activeMaskShape,
  AI_TARGET_NAMES, linearMaskAngle, setLinearMaskAngle,
} from '@/stores/editor'
import type { AiMaskTarget, MaskKind, MaskOpMode, MaskShape } from '@/api/types'

const store = useEditor()

const KIND_ICON = { linear: 'linear', radial: 'radial', brush: 'brush', polygon: 'polygon', ai: 'ai' } as const
const AI_TARGETS: AiMaskTarget[] = ['subject', 'person', 'background', 'sky', 'depth_near', 'depth_far']
const MANUAL_KINDS: { kind: MaskKind; tip: string; labelKey: 'mask.linear' | 'mask.radial' | 'mask.brush' | 'mask.polygon' }[] = [
  { kind: 'linear', tip: HINT.maskLinear, labelKey: 'mask.linear' },
  { kind: 'radial', tip: HINT.maskRadial, labelKey: 'mask.radial' },
  { kind: 'brush', tip: HINT.maskBrushKind, labelKey: 'mask.brush' },
  { kind: 'polygon', tip: HINT.maskPolygon, labelKey: 'mask.polygon' },
]

/** 为当前蒙版添加/减去子区域的选择器开关（null = 关闭，'add' | 'subtract' = 打开对应模式）。 */
const subPickerOp = ref<MaskOpMode | null>(null)
const removeCombinedSource = ref(false)

const currentShape = computed<MaskShape | null>(() => activeMaskShape())

function toggleSubPicker(op: MaskOpMode): void {
  subPickerOp.value = subPickerOp.value === op ? null : op
}

function otherMasksFor(maskIndex: number) {
  return store.adjustments.masks
    .map((m, idx) => ({ m, idx }))
    .filter((it) => it.idx !== maskIndex)
}

function onPickManualSub(maskIndex: number, kind: MaskKind): void {
  if (!subPickerOp.value) return
  const op = subPickerOp.value
  subPickerOp.value = null
  addMaskSubRegion(maskIndex, op, kind)
}

async function onPickAiSub(maskIndex: number, tgt: AiMaskTarget): Promise<void> {
  if (!subPickerOp.value) return
  const op = subPickerOp.value
  subPickerOp.value = null
  await addAiMaskSubRegion(maskIndex, op, tgt)
}

function onCombineExisting(targetIdx: number, srcIdx: number): void {
  if (!subPickerOp.value) return
  const op = subPickerOp.value
  subPickerOp.value = null
  combineExistingMaskInto(targetIdx, srcIdx, op, removeCombinedSource.value)
}

function setActiveGeom(field: 'feather' | 'size' | 'radius' | 'aspect' | 'angle', v: number): void {
  const shape = activeMaskShape()
  if (!shape) return
  ;(shape as unknown as Record<string, number>)[field] = v
  maskGeometryChanged()
}

function toggleActiveInvert(v: boolean): void {
  const shape = activeMaskShape()
  if (!shape) return
  shape.invert = v
  maskGeometryCommitted()
}
</script>

<template>
  <div v-if="store.mediaType === 'video'" class="mask-disabled">
    <Icon name="film" :size="20" />
    <p>{{ tx('视频编辑时蒙版不可用', 'Masks are unavailable in video mode') }}</p>
    <span>{{ tx('如需使用局部蒙版，请点击上方「+」新建标签页并导入照片。', 'Open a new tab (+) and import a photo to use local masks.') }}</span>
  </div>
  <div v-else class="mask-panel">
    <div class="block">
      <div class="block-title">{{ t('mask.aiTitle') }}</div>
      <div class="grid2">
        <button v-for="tgt in AI_TARGETS" :key="tgt" class="chip"
                :disabled="!store.loaded || store.aiBusy !== null"
                :title="store.aiBusy === tgt ? tx('识别中…', 'Detecting…') : t(`mask.target.${tgt}` as any)"
                @click="addAiMask(tgt)">
          <Icon name="ai" :size="12" />
          {{ store.aiBusy === tgt ? tx('识别中', 'Busy…') : t(`mask.target.${tgt}` as any) }}
        </button>
      </div>
    </div>

    <div class="block">
      <div class="block-title">{{ t('mask.manualTitle') }}</div>
      <div class="grid2">
        <button v-for="item in MANUAL_KINDS" :key="item.kind" v-tip="item.tip" class="chip" @click="addMask(item.kind)">
          <Icon :name="KIND_ICON[item.kind]" :size="13" />{{ t(item.labelKey) }}
        </button>
      </div>
    </div>

    <div v-if="!store.adjustments.masks.length" class="empty">
      {{ t('mask.empty') }}
    </div>

    <div class="list">
      <div
        v-for="(m, i) in store.adjustments.masks"
        :key="i"
        class="mask-row"
        :class="{ selected: store.maskSelected === i, off: !m.enabled }"
        @click="selectMask(i)"
      >
        <div class="mask-head" @mouseenter="setMaskHover(true)" @mouseleave="setMaskHover(false)">
          <Icon :name="KIND_ICON[m.kind]" :size="13" class="kind" />
          <span class="name">{{ m.name || m.kind }}</span>
          <span v-if="m.ops?.length" class="ops-badge num" :title="tx(`含 ${m.ops.length} 个增减子区域`, `${m.ops.length} composite sub-regions`)">
            +{{ m.ops.length }}
          </span>
          <button class="mini square" :class="{ on: m.enabled }" :title="m.enabled ? tx('停用蒙版', 'Disable') : tx('启用蒙版', 'Enable')"
                  @click.stop="m.enabled = !m.enabled; notifyCommitted(true)">
            <Icon name="eye" :size="12" />
          </button>
          <button class="mini square danger" :title="t('mask.delete')" @click.stop="deleteMask(i)">
            <Icon name="close" :size="11" />
          </button>
        </div>

        <div v-if="store.maskSelected === i" class="mask-body" @click.stop>
          <div class="edit-row">
            <span class="edit-hint">{{ tx('正在编辑局部调整', 'Editing local adjustments') }}</span>
            <button class="mini" :title="tx('查看蒙版范围', 'Preview overlay')"
                    @click="revealMaskOverlay(1800)">
              <Icon name="eye" :size="11" /> {{ tx('预览', 'Peek') }}
            </button>
            <button class="mini" :class="{ on: store.maskOverlay }" title="O"
                    @click="toggleMaskOverlay()">
              {{ t('mask.showOverlay') }}
            </button>
            <button class="mini accent" title="Esc" @click="exitMaskEdit()">{{ t('crop.done') }}</button>
          </div>

          <!-- 蒙版增减操作条（添加区域 / 减去区域） -->
          <div class="op-actions">
            <button
              type="button"
              class="op-btn add"
              :class="{ on: subPickerOp === 'add' }"
              :disabled="store.aiBusy !== null"
              @click="toggleSubPicker('add')"
            >
              <span>＋</span> {{ tx('添加区域', 'Add') }}
            </button>
            <button
              type="button"
              class="op-btn sub"
              :class="{ on: subPickerOp === 'subtract' }"
              :disabled="store.aiBusy !== null"
              @click="toggleSubPicker('subtract')"
            >
              <span>－</span> {{ tx('减去区域', 'Subtract') }}
            </button>
          </div>

          <!-- 增减子区域选择面板 -->
          <div v-if="subPickerOp" class="sub-picker" :class="subPickerOp">
            <div class="sub-picker-head">
              <span>
                {{ subPickerOp === 'add'
                  ? tx('选择要添加的蒙版区域', 'Add region to this mask')
                  : tx('选择要减去的蒙版区域', 'Subtract region from this mask') }}
              </span>
              <button type="button" class="mini square" @click="subPickerOp = null">
                <Icon name="close" :size="10" />
              </button>
            </div>
            <div class="sub-picker-sec">{{ tx('手动区域', 'Manual') }}</div>
            <div class="grid2">
              <button
                v-for="item in MANUAL_KINDS"
                :key="'sub-' + item.kind"
                type="button"
                class="chip sm"
                @click="onPickManualSub(i, item.kind)"
              >
                <Icon :name="KIND_ICON[item.kind]" :size="12" />
                {{ t(item.labelKey) }}
              </button>
            </div>
            <div class="sub-picker-sec">{{ tx('AI 识别区域', 'AI Regions') }}</div>
            <div class="grid2">
              <button
                v-for="tgt in AI_TARGETS"
                :key="'sub-ai-' + tgt"
                type="button"
                class="chip sm"
                :disabled="store.aiBusy !== null"
                @click="onPickAiSub(i, tgt)"
              >
                <Icon name="ai" :size="11" />
                {{ store.aiBusy === tgt ? tx('识别中', 'Busy…') : t(`mask.target.${tgt}` as any) }}
              </button>
            </div>
            <template v-if="otherMasksFor(i).length">
              <div class="sub-picker-sec">{{ tx('从已有蒙版合并', 'Combine Existing Mask') }}</div>
              <div class="existing-list">
                <button
                  v-for="other in otherMasksFor(i)"
                  :key="'comb-' + other.idx"
                  type="button"
                  class="chip sm exist-chip"
                  @click="onCombineExisting(i, other.idx)"
                >
                  <Icon :name="KIND_ICON[other.m.kind]" :size="11" />
                  <span class="exist-name">{{ other.m.name || other.m.kind }}</span>
                </button>
              </div>
              <label class="remove-src-row">
                <input v-model="removeCombinedSource" type="checkbox" />
                <span>{{ tx('合并后删除原蒙版条目', 'Remove source mask after combining') }}</span>
              </label>
            </template>
          </div>

          <!-- 复合子区域层列表（存在增减区域时显示，点选切换画布编辑目标） -->
          <div v-if="m.ops && m.ops.length" class="sub-layers">
            <div
              class="sub-layer-item"
              :class="{ active: store.maskSubSelected === null }"
              @click="selectMaskSubRegion(i, null)"
            >
              <span class="op-pill base">{{ tx('主', 'Base') }}</span>
              <Icon :name="KIND_ICON[m.kind]" :size="11" class="kind" />
              <span class="sub-name">{{ m.name || m.kind }}</span>
            </div>
            <div
              v-for="(sub, si) in m.ops"
              :key="si"
              class="sub-layer-item"
              :class="{ active: store.maskSubSelected === si, off: !sub.enabled }"
              @click="selectMaskSubRegion(i, si)"
            >
              <button
                type="button"
                class="op-pill"
                :class="sub.op"
                :title="tx('点击切换添加/减去', 'Click to toggle Add / Subtract')"
                @click.stop="toggleMaskSubOp(i, si)"
              >
                {{ sub.op === 'add' ? '＋' : '－' }}
              </button>
              <Icon :name="KIND_ICON[sub.kind]" :size="11" class="kind" />
              <span class="sub-name">{{ sub.name || sub.kind }}</span>
              <button
                type="button"
                class="mini square"
                :class="{ on: sub.enabled }"
                :title="sub.enabled ? tx('隐藏此子区域', 'Disable region') : tx('启用此子区域', 'Enable region')"
                @click.stop="sub.enabled = !sub.enabled; maskGeometryCommitted()"
              >
                <Icon name="eye" :size="11" />
              </button>
              <button
                type="button"
                class="mini square danger"
                :title="tx('移除此子区域', 'Remove region')"
                @click.stop="deleteMaskSubRegion(i, si)"
              >
                <Icon name="close" :size="10" />
              </button>
            </div>
          </div>

          <!-- 当前激活形状的几何参数（主蒙版或选中的子区域） -->
          <template v-if="currentShape">
            <div v-if="m.ops && m.ops.length" class="active-shape-banner">
              <span>
                {{ store.maskSubSelected === null
                  ? tx('正在调整：主区域', 'Editing: Base Region')
                  : tx(`正在调整：${m.ops[store.maskSubSelected]?.op === 'add' ? '添加' : '减去'} · ${currentShape.name}`,
                       `Editing: ${m.ops[store.maskSubSelected]?.op === 'add' ? 'Add' : 'Subtract'} · ${currentShape.name}`) }}
              </span>
            </div>

            <MiniSlider v-if="currentShape.kind !== 'ai'" :label="t('mask.feather')" :hint="HINT.maskFeather"
                        :value="currentShape.feather" :min="0" :max="100"
                        :label-width="52"
                        @update:value="(v: number) => setActiveGeom('feather', v)"
                        @release="maskGeometryCommitted" />
            <div v-else class="hint-row">
              <span class="h-label">{{ t('mask.feather') }}</span>
              <span class="h-text">{{ tx('AI 像素掩码已含柔和边界', 'AI pixel mask includes soft edges') }}</span>
            </div>

            <div class="hint-row">
              <span class="h-label">{{ store.maskSubSelected === null ? t('mask.invert') : tx('子区反向', 'Sub Invert') }}</span>
              <span class="h-text">
                {{ store.maskSubSelected === null ? tx('作用于整个蒙版之外', 'Affect outside mask') : tx('反向当前子区域', 'Invert this sub-region') }}
              </span>
              <NSwitch :value="currentShape.invert" size="small" @update:value="toggleActiveInvert" />
            </div>

            <div v-if="currentShape.kind === 'ai'" class="hint-row">
              <span class="h-label">{{ tx('来源', 'Engine') }}</span>
              <span class="h-text">
                {{ currentShape.mask_png ? tx('本地 HuggingFace 模型', 'Local HuggingFace ONNX') : tx('云端网格', 'Cloud grid') }} · {{ AI_TARGET_NAMES[currentShape.ai_target as AiMaskTarget] || currentShape.ai_target }}
              </span>
            </div>

            <template v-if="currentShape.kind === 'linear'">
              <MiniSlider :label="tx('角度', 'Angle')" :hint="HINT.maskAngle" :value="linearMaskAngle(currentShape)"
                          :min="0" :max="360" :step="0.5"
                          :decimals="1" suffix="°" :label-width="52"
                          @update:value="(v: number) => setLinearMaskAngle(i, v, store.maskSubSelected)"
                          @release="maskGeometryCommitted" />
              <div class="btn-row">
                <button class="mini" title="Q" @click="setLinearMaskAngle(i, linearMaskAngle(currentShape) - 15, store.maskSubSelected)">
                  <Icon name="rotateL" :size="11" /> 15°
                </button>
                <button class="mini" title="E" @click="setLinearMaskAngle(i, linearMaskAngle(currentShape) + 15, store.maskSubSelected)">
                  <Icon name="rotateR" :size="11" /> 15°
                </button>
                <span class="h-text">{{ tx('拖橙色手柄或 Q/E 旋转', 'Drag handle or Q/E') }}</span>
              </div>
            </template>

            <template v-if="currentShape.kind === 'radial'">
              <MiniSlider :label="tx('半径', 'Radius')" :hint="HINT.maskRadius" :value="currentShape.radius"
                          :min="0.02" :max="1.5" :step="0.005"
                          :decimals="2" :label-width="52"
                          @update:value="(v: number) => setActiveGeom('radius', v)"
                          @release="maskGeometryCommitted" />
              <MiniSlider :label="tx('长宽比', 'Aspect')" :hint="HINT.maskAspect" :value="currentShape.aspect"
                          :min="0.1" :max="5" :step="0.02"
                          :decimals="2" :label-width="52"
                          @update:value="(v: number) => setActiveGeom('aspect', v)"
                          @release="maskGeometryCommitted" />
              <MiniSlider :label="tx('旋转', 'Rotate')" :hint="HINT.maskRotate" :value="currentShape.angle"
                          :min="0" :max="360" :step="0.5"
                          :decimals="0" suffix="°" :label-width="52"
                          @update:value="(v: number) => setActiveGeom('angle', v)"
                          @release="maskGeometryCommitted" />
            </template>

            <template v-if="currentShape.kind === 'brush'">
              <MiniSlider :label="t('mask.brushSize')" :hint="HINT.maskBrush" :value="currentShape.size"
                          :min="1" :max="100" :step="1"
                          :label-width="52"
                          @update:value="(v: number) => setActiveGeom('size', v)"
                          @release="maskGeometryCommitted" />
              <div class="btn-row">
                <button class="mini" @click="undoBrushStroke(i, store.maskSubSelected)">{{ t('stamp.undo') }}</button>
                <button class="mini" @click="clearBrushStrokes(i, store.maskSubSelected)">{{ t('mask.clearBrush') }}</button>
              </div>
            </template>

            <template v-if="currentShape.kind === 'polygon'">
              <div class="hint-row">
                <span class="h-label">{{ tx('顶点', 'Points') }}</span>
                <span class="h-text">{{ t('mask.polyStatus', { n: currentShape.points.length }) }}</span>
              </div>
              <div v-if="store.polyDrawing" class="btn-row wrap">
                <button class="mini accent" :disabled="currentShape.points.length < 3" @click="confirmPolygonMask()">
                  {{ t('mask.polyConfirm') }}
                </button>
                <button class="mini" :disabled="!currentShape.points.length" @click="undoPolygonPoint()">
                  {{ t('mask.polyUndo') }}
                </button>
                <button class="mini" :disabled="!currentShape.points.length" @click="clearPolygonPoints()">
                  {{ t('mask.polyClear') }}
                </button>
                <button class="mini" @click="cancelPolygonDrawing()">
                  {{ t('mask.polyCancel') }}
                </button>
              </div>
              <div v-else class="btn-row">
                <button class="mini" @click="redrawPolygonMask(i, store.maskSubSelected)">{{ t('mask.polyRedraw') }}</button>
                <span class="h-text">{{ tx('拖拽画布顶点可微调形状', 'Drag vertices on canvas to refine') }}</span>
              </div>
              <p v-if="store.polyDrawing" class="poly-tip">{{ t('mask.polyPickTip') }}</p>
            </template>
          </template>
        </div>
      </div>
    </div>

    <p v-if="store.maskSelected !== null" class="tip">
      {{ tx('可在蒙版内点击「＋添加区域 / －减去区域」组合多片蒙版；拖动画布手柄编辑，按 Esc 完成。', 'Use + Add / - Subtract to combine mask regions; drag canvas handles to refine, Esc to finish.') }}
    </p>
  </div>
</template>

<style scoped>
.mask-disabled {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 36px 14px;
  border-radius: var(--r-2);
  background: var(--surface-1);
  color: var(--text-3);
  text-align: center;
}
.mask-disabled p {
  margin: 4px 0 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-2);
}
.mask-disabled span {
  font-size: 11px;
  line-height: 1.5;
}
.mask-panel { display: flex; flex-direction: column; gap: 12px; }
.block { display: flex; flex-direction: column; gap: 6px; }
.block-title {
  font-size: 10px;
  letter-spacing: 1.1px;
  color: var(--text-3);
  text-transform: uppercase;
}
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 26px;
  border: 0;
  border-radius: var(--r-1);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.14s var(--ease), color 0.14s var(--ease);
}
.chip.sm { height: 24px; font-size: 10.5px; }
.chip:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
.chip:disabled { opacity: 0.35; cursor: default; }

.empty {
  padding: 10px 12px;
  border-radius: var(--r-2);
  background: var(--surface-1);
  font-size: 11px;
  line-height: 1.65;
  color: var(--text-3);
}

.list { display: flex; flex-direction: column; gap: 6px; }
.mask-row {
  border-radius: var(--r-2);
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--line);
  padding: 7px 9px;
  cursor: pointer;
  transition: box-shadow 0.14s var(--ease), background 0.14s var(--ease);
}
.mask-row:hover { background: var(--surface-hover); }
.mask-row.selected { box-shadow: inset 0 0 0 1px var(--accent-line); background: var(--accent-soft); }
.mask-row.off .name, .mask-row.off .kind { opacity: 0.45; }
.mask-head { display: flex; align-items: center; gap: 6px; }
.kind { color: var(--text-2); flex: none; }
.name {
  flex: 1;
  font-size: 12px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ops-badge {
  padding: 1px 5px;
  border-radius: 99px;
  font-size: 10px;
  font-weight: 600;
  background: var(--surface-2);
  color: var(--accent-text);
  border: 1px solid var(--accent-line);
}
.mask-body {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 5px;
  cursor: default;
}
.edit-row { display: flex; align-items: center; gap: 5px; margin-bottom: 2px; }
.edit-hint { flex: 1; font-size: 10.5px; color: var(--text-3); }
.mini.accent { background: var(--accent-soft); color: var(--accent-text); }
.mini.accent:hover { background: var(--surface-3); color: var(--text); }

/* 增减操作条 */
.op-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.op-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 25px;
  border-radius: var(--r-1);
  border: 1px solid var(--line-2);
  background: var(--surface-1);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.14s var(--ease);
}
.op-btn.add:hover, .op-btn.add.on {
  background: rgba(22, 163, 74, 0.18);
  border-color: rgba(34, 197, 94, 0.55);
  color: var(--success);
}
.op-btn.sub:hover, .op-btn.sub.on {
  background: rgba(220, 38, 38, 0.16);
  border-color: rgba(248, 113, 113, 0.55);
  color: var(--danger);
}

.sub-picker {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border-radius: var(--r-2);
  background: var(--well);
  border: 1px solid var(--line-2);
}
.sub-picker.add { border-color: rgba(34, 197, 94, 0.45); }
.sub-picker.subtract { border-color: rgba(248, 113, 113, 0.45); }
.sub-picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  font-weight: 600;
  color: var(--text);
}
.sub-picker-sec {
  font-size: 10px;
  color: var(--text-3);
  margin-top: 2px;
}
.existing-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.exist-chip {
  padding: 0 8px;
  max-width: 100%;
}
.exist-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.remove-src-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  color: var(--text-3);
  cursor: pointer;
}

/* 复合子区域层列表 */
.sub-layers {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 6px;
  border-radius: var(--r-2);
  background: var(--well);
  border: 1px solid var(--line);
}
.sub-layer-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 6px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.13s var(--ease);
}
.sub-layer-item:hover { background: var(--surface-1); }
.sub-layer-item.active {
  background: var(--accent-soft);
  box-shadow: inset 0 0 0 1px var(--accent-line);
}
.sub-layer-item.off .sub-name { opacity: 0.45; text-decoration: line-through; }
.sub-name {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.op-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 18px;
  padding: 0 5px;
  border-radius: 5px;
  border: 1px solid var(--line-2);
  font-size: 10px;
  font-weight: 700;
  cursor: pointer;
  flex: none;
}
.op-pill.base {
  background: var(--surface-2);
  color: var(--text-2);
  cursor: default;
}
.op-pill.add {
  background: rgba(22, 163, 74, 0.2);
  border-color: rgba(34, 197, 94, 0.5);
  color: var(--success);
}
.op-pill.subtract {
  background: rgba(220, 38, 38, 0.18);
  border-color: rgba(248, 113, 113, 0.5);
  color: var(--danger);
}
.active-shape-banner {
  font-size: 10.5px;
  font-weight: 600;
  color: var(--accent-text);
  padding: 2px 0;
}

.hint-row { display: flex; align-items: center; gap: 8px; height: 24px; }
.h-label { width: 52px; flex: none; font-size: 11px; color: var(--text-2); }
.h-text { flex: 1; font-size: 10.5px; color: var(--text-3); }
.btn-row { display: flex; align-items: center; gap: 6px; padding: 2px 0; }
.btn-row.wrap { flex-wrap: wrap; }
.poly-tip { margin: 4px 0 0; font-size: 10px; line-height: 1.5; color: var(--accent-text); }
.tip { margin: 4px 0 0; font-size: 10.5px; line-height: 1.65; color: var(--text-3); }
</style>
