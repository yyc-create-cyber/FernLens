"""FernLens 视频处理与 3D LUT 引擎。

功能：
- .cube 1D/3D LUT 解析与三线性插值应用（实时预览 + 视频烧入）
- 将当前调色参数导出为标准 33³ .cube 3D LUT
- 视频导入探测、任意时间戳抽帧、缩略图生成
- 视频截切（Trim）与多段视频合并（Merge）
- 视频全帧渲染烧入当前调色与 3D LUT（优先 ffmpeg 保留音频与 H.264，缺失时自动回退 OpenCV mp4v）
"""
from __future__ import annotations

from dataclasses import dataclass, field
import itertools
import os
import shutil
import subprocess
import uuid

import cv2
import numpy as np

import core

VIDEO_EXTENSIONS = (
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mpg", ".mpeg",
)

_FFMPEG_BIN: str | None = shutil.which("ffmpeg")


def has_ffmpeg() -> bool:
    return bool(_FFMPEG_BIN)


# ======================================================================
# 1. .cube 3D LUT 解析、应用与导出
# ======================================================================

@dataclass
class Lut3D:
    name: str
    size: int
    table: np.ndarray              # shape (N, N, N, 3) float32，索引顺序 [r, g, b]，值域 [0, 1]
    domain_min: np.ndarray = field(default_factory=lambda: np.zeros(3, np.float32))
    domain_max: np.ndarray = field(default_factory=lambda: np.ones(3, np.float32))


def parse_cube_lut(text: str, name: str = "Custom LUT") -> Lut3D:
    """解析标准 Adobe / DaVinci Resolve .cube 文件（支持 3D 与 1D LUT）。"""
    title = name
    size_3d = 0
    size_1d = 0
    domain_min = np.zeros(3, np.float32)
    domain_max = np.ones(3, np.float32)
    rows: list[tuple[float, float, float]] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        upper = line.upper()
        if upper.startswith("TITLE"):
            t = line[5:].strip().strip('"').strip("'")
            if t:
                title = t
            continue
        if upper.startswith("LUT_3D_SIZE"):
            parts = line.split()
            if len(parts) >= 2:
                size_3d = int(parts[1])
                if size_3d < 2 or size_3d > 129:
                    raise ValueError(f"LUT_3D_SIZE 超出支持范围 (2..129)：{size_3d}")
            continue
        if upper.startswith("LUT_1D_SIZE"):
            parts = line.split()
            if len(parts) >= 2:
                size_1d = int(parts[1])
                if size_1d < 2 or size_1d > 65536:
                    raise ValueError(f"LUT_1D_SIZE 超出支持范围 (2..65536)：{size_1d}")
            continue
        if upper.startswith("DOMAIN_MIN"):
            parts = line.split()
            if len(parts) >= 4:
                domain_min = np.array([float(parts[1]), float(parts[2]), float(parts[3])], np.float32)
            continue
        if upper.startswith("DOMAIN_MAX"):
            parts = line.split()
            if len(parts) >= 4:
                domain_max = np.array([float(parts[1]), float(parts[2]), float(parts[3])], np.float32)
            continue
        if upper.startswith("LUT_3D_INPUT_RANGE") or upper.startswith("LUT_1D_INPUT_RANGE"):
            parts = line.split()
            if len(parts) >= 3:
                domain_min = np.full(3, float(parts[1]), np.float32)
                domain_max = np.full(3, float(parts[2]), np.float32)
            continue
        parts = line.split()
        if len(parts) >= 3:
            try:
                r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
                if np.isfinite(r) and np.isfinite(g) and np.isfinite(b):
                    rows.append((r, g, b))
            except ValueError:
                continue

    if not (np.all(np.isfinite(domain_min)) and np.all(np.isfinite(domain_max))):
        raise ValueError(".cube LUT 域范围包含无效数值")

    if size_3d > 1:
        expected = size_3d ** 3
        if len(rows) < expected:
            raise ValueError(f".cube 3D LUT 数据不完整：需要 {expected} 行，实际 {len(rows)} 行")
        arr = np.asarray(rows[:expected], dtype=np.float32)
        # .cube 规范：R 变化最快，其次 G，最后 B -> reshape(B, G, R, 3) -> transpose(R, G, B, 3)
        table = np.ascontiguousarray(
            arr.reshape(size_3d, size_3d, size_3d, 3).transpose(2, 1, 0, 3)
        )
        lut_name = title if title and title != "Custom LUT" else (name or title)
        return Lut3D(
            name=lut_name,
            size=size_3d,
            table=np.clip(table, 0.0, 1.0),
            domain_min=domain_min,
            domain_max=domain_max,
        )

    if size_1d > 1:
        if len(rows) < size_1d:
            raise ValueError(f".cube 1D LUT 数据不完整：需要 {size_1d} 行，实际 {len(rows)} 行")
        arr = np.clip(np.asarray(rows[:size_1d], dtype=np.float32), 0.0, 1.0)
        # 转换为 33³ 3D LUT 以便统一三线性插值管线
        n = 33
        grid = np.linspace(0.0, 1.0, n, dtype=np.float32)
        src_x = np.linspace(0.0, 1.0, size_1d, dtype=np.float32)
        r_map = np.interp(grid, src_x, arr[:, 0]).astype(np.float32)
        g_map = np.interp(grid, src_x, arr[:, 1]).astype(np.float32)
        b_map = np.interp(grid, src_x, arr[:, 2]).astype(np.float32)
        rr, gg, bb = np.meshgrid(r_map, g_map, b_map, indexing="ij")
        table = np.ascontiguousarray(np.stack([rr, gg, bb], axis=-1))
        lut_name = title if title and title != "Custom LUT" else (name or title)
        return Lut3D(
            name=lut_name,
            size=n,
            table=table,
            domain_min=domain_min,
            domain_max=domain_max,
        )

    raise ValueError("无法识别 .cube LUT 格式（缺少 LUT_3D_SIZE 或 LUT_1D_SIZE）")


