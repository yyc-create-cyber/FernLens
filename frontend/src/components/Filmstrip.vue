<script setup lang="ts">
/** 底部胶卷条：统一展示当前标签页已导入的全部素材（照片或视频片段）。
 *  无素材时不占空间；点击切换当前素材，✕ 从当前标签页移除。 */
import { useEditor, selectImage, removeImage, selectVideo, removeVideo } from '@/stores/editor'
import { thumbUrl, videoThumbUrl } from '@/api/client'
import { tx } from '@/lib/i18n'
import Icon from '@/components/Icon'

const store = useEditor()

function fmtDur(sec: number): string {
  const s = Math.max(0, Math.round(sec || 0))
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`
}
</script>

<template>
  <div v-if="store.library.length || store.videoLibrary.length" class="filmstrip">
    <div class="rail">
      <!-- 照片素材 -->
      <template v-if="store.mediaType !== 'video'">
        <div
          v-for="img in store.library"
          :key="`img-${img.id}`"
          class="cell"
          :class="{ current: img.current }"
          :title="`${img.name}（${img.width}×${img.height}）${tx('点击切换', 'Click to switch')}`"
          @click="selectImage(img.id)"
        >
          <img :src="thumbUrl(img.id, img.serial)" :alt="img.name" draggable="false" />
          <span class="label">{{ img.name }}</span>
          <button class="del" :title="tx('从图库移除', 'Remove')" @click.stop="removeImage(img.id)">
            <Icon name="close" :size="10" />
          </button>
        </div>
      </template>

      <!-- 视频素材 -->
      <template v-else>
        <div
          v-for="vid in store.videoLibrary"
          :key="`vid-${vid.id}`"
          class="cell video-cell"
          :class="{ current: vid.id === store.currentVideoId }"
          :title="`${vid.name}（${vid.width}×${vid.height}, ${fmtDur(vid.duration)}）${tx('点击切换', 'Click to switch')}`"
          @click="selectVideo(vid.id)"
        >
          <img :src="videoThumbUrl(vid.id, vid.serial)" :alt="vid.name" draggable="false" />
          <span class="vid-badge num">
            <Icon name="film" :size="9" />
            {{ fmtDur(vid.duration) }}
          </span>
          <span class="label">{{ vid.name }}</span>
          <button class="del" :title="tx('移除视频片段', 'Remove clip')" @click.stop="removeVideo(vid.id)">
            <Icon name="close" :size="10" />
          </button>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.filmstrip {
  flex: none;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  background: var(--glass-bg);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border-top: 1px solid var(--line);
}
.rail {
  display: flex;
  gap: 9px;
  overflow-x: auto;
  overflow-y: hidden;
  padding: 3px 0;
  min-width: 0;
}
.cell {
  position: relative;
  flex: none;
  width: 88px;
  height: 62px;
  border-radius: var(--r-1);
  overflow: hidden;
  background: var(--well);
  box-shadow: inset 0 0 0 1px var(--line);
  cursor: pointer;
  transition: box-shadow 0.16s var(--ease), transform 0.16s var(--ease);
}
.cell.video-cell {
  width: 104px;
}
.cell:hover {
  transform: translateY(-2px);
  box-shadow: inset 0 0 0 1px var(--line-2), 0 6px 14px rgba(0, 0, 0, 0.25);
}
.cell.current {
  box-shadow: inset 0 0 0 1px var(--accent), 0 0 0 2px var(--accent-soft),
              0 6px 14px rgba(0, 0, 0, 0.25);
}
.cell.current::after {
  content: "";
  position: absolute;
  inset: 0;
  pointer-events: none;
  box-shadow: inset 0 0 18px var(--accent-soft);
}
.cell img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  user-select: none;
}
.vid-badge {
  position: absolute;
  top: 3px;
  left: 3px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(6, 7, 10, 0.74);
  color: #f1f5f9;
  font-size: 9px;
  line-height: 1.3;
  pointer-events: none;
}
.label {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 8px 5px 3px;
  font-size: 9.5px;
  color: #dfe2e8;
  background: linear-gradient(180deg, rgba(6, 7, 10, 0), rgba(6, 7, 10, 0.85));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  opacity: 0;
  transition: opacity 0.14s var(--ease);
  pointer-events: none;
}
.cell:hover .label,
.cell.current .label { opacity: 1; }
.del {
  position: absolute;
  top: 3px;
  right: 3px;
  width: 16px;
  height: 16px;
  border: 0;
  border-radius: 5px;
  background: rgba(6, 7, 10, 0.7);
  color: #b9bec8;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.14s var(--ease), color 0.14s var(--ease);
}
.cell:hover .del { opacity: 1; }
.del:hover { color: var(--danger); }
</style>