def apply_lut3d_rgb8(rgb8: np.ndarray, lut: Lut3D | None, strength: float = 1.0) -> np.ndarray:
    """对 uint8 RGB 图像应用 3D LUT（矢量化三线性插值），strength ∈ [0, 1]。"""
    if lut is None or strength <= 0.0:
        return rgb8
    k = float(np.clip(strength, 0.0, 1.0))
    n = lut.size
    table = lut.table
    # sRGB [0, 1] 映射到 LUT 域
    f = rgb8.astype(np.float32) * np.float32(1.0 / 255.0)
    span = np.maximum(lut.domain_max - lut.domain_min, np.float32(1e-6))
    u = np.clip((f - lut.domain_min) / span, 0.0, 1.0) * np.float32(n - 1)

    r0 = np.floor(u[..., 0]).astype(np.int32)
    g0 = np.floor(u[..., 1]).astype(np.int32)
    b0 = np.floor(u[..., 2]).astype(np.int32)
    r1 = np.minimum(r0 + 1, n - 1)
    g1 = np.minimum(g0 + 1, n - 1)
    b1 = np.minimum(b0 + 1, n - 1)

    dr = (u[..., 0] - r0)[..., None]
    dg = (u[..., 1] - g0)[..., None]
    db = (u[..., 2] - b0)[..., None]

    c000 = table[r0, g0, b0]
    c100 = table[r1, g0, b0]
    c010 = table[r0, g1, b0]
    c110 = table[r1, g1, b0]
    c001 = table[r0, g0, b1]
    c101 = table[r1, g0, b1]
    c011 = table[r0, g1, b1]
    c111 = table[r1, g1, b1]

    c00 = c000 + (c100 - c000) * dr
    c10 = c010 + (c110 - c010) * dr
    c01 = c001 + (c101 - c001) * dr
    c11 = c011 + (c111 - c011) * dr

    c0 = c00 + (c10 - c00) * dg
    c1 = c01 + (c11 - c01) * dg
    mapped = c0 + (c1 - c0) * db

    if k < 0.9999:
        out = f * np.float32(1.0 - k) + mapped * np.float32(k)
    else:
        out = mapped
    return np.clip(np.rint(out * np.float32(255.0)), 0, 255).astype(np.uint8)


def export_adjustments_to_cube(
    params: core.Adjustments,
    size: int = 33,
    title: str = "FernLens Grade",
    extra_lut: Lut3D | None = None,
    lut_strength: float = 1.0,
) -> str:
    """将当前全局调色参数（+可选已加载 LUT）烘焙为标准 .cube 3D LUT 文本。"""
    n = int(np.clip(size, 9, 65))
    grid = np.linspace(0.0, 1.0, n, dtype=np.float32)
    # 排列为 (n*n, n, 3)，遵循 .cube 顺序：B 最慢，G 次之，R 最快
    bb, gg, rr = np.meshgrid(grid, grid, grid, indexing="ij")
    cube_srgb = np.stack([rr, gg, bb], axis=-1).reshape(n * n, n, 3)
    cube_lin = core.to_linear(cube_srgb)

    p = params.copy()
    p.masks = []
    # 空间滤波与颗粒不能表达在纯颜色 3D LUT 中，烘焙时置 0
    p.clarity = 0.0
    p.denoise = 0.0
    p.denoise_color = 0.0
    p.grain = 0.0
    p.sharpen = 0.0
    p.dehaze = 0.0

    rgb8 = core.process_linear(p, cube_lin)
    if extra_lut is not None and lut_strength > 0.0:
        rgb8 = apply_lut3d_rgb8(rgb8, extra_lut, lut_strength)
    out = rgb8.reshape(-1, 3).astype(np.float32) / 255.0

    safe_title = str(title or "FernLens Grade").replace("\r", " ").replace("\n", " ").replace('"', "'")
    lines = [
        f'TITLE "{safe_title}"',
        f"LUT_3D_SIZE {n}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    lines.extend(f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in out)
    return "\n".join(lines) + "\n"


# ======================================================================
# 2. 视频素材数据结构与图库
# ======================================================================

@dataclass
class VideoAsset:
    id: int
    name: str
    path: str
    width: int
    height: int
    fps: float
    frame_count: int
    duration: float
    trim_start: float = 0.0
    trim_end: float = 0.0
    current_time: float = 0.0
    thumb_jpeg: bytes = b""
    temp_file: bool = False
    serial: int = 1

    def to_summary(self, current: bool = False) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "width": int(self.width),
            "height": int(self.height),
            "fps": round(float(self.fps), 3),
            "frame_count": int(self.frame_count),
            "duration": round(float(self.duration), 3),
            "trim_start": round(float(self.trim_start), 3),
            "trim_end": round(float(self.trim_end), 3),
            "current_time": round(float(self.current_time), 3),
            "serial": int(self.serial),
            "current": bool(current),
        }


class VideoLibrary:
    """单个标签页内的视频片段集合（展示在下方胶卷条）。"""

    def __init__(self):
        self.entries: list[VideoAsset] = []
        self._ids = itertools.count(1)
        self.current_id: int | None = None

    def next_id(self) -> int:
        return next(self._ids)

    def add(self, asset: VideoAsset) -> int:
        self.entries.append(asset)
        self.current_id = asset.id
        return asset.id

    def get(self, vid: int | None) -> VideoAsset | None:
        if vid is None:
            return None
        for e in self.entries:
            if e.id == vid:
                return e
        return None

    def current(self) -> VideoAsset | None:
        return self.get(self.current_id)

    def remove(self, vid: int) -> VideoAsset | None:
        idx = next((i for i, e in enumerate(self.entries) if e.id == vid), -1)
        if idx < 0:
            return self.current()
        removed = self.entries.pop(idx)
        _safe_unlink(removed)
        if not self.entries:
            self.current_id = None
            return None
        if self.current_id == vid:
            self.current_id = self.entries[min(idx, len(self.entries) - 1)].id
        return self.current()

    def clear(self) -> None:
        for e in self.entries:
            _safe_unlink(e)
        self.entries.clear()
        self.current_id = None

    def listing(self) -> list[dict]:
        return [e.to_summary(current=(e.id == self.current_id)) for e in self.entries]


def _safe_unlink(asset: VideoAsset) -> None:
    if asset.temp_file and asset.path and os.path.exists(asset.path):
        try:
            os.remove(asset.path)
        except OSError:
            pass


# ======================================================================
# 3. 探测、抽帧、截切、合并与 LUT 烧入导出
# ======================================================================

def _encode_thumb(rgb8: np.ndarray) -> bytes:
    small = core.downscale_max_edge(rgb8, 240)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, 82])
    return buf.tobytes() if ok else b""


def probe_video(path: str, vid: int, name: str = "", temp_file: bool = False) -> tuple[VideoAsset, np.ndarray]:
    """探测视频元数据并返回 (VideoAsset, 首帧 RGB uint8)。"""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise ValueError(f"无法打开视频文件：{path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not np.isfinite(fps) or fps <= 0.1 or fps > 240.0:
            fps = 24.0
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        ret, bgr = cap.read()
        if not ret or bgr is None:
            raise ValueError(f"无法读取视频帧：{path}")
        first_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = first_rgb.shape[:2]
        if frame_count <= 0:
            # 某些容器缺少总帧数头信息，快速计数
            cnt = 1
            while cap.read()[0]:
                cnt += 1
            frame_count = cnt
        duration = max(frame_count / fps, 1.0 / fps)

        # 缩略图取第 10% 帧（避免纯黑片头），失败回退首帧
        thumb_rgb = first_rgb
        if frame_count > 10:
            cap.set(cv2.CAP_PROP_POS_FRAMES, min(frame_count - 1, max(1, frame_count // 10)))
            ok_t, bgr_t = cap.read()
            if ok_t and bgr_t is not None:
                thumb_rgb = cv2.cvtColor(bgr_t, cv2.COLOR_BGR2RGB)
    finally:
        cap.release()

    display_name = name or os.path.splitext(os.path.basename(path))[0] or f"视频 {vid}"
    asset = VideoAsset(
        id=vid,
        name=display_name,
        path=path,
        width=int(w),
        height=int(h),
        fps=float(fps),
        frame_count=int(frame_count),
        duration=float(duration),
        trim_start=0.0,
        trim_end=float(duration),
        current_time=0.0,
        thumb_jpeg=_encode_thumb(thumb_rgb),
        temp_file=temp_file,
    )
    return asset, first_rgb


def read_frame_at(asset: VideoAsset, time_sec: float) -> tuple[np.ndarray, float, int]:
    """按秒定位并读取单帧，返回 (rgb8, 实际秒数, 帧索引)。"""
    t = float(np.clip(time_sec, 0.0, max(0.0, asset.duration - 1.0 / max(asset.fps, 1.0))))
    frame_idx = int(np.clip(round(t * asset.fps), 0, max(0, asset.frame_count - 1)))
    cap = cv2.VideoCapture(asset.path)
    if not cap.isOpened():
        raise ValueError(f"无法读取视频：{asset.name}")
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, bgr = cap.read()
        if not ret or bgr is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, bgr = cap.read()
            frame_idx = 0
        if not ret or bgr is None:
            raise ValueError(f"读取视频帧失败：{asset.name}")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        actual_t = frame_idx / max(asset.fps, 1.0)
        return rgb, actual_t, frame_idx
    finally:
        cap.release()


def _fit_frame(frame_bgr: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """将不同分辨率的片段等比缩放并居中黑边填充到目标尺寸。"""
    h, w = frame_bgr.shape[:2]
    if w == target_w and h == target_h:
        return frame_bgr
    scale = min(target_w / max(w, 1), target_h / max(h, 1))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = cv2.resize(frame_bgr, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
    y0 = (target_h - nh) // 2
    x0 = (target_w - nw) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    return canvas


def _even(n: int) -> int:
    return max(2, int(n) - (int(n) % 2))


def _transcode_ffmpeg(raw_video: str, out_path: str, audio_src: str | None = None,
                      audio_ss: float = 0.0, audio_dur: float = 0.0) -> bool:
    """如系统存在 ffmpeg，把临时 mp4 转码为高兼容性 H.264（并可选保留原视频音频）。"""
    if not _FFMPEG_BIN:
        return False
    cmd = [_FFMPEG_BIN, "-y", "-i", raw_video]
    if audio_src and os.path.exists(audio_src):
        if audio_ss > 0:
            cmd += ["-ss", f"{audio_ss:.3f}"]
        if audio_dur > 0:
            cmd += ["-t", f"{audio_dur:.3f}"]
        cmd += ["-i", audio_src, "-map", "0:v:0", "-map", "1:a?", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "18",
            "-movflags", "+faststart", out_path]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        return res.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception:
        return False


def trim_video_clip(
    asset: VideoAsset,
    start_sec: float,
    end_sec: float,
    out_dir: str,
    new_id: int,
    new_name: str = "",
) -> tuple[VideoAsset, np.ndarray]:
    """截切视频片段 [start_sec, end_sec]，生成新视频文件并探测返回。"""
    s = float(np.clip(start_sec, 0.0, max(0.0, asset.duration - 0.05)))
    e = float(np.clip(end_sec, s + 0.05, asset.duration))
    if e - s < 0.04:
        raise ValueError("截切时长过短（至少 0.05 秒）")

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"trim_{uuid.uuid4().hex[:10]}.mp4")

    # 优先 ffmpeg（保留音频且画质好）
    if _FFMPEG_BIN:
        cmd = [
            _FFMPEG_BIN, "-y",
            "-ss", f"{s:.3f}", "-to", f"{e:.3f}",
            "-i", asset.path,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "18",
            "-c:a", "aac", "-movflags", "+faststart", out_path,
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
            if res.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                label = new_name or f"{asset.name} (截切)"
                return probe_video(out_path, new_id, name=label, temp_file=True)
        except Exception:
            pass

    # OpenCV 回退（帧精确截切）
    cap = cv2.VideoCapture(asset.path)
    if not cap.isOpened():
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        raise ValueError(f"无法打开源视频：{asset.name}")
    f0 = int(np.clip(round(s * asset.fps), 0, max(0, asset.frame_count - 1)))
    f1 = int(np.clip(round(e * asset.fps), f0 + 1, max(f0 + 1, asset.frame_count)))
    tw, th = _even(asset.width), _even(asset.height)
    writer = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*"mp4v"), asset.fps, (tw, th))
    if not writer.isOpened():
        cap.release()
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        raise RuntimeError("无法创建视频写入器")
    written = 0
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, f0)
        for _ in range(f0, f1):
            ret, frame = cap.read()
            if not ret or frame is None:
                break
            writer.write(_fit_frame(frame, tw, th))
            written += 1
    except Exception:
        writer.release()
        cap.release()
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        raise
    finally:
        cap.release()
        writer.release()

    if written == 0:
        if os.path.exists(out_path):
            os.remove(out_path)
        raise ValueError("截切区间内未读取到有效视频帧")
    label = new_name or f"{asset.name} (截切)"
    return probe_video(out_path, new_id, name=label, temp_file=True)


def _iter_resampled_frames(cap, f0: int, f1: int, src_fps: float, dst_fps: float):
    """读取 [f0, f1) 帧，当源/目标帧率不同时按时间轴最近邻重采样，避免变速。"""
    cap.set(cv2.CAP_PROP_POS_FRAMES, f0)
    count = max(0, f1 - f0)
    if count == 0:
        return
    if src_fps <= 0 or dst_fps <= 0 or abs(src_fps - dst_fps) < 0.01:
        for _ in range(count):
            ret, frame = cap.read()
            if not ret or frame is None:
                break
            yield frame
        return
    duration = count / src_fps
    out_n = max(1, int(round(duration * dst_fps)))
    cur_idx = -1
    cur_frame = None
    for k in range(out_n):
        target_idx = min(count - 1, int(round((k / dst_fps) * src_fps)))
        while cur_idx < target_idx:
            ret, frame = cap.read()
            if not ret or frame is None:
                return
            cur_frame = frame
            cur_idx += 1
        if cur_frame is not None:
            yield cur_frame


def merge_video_clips(
    assets: list[VideoAsset],
    out_dir: str,
    new_id: int,
    new_name: str = "",
) -> tuple[VideoAsset, np.ndarray]:
    """将多段视频按顺序合并为一段（各自遵守其截切起止范围，自动适配分辨率与帧率）。"""
    if len(assets) < 2:
        raise ValueError("至少需要选择 2 段视频进行合并")

    os.makedirs(out_dir, exist_ok=True)
    first = assets[0]
    tw, th = _even(first.width), _even(first.height)
    fps = float(first.fps or 24.0)
    raw_path = os.path.join(out_dir, f"merge_raw_{uuid.uuid4().hex[:10]}.mp4")
    final_path = os.path.join(out_dir, f"merge_{uuid.uuid4().hex[:10]}.mp4")

    writer = cv2.VideoWriter(raw_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (tw, th))
    if not writer.isOpened():
        raise RuntimeError("无法创建合并视频写入器")

    total_written = 0
    try:
        for clip in assets:
            cap = cv2.VideoCapture(clip.path)
            if not cap.isOpened():
                raise ValueError(f"无法打开视频片段：{clip.name}")
            try:
                src_fps = float(clip.fps or fps)
                f0 = int(np.clip(round(clip.trim_start * src_fps), 0, max(0, clip.frame_count - 1)))
                f1 = int(np.clip(round(clip.trim_end * src_fps), f0 + 1, max(f0 + 1, clip.frame_count)))
                for frame in _iter_resampled_frames(cap, f0, f1, src_fps, fps):
                    writer.write(_fit_frame(frame, tw, th))
                    total_written += 1
            finally:
                cap.release()
    except Exception:
        writer.release()
        try:
            if os.path.exists(raw_path):
                os.remove(raw_path)
        except OSError:
            pass
        raise
    finally:
        writer.release()

    if total_written == 0:
        if os.path.exists(raw_path):
            os.remove(raw_path)
        raise ValueError("合并失败：未读取到有效视频帧")

    if _transcode_ffmpeg(raw_path, final_path):
        try:
            os.remove(raw_path)
        except OSError:
            pass
        out_path = final_path
    else:
        os.replace(raw_path, final_path)
        out_path = final_path

    label = new_name or f"合并视频 ({len(assets)}段)"
    return probe_video(out_path, new_id, name=label, temp_file=True)


def export_graded_video(
    assets: list[VideoAsset],
    params: core.Adjustments,
    out_path: str,
    lut: Lut3D | None = None,
    lut_strength: float = 1.0,
    on_progress=None,
    should_cancel=None,
) -> str:
    """将当前调色参数 + 3D LUT 逐帧烧入视频并导出为 .mp4。"""
    if not assets:
        raise ValueError("没有可导出的视频片段")

    first = assets[0]
    tw, th = _even(first.width), _even(first.height)
    fps = float(first.fps or 24.0)

    # 视频编辑不使用蒙版
    grade_params = params.copy()
    grade_params.masks = []
    need_grade = not grade_params.is_default()
    use_lut = lut is not None and lut_strength > 0.0

    # 预计算总帧数用于进度条
    ranges: list[tuple[VideoAsset, int, int, float]] = []
    total_frames = 0
    for clip in assets:
        src_fps = float(clip.fps or fps)
        f0 = int(np.clip(round(clip.trim_start * src_fps), 0, max(0, clip.frame_count - 1)))
        f1 = int(np.clip(round(clip.trim_end * src_fps), f0 + 1, max(f0 + 1, clip.frame_count)))
        ranges.append((clip, f0, f1, src_fps))
        est_dur = max(1, f1 - f0) / max(src_fps, 1e-3)
        total_frames += max(1, int(round(est_dur * fps)))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    raw_tmp = f"{out_path}.{uuid.uuid4().hex[:8]}.raw.mp4"
    writer = cv2.VideoWriter(raw_tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, (tw, th))
    if not writer.isOpened():
        raise RuntimeError(f"无法创建导出视频：{out_path}")

    done = 0
    try:
        for clip, f0, f1, src_fps in ranges:
            cap = cv2.VideoCapture(clip.path)
            if not cap.isOpened():
                raise ValueError(f"无法打开视频片段：{clip.name}")
            try:
                for bgr in _iter_resampled_frames(cap, f0, f1, src_fps, fps):
                    if should_cancel is not None and should_cancel():
                        raise core.CancelledError("导出已取消")
                    bgr = _fit_frame(bgr, tw, th)
                    if need_grade or use_lut:
                        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                        if need_grade:
                            rgb = core.process(grade_params, rgb)
                        if use_lut:
                            rgb = apply_lut3d_rgb8(rgb, lut, lut_strength)
                        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                    writer.write(bgr)
                    done += 1
                    if on_progress is not None and (done % 4 == 0 or done == total_frames):
                        on_progress(done, total_frames)
            finally:
                cap.release()
    except Exception:
        writer.release()
        if os.path.exists(raw_tmp):
            try:
                os.remove(raw_tmp)
            except OSError:
                pass
        raise
    else:
        writer.release()

    if done == 0:
        if os.path.exists(raw_tmp):
            os.remove(raw_tmp)
        raise ValueError("导出失败：未写入任何视频帧")

    # 若有 ffmpeg 且为单段导出，自动合并原视频音频并转码 H.264
    audio_src = assets[0].path if len(assets) == 1 else None
    audio_ss = assets[0].trim_start if len(assets) == 1 else 0.0
    audio_dur = max(0.0, assets[0].trim_end - assets[0].trim_start) if len(assets) == 1 else 0.0
    if _transcode_ffmpeg(raw_tmp, out_path, audio_src=audio_src, audio_ss=audio_ss, audio_dur=audio_dur):
        try:
            os.remove(raw_tmp)
        except OSError:
            pass
    else:
        os.replace(raw_tmp, out_path)

    if on_progress is not None:
        on_progress(total_frames, total_frames)
    return out_path
