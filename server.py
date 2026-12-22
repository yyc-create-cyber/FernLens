"""FernLens 本地服务端：把 core.py 的处理流水线暴露为 HTTP / WebSocket API。

架构：
- 参数即文档：完整 Adjustments JSON 随每次渲染请求由客户端发来，服务端对参数无状态；
  服务端只持有文档像素状态（源图 / 仿制图章工作副本 / 数据版本号）。
- REST 负责一切"变更"（打开/保存/图章/几何/自动调色），WebSocket 只回传渲染帧。
- 帧协议（二进制）：[uint32 BE rid][uint8 kind 0=preview 1=full][JPEG bytes]。
- 任务循环语义：
  普通任务最新覆盖、urgent（保存）独立槽位、线性光缓存按（数据源, 版本号）失效、
  协作取消只在停服时触发。FERNLENS_SYNC=1 时在提交线程内同步执行（测试用）。
- 请求 id（rid）由客户端生成并随任务透传回帧头，客户端按 rid 丢弃过期帧；
  保存另用服务端自增的 save id 关联渲染结果与目标路径。

启动：python server.py [--port N] [--token XXX] [--no-auth]
就绪后向 stdout 打印一行：FERNLENS_SERVER_READY http://127.0.0.1:<port> token=<token>
"""
from __future__ import annotations

import argparse
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import dataclasses
import importlib.util
import io
import itertools
import json
import math
import os
import secrets
import socket
import struct
import sys
import tempfile
import threading
import traceback
import uuid
from typing import Callable

import cv2
import numpy as np
from fastapi import (Depends, FastAPI, File, Form, Header, HTTPException, Query,
                     UploadFile, WebSocket, WebSocketDisconnect)
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from core import (Adjustments, CancelledError, GRADING_RANGES, HIST_BINS,
                  MaskAdjustments, MaskOpItem, MaskState, PickerState, WheelState,
                  apply_depth_of_field, copy_patch, crop_rotate,
                  depth_focus_preview, downscale_max_edge, flip_image, hue_degrees,
                  is_pure_black_or_white, linear_histograms, norm_rect_px,
                  process_linear, remap_mask_geometry, remap_masks_flip,
                  remap_masks_rot90, rgb8_to_linear_mt, rotate90, sample_patch,
                  stamp_brush)
import ai_providers
import auto
import core
import gpu
import segment
import video_ops

try:
    import rawpy
except ImportError:        # 与旧版一致：rawpy 可选，缺失只是打不开 RAW
    rawpy = None

_HAS_PYOPENCL = importlib.util.find_spec("pyopencl") is not None

# RAW 扩展名列表
RAW_EXTENSIONS = (".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf",
                  ".sr2", ".raw", ".rw2", ".raf", ".orf", ".pef", ".ptx", ".x3f",
                  ".r3d", ".fff", ".erf", ".kdc", ".dcr", ".mef", ".mos", ".mrw")

PREVIEW = "preview"
FULL = "full"
SYNC_MODE = (os.environ.get("FERNLENS_SYNC") or os.environ.get("PHOTOLAB_SYNC")) == "1"
_FRAME_JPEG_QUALITY = 90


# ======================================================================
# 1. 参数序列化（Adjustments <-> JSON dict）
# ======================================================================
_TONE_FIELDS = ("temperature", "tint", "exposure", "contrast", "highlights",
                "shadows", "whites", "blacks", "saturation", "vibrance",
                "blackwhite", "clarity", "denoise", "denoise_color", "grain",
                "sharpen", "dehaze", "blend")


def _f(v, default=0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def adjustments_to_dict(a: Adjustments) -> dict:
    return dataclasses.asdict(a)


def _curve_points(raw) -> list:
    """曲线控制点 -> [(x, y), ...] float 元组列表；非法形状的条目直接丢弃。"""
    pts = []
    for p in (raw or []):
        if isinstance(p, (list, tuple)) and len(p) == 2:
            try:
                x, y = float(p[0]), float(p[1])
                if math.isfinite(x) and math.isfinite(y):
                    pts.append((x, y))
            except (TypeError, ValueError):
                continue
    return pts


def _wheel_from_dict(raw) -> WheelState:
    raw = raw or {}
    return WheelState(hue=_f(raw.get("hue")), saturation=_f(raw.get("saturation")),
                      luminance=_f(raw.get("luminance")))


def _picker_from_dict(raw) -> PickerState:
    raw = raw or {}
    color = raw.get("color") or (0.5, 0.5, 0.5)
    if not isinstance(color, (list, tuple)) or len(color) != 3:
        color = (0.5, 0.5, 0.5)
    return PickerState(hue=_f(raw.get("hue")), color=tuple(_f(c) for c in color),
                       span=_f(raw.get("span"), 30.0), hue_shift=_f(raw.get("hue_shift")),
                       saturation=_f(raw.get("saturation")),
                       luminance=_f(raw.get("luminance")),
                       enabled=bool(raw.get("enabled", True)))


def _mask_adjustments_from_dict(raw) -> MaskAdjustments:
    raw = raw or {}
    adj = MaskAdjustments()
    for name in ("exposure", "contrast", "highlights", "shadows", "whites", "blacks",
                 "temperature", "tint", "saturation", "vibrance",
                 "clarity", "denoise", "denoise_color", "grain", "sharpen", "dehaze"):
        if name in raw:
            setattr(adj, name, _f(raw[name]))
    if "curves" in raw:
        adj.curves = {ch: _curve_points(raw["curves"].get(ch))
                      for ch in ("master", "red", "green", "blue")}
    if "blend" in raw:
        adj.blend = _f(raw["blend"], 50.0)
    if "wheels" in raw:
        adj.wheels = {r: _wheel_from_dict(raw["wheels"].get(r)) for r in GRADING_RANGES}
    if "pickers" in raw:
        adj.pickers = [_picker_from_dict(p) for p in (raw["pickers"] or [])]
    return adj


def _safe_xy_pair(p) -> tuple[float, float] | None:
    if not isinstance(p, (list, tuple)) or len(p) != 2:
        return None
    try:
        x, y = float(p[0]), float(p[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return (x, y)


def _fill_mask_shape_from_dict(m, raw: dict, defaults) -> None:
    for name in ("x1", "y1", "x2", "y2", "cx", "cy", "radius", "aspect", "angle"):
        if name in raw:
            setattr(m, name, _f(raw[name], getattr(defaults, name)))
    strokes = []
    for stroke in (raw.get("strokes") or []):
        if not isinstance(stroke, (list, tuple)):
            continue
        parsed = [xy for p in stroke if (xy := _safe_xy_pair(p)) is not None]
        if parsed:
            strokes.append(parsed)
    m.strokes = strokes
    m.points = [xy for p in (raw.get("points") or []) if (xy := _safe_xy_pair(p)) is not None]
    if m.kind == "ai":
        try:
            gw = max(0, min(int(raw.get("grid_w") or 0), 512))
            gh = max(0, min(int(raw.get("grid_h") or 0), 512))
        except (TypeError, ValueError):
            gw = gh = 0
        rows = ["".join(ch for ch in str(r) if ch in "01")[:gw]
                for r in (raw.get("grid") or [])][:gh] if (gw and gh) else []
        rows = [r.ljust(gw, "0") for r in rows]
        while len(rows) < gh:
            rows.append("0" * gw)
        m.ai_target = str(raw.get("ai_target") or "")[:32]
        m.grid = rows
        m.grid_w = gw
        m.grid_h = gh
        png = str(raw.get("mask_png") or "")
        if png and len(png) <= 4_000_000:
            try:
                mw = max(0, min(int(raw.get("mask_w") or 0), 4096))
                mh = max(0, min(int(raw.get("mask_h") or 0), 4096))
            except (TypeError, ValueError):
                mw = mh = 0
            if core.decode_mask_png(png).size and mw and mh:
                m.mask_png, m.mask_w, m.mask_h = png, mw, mh


_VALID_MASK_KINDS = ("linear", "radial", "brush", "polygon", "ai")


def _mask_op_from_dict(raw) -> MaskOpItem:
    raw = raw or {}
    defaults = MaskOpItem()
    op_str = str(raw.get("op") or "add").strip().lower()
    if op_str not in ("add", "subtract"):
        op_str = "add"
    kind_str = str(raw.get("kind") or defaults.kind).strip().lower()
    if kind_str not in _VALID_MASK_KINDS:
        kind_str = defaults.kind
    item = MaskOpItem(
        op=op_str,
        kind=kind_str,
        name=str(raw.get("name") or ""),
        enabled=bool(raw.get("enabled", True)),
        invert=bool(raw.get("invert", False)),
        feather=_f(raw.get("feather"), defaults.feather),
        size=_f(raw.get("size"), defaults.size),
    )
    _fill_mask_shape_from_dict(item, raw, defaults)
    return item


def _mask_from_dict(raw) -> MaskState:
    raw = raw or {}
    defaults = MaskState()
    kind_str = str(raw.get("kind") or defaults.kind).strip().lower()
    if kind_str not in _VALID_MASK_KINDS:
        kind_str = defaults.kind
    m = MaskState(kind=kind_str,
                  name=str(raw.get("name") or ""),
                  enabled=bool(raw.get("enabled", True)),
                  invert=bool(raw.get("invert", False)),
                  feather=_f(raw.get("feather"), defaults.feather),
                  size=_f(raw.get("size"), defaults.size))
    _fill_mask_shape_from_dict(m, raw, defaults)
    m.ops = [_mask_op_from_dict(op) for op in (raw.get("ops") or [])
             if isinstance(op, dict)]
    m.adj = _mask_adjustments_from_dict(raw.get("adj"))
    return m


def adjustments_from_dict(d: dict) -> Adjustments:
    """JSON dict -> Adjustments。缺省字段取默认值（向前兼容），非法值忽略。"""
    d = d or {}
    defaults = Adjustments()
    a = Adjustments()
    for name in _TONE_FIELDS:
        if name in d:
            setattr(a, name, _f(d[name], getattr(defaults, name)))
    if "curves" in d:
        a.curves = {ch: _curve_points(d["curves"].get(ch))
                    for ch in ("master", "red", "green", "blue")}
    if "wheels" in d:
        a.wheels = {r: _wheel_from_dict(d["wheels"].get(r)) for r in GRADING_RANGES}
    if "pickers" in d:
        a.pickers = [_picker_from_dict(p) for p in (d["pickers"] or [])]
    if "masks" in d:
        a.masks = [_mask_from_dict(m) for m in (d["masks"] or [])]
    return a


def masks_from_dict(raw) -> list:
    return [_mask_from_dict(m) for m in (raw or [])]


def masks_to_dict(masks) -> list:
    return [dataclasses.asdict(m) for m in masks]


# ======================================================================
# 2. 文档状态（源图 / 图章工作副本 / 景深 / 几何）
# ======================================================================
class Document:
    """当前打开的一幅图像及其像素级修改。参数不在服务端，见模块 docstring。"""

    def __init__(self, name: str = ""):
        self.name = name                    # 展示名（文件名，去扩展名）
        self.source: np.ndarray | None = None       # 全图 uint8 RGB（含已生效修改）
        self.preview_src: np.ndarray | None = None  # 全图降采样
        self.retouch_full: np.ndarray | None = None     # 图章工作副本
        self.retouch_preview: np.ndarray | None = None
        self.clone_ops: list = []                   # [(src_rect_norm, dst_rect_norm, feather_pct)]
        self.stamp_src_rect: tuple | None = None
        self.dof_params: dict | None = None         # {focus, aperture, dof_range, bokeh_highlight}
        self.dof_full: np.ndarray | None = None
        self.dof_preview: np.ndarray | None = None
        self._dof_depth_full: np.ndarray | None = None
        self._dof_depth_preview: np.ndarray | None = None
        self.serial = 0                             # 数据版本号，随像素修改自增

    # ---- 打开 ----
    def open(self, path: str):
        ext = os.path.splitext(path)[1].lower()
        if ext in RAW_EXTENSIONS:
            rgb = self._decode_raw(path, label=path)
        else:
            try:
                data = np.fromfile(path, dtype=np.uint8)     # 兼容中文路径
                img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            except Exception:
                img = None
            if img is None:
                raise ValueError(f"无法解码图像：{path}")
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        self.name = os.path.splitext(os.path.basename(path))[0] or self.name
        self._set_source_array(rgb)

    def open_bytes(self, data: bytes, ext: str = "", name: str = ""):
        """浏览器模式：直接从上传字节打开（RAW 需带扩展名以识别格式）。"""
        self.name = name or self.name
        if ext.lower() in RAW_EXTENSIONS:
            self._set_source_array(self._decode_raw(io.BytesIO(data)))
            return
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("无法解码图像数据")
        self._set_source_array(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))

    @staticmethod
    def _decode_raw(source, label: str = "") -> np.ndarray:
        if rawpy is None:
            raise RuntimeError("未安装 rawpy，无法打开 RAW。请先执行：pip install rawpy")
        try:
            with rawpy.imread(source) as raw:
                rgb = raw.postprocess(
                    use_camera_wb=True,                 # 相机白平衡
                    output_color=rawpy.ColorSpace.sRGB,
                    output_bps=8,
                    no_auto_bright=True,                # 不做自动提亮，保留原始曝光
                    user_flip=0,                        # 不做旋转
                    demosaic_algorithm=rawpy.DemosaicAlgorithm.AHD,
                )
        except Exception as exc:
            msg = f"RAW 解码失败：{label}\n{exc}" if label else f"RAW 解码失败：{exc}"
            raise ValueError(msg) from exc
        arr = np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8))
        if arr.ndim == 2:
            arr = np.stack([arr] * 3, axis=-1)
        return arr

    def _clear_dof_state(self, drop_depth: bool = True):
        self.dof_params = None
        self.dof_full = None
        self.dof_preview = None
        if drop_depth:
            self._dof_depth_full = None
            self._dof_depth_preview = None

    def _set_source_array(self, rgb: np.ndarray):
        self.source = np.ascontiguousarray(rgb)
        self.preview_src = downscale_max_edge(self.source, 1200)
        # 新图像：丢弃图章与景深修改
        self.retouch_full = None
        self.retouch_preview = None
        self.clone_ops.clear()
        self.stamp_src_rect = None
        self._clear_dof_state(drop_depth=True)
        self.serial += 1

    # ---- 图章与 AI 景深虚化（图章/景深均作用于渲染流水线之前的基底像素）----
    @property
    def _base_full(self) -> np.ndarray | None:
        return self.retouch_full if self.retouch_full is not None else self.source

    @property
    def _base_preview(self) -> np.ndarray | None:
        return self.retouch_preview if self.retouch_preview is not None else self.preview_src

    @property
    def active_full(self) -> np.ndarray | None:
        if self.dof_full is not None:
            return self.dof_full
        return self._base_full

    @property
    def active_preview(self) -> np.ndarray | None:
        if self.dof_preview is not None:
            return self.dof_preview
        return self._base_preview

    def _ensure_retouch(self):
        if self.retouch_full is None:
            self.retouch_full = self.source.copy()
            self.retouch_preview = (self.preview_src.copy()
                                    if self.preview_src is not None else None)

    def _run_clone_op(self, op) -> None:
        if len(op) == 3:
            src_r, dst_r, feather_pct = op
            fe = float(np.clip(feather_pct, 0.0, 100.0)) / 100.0
            h, w = self.retouch_full.shape[:2]
            copy_patch(self.retouch_full, norm_rect_px(src_r, h, w),
                       norm_rect_px(dst_r, h, w), fe)
            if self.retouch_preview is not None:
                ph, pw = self.retouch_preview.shape[:2]
                copy_patch(self.retouch_preview, norm_rect_px(src_r, ph, pw),
                           norm_rect_px(dst_r, ph, pw), fe)
            return
        _, src_start, pts, radius_norm, feather_pct, opacity_pct = op
        fe = float(np.clip(feather_pct, 0.0, 100.0)) / 100.0
        opp = float(np.clip(opacity_pct, 0.0, 100.0)) / 100.0
        stamp_brush(self.retouch_full, src_start, pts, radius_norm, fe, opp)
        if self.retouch_preview is not None:
            stamp_brush(self.retouch_preview, src_start, pts, radius_norm, fe, opp)

    def apply_stamp(self, src_rect, dst_rect, feather_pct: float) -> int:
        if self.source is None:
            raise RuntimeError("未打开图像")
        self._ensure_retouch()
        src_r = tuple(float(v) for v in src_rect)
        dst_r = tuple(float(v) for v in dst_rect)
        op = (src_r, dst_r, float(feather_pct))
        self._run_clone_op(op)
        self.clone_ops.append(op)
        if self.dof_params is not None:
            self._render_dof()
        self.serial += 1
        return self.serial

    def apply_stamp_brush(self, src_start, points, radius_norm: float,
                          feather_pct: float, opacity_pct: float = 100.0) -> int:
        if self.source is None:
            raise RuntimeError("未打开图像")
        if not points or len(src_start) < 2:
            raise RuntimeError("图章笔迹参数无效")
        self._ensure_retouch()
        src_pt = (float(src_start[0]), float(src_start[1]))
        pts = [(float(p[0]), float(p[1])) for p in points if len(p) >= 2]
        if not pts:
            raise RuntimeError("图章笔迹为空")
        op = ("brush", src_pt, pts, float(radius_norm), float(feather_pct), float(opacity_pct))
        self._run_clone_op(op)
        self.clone_ops.append(op)
        if self.dof_params is not None:
            self._render_dof()
        self.serial += 1
        return self.serial

    def _replay_stamps(self) -> int:
        """由原始源图重放全部覆盖操作（撤销/清除后调用）。"""
        self.retouch_full = None
        self.retouch_preview = None
        if self.clone_ops and self.source is not None:
            self._ensure_retouch()
            for op in self.clone_ops:
                self._run_clone_op(op)
        if self.dof_params is not None and self.source is not None:
            self._render_dof()
        self.serial += 1
        return self.serial

    def undo_stamp(self) -> int:
        if self.clone_ops:
            self.clone_ops.pop()
        return self._replay_stamps()

    def clear_stamps(self) -> int:
        self.clone_ops.clear()
        return self._replay_stamps()

    def bake_stamps(self) -> bool:
        """几何变换前把图章历史并入源图并清空（坐标已无法重放）。"""
        had = bool(self.clone_ops) or self.retouch_full is not None
        self.clone_ops.clear()
        self.retouch_full = None
        self.retouch_preview = None
        self.stamp_src_rect = None
        return had

    # ---- AI 调节景深（基于 HuggingFace Depth Anything V2 深度估计）----
    def _ensure_dof_depth(self) -> tuple:
        if self.source is None:
            raise RuntimeError("未打开图像")
        if self._dof_depth_full is None:
            base = self._base_full
            self._dof_depth_full = segment.estimate_depth(base)
            pv = self._base_preview
            if pv is not None:
                ph, pw = pv.shape[:2]
                if (ph, pw) == self._dof_depth_full.shape[:2]:
                    self._dof_depth_preview = self._dof_depth_full
                else:
                    self._dof_depth_preview = cv2.resize(
                        self._dof_depth_full, (pw, ph), interpolation=cv2.INTER_LINEAR)
            else:
                self._dof_depth_preview = None
        return self._dof_depth_full, self._dof_depth_preview

    def _render_dof(self) -> None:
        if self.dof_params is None:
            self.dof_full = None
            self.dof_preview = None
            return
        d_full, d_prev = self._ensure_dof_depth()
        p = self.dof_params
        if float(p["aperture"]) <= 0.5:
            self.dof_full = None
            self.dof_preview = None
            return
        base_full = self._base_full
        base_prev = self._base_preview
        self.dof_full = apply_depth_of_field(
            base_full, d_full,
            focus=p["focus"], aperture=p["aperture"],
            dof_range=p["dof_range"], bokeh_highlight=p["bokeh_highlight"],
        )
        if base_prev is not None and d_prev is not None:
            self.dof_preview = apply_depth_of_field(
                base_prev, d_prev,
                focus=p["focus"], aperture=p["aperture"],
                dof_range=p["dof_range"], bokeh_highlight=p["bokeh_highlight"],
            )
        else:
            self.dof_preview = None

    def pick_dof_focus(self, nx: float, ny: float, dof_range: float = 20.0) -> dict:
        d_full, d_prev = self._ensure_dof_depth()
        h, w = d_full.shape[:2]
        cx = int(np.clip(round(float(nx) * max(w - 1, 1)), 0, w - 1))
        cy = int(np.clip(round(float(ny) * max(h - 1, 1)), 0, h - 1))
        x0, x1 = max(0, cx - 2), min(w, cx + 3)
        y0, y1 = max(0, cy - 2), min(h, cy + 3)
        focus = float(np.median(d_full[y0:y1, x0:x1]))
        vis_d = d_prev if d_prev is not None else d_full
        return {
            "focus": round(focus, 4),
            "depth_preview_png": depth_focus_preview(vis_d, focus, dof_range),
        }

    def apply_dof(self, focus: float, aperture: float, dof_range: float = 20.0,
                  bokeh_highlight: float = 25.0) -> dict:
        d_full, d_prev = self._ensure_dof_depth()
        fc = float(np.clip(focus, 0.0, 1.0))
        ap = float(np.clip(aperture, 0.0, 100.0))
        dr = float(np.clip(dof_range, 0.0, 80.0))
        bh = float(np.clip(bokeh_highlight, 0.0, 100.0))
        vis_d = d_prev if d_prev is not None else d_full
        preview_png = depth_focus_preview(vis_d, fc, dr)
        if ap <= 0.5:
            self._clear_dof_state(drop_depth=False)
            self.serial += 1
            return {
                "serial": self.serial,
                "active": False,
                "focus": fc,
                "aperture": 0.0,
                "dof_range": dr,
                "bokeh_highlight": bh,
                "depth_preview_png": preview_png,
            }
        self.dof_params = {
            "focus": fc,
            "aperture": ap,
            "dof_range": dr,
            "bokeh_highlight": bh,
        }
        self._render_dof()
        self.serial += 1
        return {
            "serial": self.serial,
            "active": True,
            **self.dof_params,
            "depth_preview_png": preview_png,
        }

    def clear_dof(self) -> int:
        had = self.dof_full is not None or self.dof_params is not None
        self._clear_dof_state(drop_depth=False)
        if had:
            self.serial += 1
        return self.serial

    # ---- 几何变换 ----
    def _commit_geometry(self, new_source: np.ndarray):
        self.source = np.ascontiguousarray(new_source)
        self.preview_src = downscale_max_edge(self.source, 1200)
        self._clear_dof_state(drop_depth=True)
        self.serial += 1

    def crop(self, rect_norm, angle_deg: float, masks) -> tuple:
        """rect_norm=(x0,y0,x1,y1) 归一化。返回 (new_masks, baked)。"""
        if self.source is None:
            raise RuntimeError("未打开图像")
        base = self.active_full
        rect_t = (float(rect_norm[0]), float(rect_norm[1]),
                  float(rect_norm[2]), float(rect_norm[3]))
        if abs(angle_deg) < 1e-9 and rect_t == (0.0, 0.0, 1.0, 1.0):
            new_src = np.ascontiguousarray(base)
            map_point = lambda nx, ny: (nx, ny)         # noqa: E731
            new_shape = new_src.shape[:2]
        else:
            new_src, map_point, new_shape = crop_rotate(base, rect_t, angle_deg)
        remap_mask_geometry(masks, map_point, base.shape[:2], new_shape,
                            angle_delta=-angle_deg)
        baked = self.bake_stamps()
        self._commit_geometry(new_src)
        return masks, baked

    def rotate(self, clockwise: bool, masks, turns: int = 1) -> tuple:
        if self.source is None:
            raise RuntimeError("未打开图像")
        base = self.active_full
        t = int(turns) % 4
        if t == 0:
            return masks
        k = (4 - t) % 4 if clockwise else t
        new_src = rotate90(base, k)
        remap_masks_rot90(masks, k, base.shape[:2])
        self.bake_stamps()
        self._commit_geometry(new_src)
        return masks

    def flip(self, horizontal: bool, masks) -> tuple:
        if self.source is None:
            raise RuntimeError("未打开图像")
        base = self.active_full
        new_src = flip_image(base, horizontal)
        remap_masks_flip(masks, horizontal, base.shape[:2])
        self.bake_stamps()
        self._commit_geometry(new_src)
        return masks

    # ---- 派生数据 ----
    def image_at(self, x: int, y: int, patch: int = 5) -> dict:
        src = self.active_full
        color = sample_patch(src, int(x), int(y), patch)
        reason = is_pure_black_or_white(color)
        return {"r": float(color[0]), "g": float(color[1]), "b": float(color[2]),
                "hue": float(hue_degrees(tuple(float(c) for c in color))),
                "valid": reason == "", "invalid_reason": reason}


class Library:
    """多图导入：每张图一个独立 Document（源图/图章/几何互不影响）。

    打开（/api/open、/api/open-upload）一律入列并选中新图；切换由
    /api/library/select 完成。全局 doc 始终指向当前条目的 Document。
    """

    def __init__(self):
        self.entries: list[dict] = []       # [{id, name, doc}]
        self._ids = itertools.count(1)

    def add(self, d: Document) -> int:
        eid = next(self._ids)
        self.entries.append({"id": eid, "name": d.name or f"图像 {eid}", "doc": d})
        return eid

    def get(self, eid: int) -> dict | None:
        for e in self.entries:
            if e["id"] == eid:
                return e
        return None

    def remove(self, eid: int) -> int | None:
        """删除条目，返回新的当前 id（库空返回 None）。"""
        idx = next((i for i, e in enumerate(self.entries) if e["id"] == eid), -1)
        if idx < 0:
            return None
        self.entries.pop(idx)
        if not self.entries:
            return None
        nxt = min(idx, len(self.entries) - 1)      # 优先取后一张，越界回最后
        return self.entries[nxt]["id"]

    def clear(self) -> None:
        self.entries.clear()

    def listing(self, current_id: int | None) -> list:
        return [{"id": e["id"], "name": e["name"],
                 "width": e["doc"].source.shape[1] if e["doc"].source is not None else 0,
                 "height": e["doc"].source.shape[0] if e["doc"].source is not None else 0,
                 "serial": e["doc"].serial,
                 "current": e["id"] == current_id}
                for e in self.entries]


# ======================================================================
# 3. 渲染任务循环（后台单线程 + 分级线性光缓存）
# ======================================================================
class RenderLoop(threading.Thread):
    """on_frame(arr, rid, is_full, tab_id) 中的 rid 是任务提交时指定的 client_rid
    （未指定则为内部自增 id）；客户端据此丢弃过期帧。"""

    def __init__(self, on_frame: Callable, on_busy: Callable, on_error: Callable):
        super().__init__(daemon=True, name="fernlens-render")
        self.on_frame = on_frame
        self.on_busy = on_busy
        self.on_error = on_error
        self._cond = threading.Condition()
        self._job = None
        self._urgent = None
        self._sources: dict = {}         # (tab_id, kind) -> uint8 RGB
        self._src_gen: dict = {}         # (tab_id, kind) -> 数据版本号
        self._lin_cache: dict = {}       # (tab_id, kind, edge) -> (gen, 线性光数组)
        self._lin_order: list = []
        self._stopped = False
        self._req_counter = 0
        self._urgent_queue: deque = deque()
        if not SYNC_MODE:
            self.start()

    # ------------------------------------------------------------ 控制
    def stop(self):
        with self._cond:
            self._stopped = True
            self._job = None
            self._urgent = None
            self._urgent_queue.clear()
            self._cond.notify_all()

    def set_source(self, kind: str, rgb8: np.ndarray | None, tab_id: str = "default"):
        """设置数据源（按标签页隔离）；None 清除。"""
        sk = (tab_id, kind)
        with self._cond:
            if rgb8 is None:
                self._sources.pop(sk, None)
                self._src_gen.pop(sk, None)
                self._drop_lin(sk)
                return
            rgb8 = np.array(rgb8, copy=True)
            gen = self._src_gen.get(sk, 0) + 1
            self._sources[sk] = rgb8
            self._src_gen[sk] = gen
            self._drop_lin(sk)

    def clear_tab(self, tab_id: str):
        with self._cond:
            for k in [k for k in self._sources if k[0] == tab_id]:
                self._sources.pop(k, None)
                self._src_gen.pop(k, None)
            for k in [k for k in self._lin_cache if k[0] == tab_id]:
                self._lin_cache.pop(k, None)
            self._lin_order = [k for k in self._lin_order if k in self._lin_cache]

    # ------------------------------------------------------------ 分级缓存
    def _drop_lin(self, src_key: tuple | None = None, keep: int = 4):
        if src_key is None:
            keys = [k for k in self._lin_order if k in self._lin_cache]
            for k in keys[:-keep] if keep > 0 else keys:
                self._lin_cache.pop(k, None)
            self._lin_order = [k for k in self._lin_order if k in self._lin_cache]
            return
        for k in [k for k in self._lin_cache if (k[0], k[1]) == src_key]:
            self._lin_cache.pop(k, None)
        self._lin_order = [k for k in self._lin_order if k in self._lin_cache]

    def submit(self, params: Adjustments, kind: str, urgent: bool = False,
               client_rid: int | None = None, edge: int = 0,
               tab_id: str = "default",
               lut: video_ops.Lut3D | None = None,
               lut_strength: float = 0.0,
               save_id: int | None = None) -> int:
        with self._cond:
            self._req_counter += 1
            rid = self._req_counter
            job = (rid, tab_id, kind, params.copy(),
                   self._req_counter if client_rid is None else int(client_rid),
                   max(0, int(edge or 0)),
                   lut, float(lut_strength or 0.0), save_id)
            if not SYNC_MODE:
                if urgent:
                    self._urgent_queue.append(job)
                else:
                    self._job = job
                self._cond.notify()
        if SYNC_MODE:
            self._execute(job)
        return rid

    # ------------------------------------------------------------ 线程体
    def run(self):
        while True:
            with self._cond:
                while not self._urgent_queue and self._job is None and not self._stopped:
                    self._cond.wait(0.2)
                if self._stopped:
                    return
                if self._urgent_queue:
                    job = self._urgent_queue.popleft()
                else:
                    job, self._job = self._job, None
            self._execute(job)

    def _execute(self, job):
        rid, tab_id, kind, params, client_rid, edge, lut, lut_strength, save_id = job
        sk = (tab_id, kind)
        with self._cond:
            src = self._sources.get(sk)
            gen = self._src_gen.get(sk, -1)
        if src is None:
            return
        long_edge = max(src.shape[0], src.shape[1])
        if edge >= long_edge:
            edge = 0
        key = (tab_id, kind, edge)
        self.on_busy(True)
        try:
            with self._cond:
                cached = self._lin_cache.get(key)
            if cached is not None and cached[0] == gen:
                lin = cached[1]
            else:
                small = downscale_max_edge(src, edge) if edge else src
                lin = rgb8_to_linear_mt(small)
                with self._cond:
                    if self._src_gen.get(sk, -1) == gen:
                        self._lin_cache[key] = (gen, lin)
                        self._lin_order = [k for k in self._lin_order if k != key] + [key]
                        self._drop_lin(None, keep=4)
            out = process_linear(params, lin, should_cancel=lambda: self._stopped)
            if lut is not None and lut_strength > 0.0:
                out = video_ops.apply_lut3d_rgb8(out, lut, lut_strength)
        except CancelledError:
            self.on_busy(False)
            return
        except Exception:
            traceback.print_exc()
            self.on_busy(False)
            try:
                self.on_error(client_rid, kind, traceback.format_exc(limit=5))
            except Exception:
                pass
            return
        self.on_busy(False)
        self.on_frame(out, client_rid, kind == FULL, tab_id, save_id=save_id)


# ======================================================================
# 4. 多标签页工作区 & FastAPI 应用
# ======================================================================
class Workspace:
    """单个标签页的完整隔离状态（图片库 / 视频库 / 当前文档 / LUT / 媒体类型）。"""

    def __init__(self, tab_id: str, lib: Library | None = None, document: Document | None = None):
        self.tab_id = tab_id
        self.library = lib if lib is not None else Library()
        self.doc = document if document is not None else Document()
        self.videos = video_ops.VideoLibrary()
        self.lut: video_ops.Lut3D | None = None
        self.lut_strength: float = 100.0
        self.lut_enabled: bool = True
        self.last_frames: dict = {}

    @property
    def media_type(self) -> str:
        if self.videos.entries:
            return "video"
        if self.library.entries or self.doc.source is not None:
            return "photo"
        return "none"

    def current_image_id(self) -> int | None:
        for e in self.library.entries:
            if e["doc"] is self.doc:
                return e["id"]
        return None

    def lut_info(self) -> dict | None:
        if self.lut is None:
            return None
        return {
            "name": self.lut.name,
            "size": int(self.lut.size),
            "enabled": bool(self.lut_enabled),
            "strength": round(float(self.lut_strength), 1),
        }

    def active_lut(self) -> tuple[video_ops.Lut3D | None, float]:
        if self.lut is None or not self.lut_enabled or self.lut_strength <= 0.0:
            return None, 0.0
        return self.lut, float(np.clip(self.lut_strength / 100.0, 0.0, 1.0))

    def cleanup(self) -> None:
        self.videos.clear()
        self.library.clear()
        self.doc = Document()
        self.lut = None
        self.last_frames.clear()


_VIDEO_TMP_ROOT = os.path.join(tempfile.gettempdir(), "fernlens_videos")
os.makedirs(_VIDEO_TMP_ROOT, exist_ok=True)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    global _asyncio_loop, loop
    _asyncio_loop = asyncio.get_running_loop()
    ai_providers.ensure_config_file()
    if loop is None:
        loop = RenderLoop(_on_frame, _on_busy, _on_error)
    try:
        yield
    finally:
        if loop is not None:
            loop.stop()


app = FastAPI(title="FernLens Server", docs_url=None, redoc_url=None, lifespan=_lifespan)

_state_lock = threading.Lock()
_ws_lock = threading.Lock()
library = Library()                     # 默认标签页图库（兼容旧测试直接访问）
doc = Document()                        # 默认标签页当前文档
_workspaces: dict[str, Workspace] = {"default": Workspace("default", library, doc)}
_export_jobs: dict[str, dict] = {}      # job_id -> {status, progress, ...}
loop: RenderLoop | None = None
_token = ""
_clients: set = set()
_client_tabs: dict = {}                 # ws -> subscribed tab_id (None = 未指定)
_asyncio_loop: asyncio.AbstractEventLoop | None = None
_pending_saves: dict = {}      # save_id -> path
_save_ids = itertools.count(1)
_last_frames: dict = {}        # 默认标签页直方图帧缓存


def _get_ws(tab_id: str = "default") -> Workspace:
    tid = (tab_id or "default").strip() or "default"
    with _ws_lock:
        ws = _workspaces.get(tid)
        if ws is None:
            ws = Workspace(tid)
            _workspaces[tid] = ws
        elif tid == "default":
            # 兼容 tests_server.py 直接重置 server.doc / server.library
            ws.library = library
            ws.doc = doc
        return ws


def _set_ws_doc(ws: Workspace, d: Document) -> None:
    global doc
    ws.doc = d
    if ws.tab_id == "default":
        doc = d


def _current_id(ws: Workspace | None = None) -> int | None:
    target = ws if ws is not None else _get_ws("default")
    return target.current_image_id()


def _add_and_select(d: Document, tab_id: str = "default") -> int:
    """新图入列并设为当前（打开路径）。"""
    ws = _get_ws(tab_id)
    with _state_lock:
        eid = ws.library.add(d)
        _set_ws_doc(ws, d)
    _sync_sources(tab_id)
    return eid


def _token_matches(candidate: str, expected: str) -> bool:
    if not expected:
        return True
    return secrets.compare_digest(
        (candidate or "").encode("utf-8"),
        expected.encode("utf-8"),
    )


# ------------------------------------------------------------ 鉴权与标签页标识
async def _auth(token: str = Query(default=""),
                x_fernlens_token: str = Header(default="")):
    if _token and not _token_matches(token, _token) \
            and not _token_matches(x_fernlens_token, _token):
        raise HTTPException(status_code=401, detail="bad token")


async def _tab_id(x_tab_id: str = Header(default=""),
                  tab_id: str = Query(default="")) -> str:
    return (x_tab_id or tab_id or "default").strip() or "default"


# ------------------------------------------------------------ WebSocket 广播
def _schedule(coro):
    aloop = _asyncio_loop
    if aloop is None or aloop.is_closed():
        try:
            coro.close()
        except Exception:
            pass
        return
    try:
        aloop.call_soon_threadsafe(aloop.create_task, coro)
    except RuntimeError:
        try:
            coro.close()
        except Exception:
            pass


async def _send_to_clients(text: str | None = None, data: bytes | None = None,
                           tab_id: str | None = None):
    dead = []
    for ws in list(_clients):
        if tab_id is not None:
            bound = _client_tabs.get(ws)
            if bound is not None and bound != tab_id:
                continue
        try:
            if text is not None:
                await ws.send_text(text)
            else:
                await ws.send_bytes(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _clients.discard(ws)
        _client_tabs.pop(ws, None)


def _broadcast_json(obj: dict, tab_id: str | None = None):
    if _clients:
        _schedule(_send_to_clients(text=json.dumps(obj), tab_id=tab_id))


def _broadcast_frame(arr: np.ndarray, rid: int, is_full: bool, tab_id: str = "default"):
    ws = _get_ws(tab_id)
    ws.last_frames[FULL if is_full else PREVIEW] = arr
    if tab_id == "default":
        _last_frames[FULL if is_full else PREVIEW] = arr
    if not _clients:
        return
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, _FRAME_JPEG_QUALITY])
    if not ok:
        return
    payload = struct.pack(">IB", rid, 1 if is_full else 0) + buf.tobytes()
    _schedule(_send_to_clients(data=payload, tab_id=tab_id))


def _sync_sources(tab_id: str = "default"):
    """把指定标签页的文档当前像素状态同步给渲染循环。"""
    ws = _get_ws(tab_id)
    with _state_lock:
        prev_src = ws.doc.active_preview
        full_src = ws.doc.active_full
    if loop is not None:
        loop.set_source(PREVIEW, prev_src, tab_id=tab_id)
        loop.set_source(FULL, full_src, tab_id=tab_id)


def _on_frame(arr, rid, is_full, tab_id="default", save_id: int | None = None):
    if save_id is None:
        _broadcast_frame(arr, rid, is_full, tab_id)
        return
    save_path = None
    if is_full:
        with _state_lock:
            save_path = _pending_saves.pop(save_id, None)
    if save_path is not None:
        ok, err = _write_image(arr, save_path)
        _broadcast_json({"type": "saved", "rid": rid, "save_id": save_id,
                         "path": save_path, "ok": ok, "error": err}, tab_id=tab_id)


def _on_busy(busy: bool):
    _broadcast_json({"type": "busy", "busy": bool(busy)})


def _on_error(rid, kind, message: str):
    _broadcast_json({"type": "error", "rid": rid, "kind": kind, "message": message})


def _encode_image(arr: np.ndarray, ext: str, quality: int = 95) -> tuple:
    """uint8 RGB -> (ok, 编码缓冲)。"""
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    if ext in (".jpg", ".jpeg"):
        return cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if ext == ".png":
        return cv2.imencode(".png", bgr)
    if ext == ".webp":
        return cv2.imencode(".webp", bgr, [cv2.IMWRITE_WEBP_QUALITY, quality])
    if ext in (".tif", ".tiff"):
        return cv2.imencode(".tif", bgr)
    return cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])


def _write_image(arr: np.ndarray, path: str) -> tuple:
    """编码并写入文件（支持中文路径）。返回 (ok, error)。"""
    try:
        ok, buf = _encode_image(arr, os.path.splitext(path)[1].lower())
        if not ok:
            return False, f"编码失败（不支持的格式？）：{path}"
        buf.tofile(path)               # numpy 写入，支持中文路径
        return True, ""
    except Exception as exc:
        traceback.print_exc()
        return False, f"写入失败：{path}\n{exc}"


def _require_doc(ws: Workspace | None = None) -> Document:
    target = ws if ws is not None else _get_ws("default")
    if target.doc.source is None:
        raise HTTPException(status_code=400, detail="未打开图像")
    return target.doc


def _doc_open_response(eid: int, ws: Workspace | None = None) -> dict:
    target = ws if ws is not None else _get_ws("default")
    h, w = target.doc.source.shape[:2]
    return {"id": eid, "name": target.doc.name, "width": int(w), "height": int(h),
            "serial": target.doc.serial, "library": len(target.library.entries),
            "media_type": target.media_type}


def _require_library_entry(image_id: int, status_code: int = 404,
                           ws: Workspace | None = None) -> dict:
    target = ws if ws is not None else _get_ws("default")
    e = target.library.get(image_id)
    if e is None or e["doc"].source is None:
        raise HTTPException(status_code=status_code, detail="图像不在图库中")
    return e


def _jpeg_response(rgb8: np.ndarray, quality: int, err_detail: str) -> Response:
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb8, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise HTTPException(status_code=500, detail=err_detail)
    return Response(content=buf.tobytes(), media_type="image/jpeg")


# ------------------------------------------------------------ 请求模型
class OpenReq(BaseModel):
    path: str


class SaveReq(BaseModel):
    path: str
    adjustments: dict = {}


class RenderReq(BaseModel):
    adjustments: dict = {}
    format: str = "png"           # png | jpg | webp | tif
    quality: int = 95


class StampReq(BaseModel):
    src_rect: list                # 归一化 (x0, y0, x1, y1)
    dst_rect: list
    feather: float = 20.0         # 0..100


class StampBrushReq(BaseModel):
    src_start: list               # 归一化 [sx, sy]
    points: list                  # 归一化 [[x, y], ...]
    radius: float = 0.04          # 相对图像短边半径
    feather: float = 35.0         # 0..100
    opacity: float = 100.0        # 0..100


class DepthRelightReq(BaseModel):
    preset: str = "studio"        # studio | atmosphere | warm_cool | cinematic
    strength: float = 1.0         # 0..1.5
    near_bias: float = 0.0        # -0.35..0.35
    masks_only: bool = False


class DepthDofPickReq(BaseModel):
    x: float                      # 归一化 0..1
    y: float
    dof_range: float = 20.0


class DepthDofReq(BaseModel):
    focus: float = 0.75           # 对焦深度 0..1（1=最近，0=最远）
    aperture: float = 45.0        # 光圈虚化强度 0..100
    dof_range: float = 20.0       # 清晰景深宽度 0..80
    bokeh_highlight: float = 25.0 # 焦外高光散景增强 0..100


class CropReq(BaseModel):
    rect: list                    # 归一化 (x0, y0, x1, y1)
    angle: float = 0.0
    masks: list = []


class RotateReq(BaseModel):
    clockwise: bool = True
    turns: int = 1
    masks: list = []


class FlipReq(BaseModel):
    horizontal: bool = True
    masks: list = []


class PickReq(BaseModel):
    x: int                        # 全图像素坐标
    y: int
    patch: int = 5


class AiConfig(BaseModel):
    """前端「AI 接口管理」传入的端点配置（支持 4 种协议格式）。"""
    format: str = ai_providers.FORMAT_OPENAI_CHAT
    base_url: str = ""
    api_key: str = ""
    model: str = ""

    def dict_plain(self) -> dict:
        return {"format": self.format, "base_url": self.base_url,
                "api_key": self.api_key, "model": self.model}


class AiTestReq(BaseModel):
    config: AiConfig = AiConfig()


class AiChatReq(BaseModel):
    messages: list = []
    provider_id: str = ""
    model: str = ""
    temperature: float = 0.7
    max_tokens: int = 2048
    thinking_effort: str = ""
    thinking_budget: int | None = None


class AiMaskResolveReq(BaseModel):
    masks: list = []
    strength: float = auto.AI_DEFAULT_STRENGTH


class AiMaskReq(BaseModel):
    target: str                   # subject | person | background | sky
    engine: str = "local"         # 只保留本地像素级（SAM2 + U²-Net）；字段保留兼容旧前端


# ------------------------------------------------------------ 路由
@app.get("/api/meta")
def api_meta(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    src = ws.doc.source
    return {"app": "FernLens", "version": "1.0.0-web",
            "rawpy": rawpy is not None,
            "gpu": gpu.available(),
            "gpu_device": gpu.device_name(),
            "ffmpeg": video_ops.has_ffmpeg(),
            "media_type": ws.media_type,
            "lut": ws.lut_info(),
            "width": int(src.shape[1]) if src is not None else 0,
            "height": int(src.shape[0]) if src is not None else 0,
            "hist_bins": HIST_BINS, "preview_max_edge": 1200,
            "dof": ws.doc.dof_params}


@app.get("/api/defaults")
def api_defaults(_=Depends(_auth)):
    return {"adjustments": adjustments_to_dict(Adjustments())}


@app.post("/api/open")
def api_open(req: OpenReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.media_type == "video":
        raise HTTPException(status_code=400, detail="当前标签页已导入视频，不能再导入照片。请新建标签页后导入。")
    d = Document()
    try:
        d.open(req.path)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    eid = _add_and_select(d, tab_id=tab_id)
    return _doc_open_response(eid, ws)


@app.post("/api/open-upload")
async def api_open_upload(file: UploadFile = File(...), _=Depends(_auth),
                          tab_id: str = Depends(_tab_id)):
    """浏览器模式：上传文件打开（文件名扩展名用于识别 RAW）。入列并选中。"""
    ws = _get_ws(tab_id)
    if ws.media_type == "video":
        raise HTTPException(status_code=400, detail="当前标签页已导入视频，不能再导入照片。请新建标签页后导入。")
    data = await file.read()
    filename = file.filename or ""
    ext = os.path.splitext(filename)[1]
    d = Document()
    try:
        with _state_lock:
            d.open_bytes(data, ext, name=os.path.splitext(os.path.basename(filename))[0])
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    eid = _add_and_select(d, tab_id=tab_id)
    return _doc_open_response(eid, ws)


@app.post("/api/render")
def api_render(req: RenderReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    cur_doc = _require_doc(ws)
    fmt = str(req.format or "png").lower()
    ext = {"jpg": ".jpg", "jpeg": ".jpg", "png": ".png",
           "webp": ".webp", "tif": ".tif", "tiff": ".tif"}.get(fmt)
    if ext is None:
        raise HTTPException(status_code=400, detail=f"不支持的格式：{fmt}")
    with _state_lock:
        src = np.array(cur_doc.active_full, copy=True)
    try:
        params = adjustments_from_dict(req.adjustments)
        if ws.media_type == "video":
            params.masks = []
        out = process_linear(params, rgb8_to_linear_mt(src))
        lut, lut_str = ws.active_lut()
        if lut is not None and lut_str > 0.0:
            out = video_ops.apply_lut3d_rgb8(out, lut, lut_str)
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"渲染失败：{exc}")
    quality = max(1, min(100, int(req.quality or 95)))
    ok, buf = _encode_image(out, ext, quality)
    if not ok:
        raise HTTPException(status_code=500, detail="图像编码失败")
    media = {".png": "image/png", ".jpg": "image/jpeg",
             ".webp": "image/webp", ".tif": "image/tiff"}[ext]
    return Response(content=buf.tobytes(), media_type=media)


@app.post("/api/save")
def api_save(req: SaveReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    _require_doc(ws)
    path = req.path
    if not os.path.splitext(path)[1]:
        path += ".jpg"
    params = adjustments_from_dict(req.adjustments)
    if ws.media_type == "video":
        params.masks = []
    lut, lut_str = ws.active_lut()
    save_id = next(_save_ids)
    with _state_lock:
        _pending_saves[save_id] = path
    loop.submit(params, FULL, urgent=True, client_rid=save_id, tab_id=tab_id,
                lut=lut, lut_strength=lut_str, save_id=save_id)
    with _state_lock:
        saved = save_id not in _pending_saves
    return {"rid": save_id, "saved": saved, "path": path}


@app.post("/api/stamp")
def api_stamp(req: StampReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    try:
        with _state_lock:
            serial = ws.doc.apply_stamp(req.src_rect, req.dst_rect, req.feather)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _sync_sources(tab_id)
    return {"serial": serial}


@app.post("/api/stamp/brush")
def api_stamp_brush(req: StampBrushReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    try:
        with _state_lock:
            serial = ws.doc.apply_stamp_brush(
                req.src_start, req.points, req.radius, req.feather, req.opacity)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _sync_sources(tab_id)
    return {"serial": serial}


@app.post("/api/stamp/undo")
def api_stamp_undo(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    with _state_lock:
        serial = ws.doc.undo_stamp()
    _sync_sources(tab_id)
    return {"serial": serial}


@app.post("/api/stamp/clear")
def api_stamp_clear(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    with _state_lock:
        serial = ws.doc.clear_stamps()
    _sync_sources(tab_id)
    return {"serial": serial}


@app.post("/api/geometry/crop")
def api_crop(req: CropReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    try:
        with _state_lock:
            masks = masks_from_dict(req.masks)
            masks, baked = ws.doc.crop(req.rect, req.angle, masks)
            h, w = ws.doc.source.shape[:2]
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=f"裁剪失败：{exc}")
    _sync_sources(tab_id)
    return {"masks": masks_to_dict(masks), "baked": baked,
            "width": int(w), "height": int(h)}


@app.post("/api/geometry/rotate")
def api_rotate(req: RotateReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    try:
        with _state_lock:
            masks = masks_from_dict(req.masks)
            masks = ws.doc.rotate(req.clockwise, masks, turns=req.turns)
            h, w = ws.doc.source.shape[:2]
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _sync_sources(tab_id)
    return {"masks": masks_to_dict(masks), "width": int(w), "height": int(h)}


@app.post("/api/geometry/flip")
def api_flip(req: FlipReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    try:
        with _state_lock:
            masks = masks_from_dict(req.masks)
            masks = ws.doc.flip(req.horizontal, masks)
            h, w = ws.doc.source.shape[:2]
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _sync_sources(tab_id)
    return {"masks": masks_to_dict(masks), "width": int(w), "height": int(h)}


@app.post("/api/pick")
def api_pick(req: PickReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    cur_doc = _require_doc(ws)
    with _state_lock:
        return cur_doc.image_at(req.x, req.y, req.patch)


# ------------------------------------------------------------ 多图图库
class SelectReq(BaseModel):
    id: int


@app.get("/api/library")
def api_library(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    return {"images": ws.library.listing(ws.current_image_id()),
            "media_type": ws.media_type}


@app.post("/api/library/select")
def api_library_select(req: SelectReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    e = _require_library_entry(req.id, status_code=400, ws=ws)
    with _state_lock:
        _set_ws_doc(ws, e["doc"])
    _sync_sources(tab_id)
    h, w = ws.doc.source.shape[:2]
    return {"id": req.id, "name": ws.doc.name, "width": int(w), "height": int(h),
            "serial": ws.doc.serial, "dof": ws.doc.dof_params}


@app.post("/api/library/remove")
def api_library_remove(req: SelectReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    with _state_lock:
        e = ws.library.get(req.id)
        if e is None:
            raise HTTPException(status_code=400, detail="图像不在图库中")
        was_current = e["doc"] is ws.doc
        nid = ws.library.remove(req.id)
        if was_current:
            _set_ws_doc(ws, Document() if nid is None else ws.library.get(nid)["doc"])
    if was_current:
        _sync_sources(tab_id)
    return {"images": ws.library.listing(ws.current_image_id()),
            "media_type": ws.media_type}


@app.get("/api/library/{image_id}/thumb")
def api_library_thumb(image_id: int, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    e = _require_library_entry(image_id, ws=ws)
    return _jpeg_response(downscale_max_edge(e["doc"].active_full, 240), 82, "缩略图编码失败")


@app.get("/api/library/{image_id}/original")
def api_library_original(image_id: int, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    e = _require_library_entry(image_id, ws=ws)
    return _jpeg_response(e["doc"].source, 90, "原图编码失败")


@app.post("/api/auto")
def api_auto(req: dict, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    mode = str(req.get("mode") or "rule")
    ws = _get_ws(tab_id)
    cur_doc = _require_doc(ws)
    with _state_lock:
        src = np.array(cur_doc.active_full, copy=True)
    if mode == "rule":
        d = auto.suggest_rule(src)
        return {"adjustments": d or {}, "note": "", "model": "rule"}
    config = _ai_config_from(req.get("config"))
    saved_cfg = ai_providers.load_config()
    intent = str(req.get("intent") if req.get("intent") is not None else saved_cfg.get("intent", "")).strip()[:600]
    raw_strength = req.get("strength") if req.get("strength") is not None else saved_cfg.get("strength")
    try:
        strength = float(raw_strength)
    except (TypeError, ValueError):
        strength = auto.AI_DEFAULT_STRENGTH
    if not math.isfinite(strength):
        strength = auto.AI_DEFAULT_STRENGTH
    strength = max(0.0, min(1.0, strength))
    try:
        if auto.suggest_ai is not auto._ORIG_SUGGEST_AI:
            d, note, model = auto.suggest_ai(
                src, config, intent=intent, strength=strength)
            return {"adjustments": d or {}, "mask_ops": [], "note": note, "model": model, "thinking": ""}
        existing_masks = req.get("existing_masks") if isinstance(req.get("existing_masks"), list) else None
        allow_masks = False if ws.media_type == "video" else bool(req.get("allow_masks", True))
        thinking_effort = str(req.get("thinking_effort") or "").strip() or None
        raw_budget = req.get("thinking_budget")
        thinking_budget = (
            int(raw_budget)
            if isinstance(raw_budget, (int, float))
            and not isinstance(raw_budget, bool)
            and math.isfinite(float(raw_budget))
            else None
        )
        res = auto.suggest_ai_rich(
            src, config, intent=intent, strength=strength,
            existing_masks=existing_masks, allow_masks=allow_masks,
            thinking_effort=thinking_effort, thinking_budget=thinking_budget,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {
        "adjustments": res.get("adjustments") or {},
        "mask_ops": [] if ws.media_type == "video" else (res.get("mask_ops") or []),
        "note": res.get("note", ""),
        "model": res.get("model", ""),
        "thinking": res.get("thinking", ""),
    }


def _ai_config_from(raw) -> dict | None:
    """请求体里的 config 字段 -> ai_providers.resolve_endpoint 接受的 dict（可缺省）。"""
    if isinstance(raw, dict):
        return {
            "provider_id": raw.get("provider_id") or raw.get("providerId") or "",
            "format": raw.get("format") or "",
            "base_url": raw.get("base_url") or raw.get("baseUrl") or "",
            "api_key": raw.get("api_key") or raw.get("apiKey") or "",
            "model": raw.get("model") or "",
        }
    return None


@app.get("/api/ai/config")
def api_ai_config_get(_=Depends(_auth)):
    """读取程序目录 api.json 配置（不存在则自动创建）。"""
    return ai_providers.load_config()


@app.put("/api/ai/config")
def api_ai_config_put(req: dict, _=Depends(_auth)):
    """保存多接口、多模型配置到 api.json。"""
    return ai_providers.save_config(req)


@app.post("/api/ai/test")
def api_ai_test(req: AiTestReq, _=Depends(_auth)):
    """测试 AI 端点连通性并拉取可用模型列表（支持 4 种协议格式）。"""
    c = req.config
    base = c.base_url.strip().rstrip("/")
    key = c.api_key.strip()
    fmt = ai_providers.normalize_format(c.format)
    if not (base and key):
        raise HTTPException(status_code=400, detail="请填写 URL 与 API Key")
    try:
        if fmt == ai_providers.FORMAT_OPENAI_CHAT:
            models = auto.fetch_models(base, key)
        else:
            models = ai_providers.fetch_models(fmt, base, key)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"连接失败：{exc}")
    return {"ok": True, "models": models}


@app.post("/api/ai/chat")
def api_ai_chat(req: AiChatReq, _=Depends(_auth)):
    """多模态对话 / 调色参数生成（统一经由 api.json 适配多协议，支持自定义思考深度）。"""
    override = {"provider_id": req.provider_id, "model": req.model} if (req.provider_id or req.model) else None
    ep = ai_providers.resolve_endpoint(override, role="llm")
    if ep is None:
        raise HTTPException(status_code=400, detail="未配置对话模型：请在「接口设置」中添加接口并选择模型")
    try:
        text, thinking = ai_providers.chat_completion_detailed(
            ep,
            req.messages,
            temperature=float(req.temperature),
            max_tokens=int(req.max_tokens),
            thinking_effort=req.thinking_effort or None,
            thinking_budget=req.thinking_budget,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if not text.strip():
        raise HTTPException(status_code=502, detail="AI 没有返回文本内容")
    return {
        "text": text,
        "thinking": thinking,
        "model": ep["model"],
        "format": ep["format"],
        "provider_id": ep["provider_id"],
    }


@app.post("/api/ai/masks/resolve")
def api_ai_masks_resolve(req: AiMaskResolveReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.media_type == "video":
        return {"mask_ops": []}
    with _state_lock:
        src = np.array(ws.doc.active_full, copy=True) if ws.doc.active_full is not None else None
    sanitized = auto.sanitize_ai_masks(req.masks, float(req.strength))
    resolved = auto.resolve_ai_mask_ops(src, sanitized)
    return {"mask_ops": resolved}


@app.post("/api/ai/image-edit")
async def api_ai_image_edit(
    prompt: str = Form(...),
    image: UploadFile = File(...),
    provider_id: str = Form(default=""),
    model: str = Form(default=""),
    size: str = Form(default=""),
    _=Depends(_auth),
):
    """AI 生图 / 图像编辑（OpenAI /images/edits 或 Gemini 原生图像生成）。"""
    override = {"provider_id": provider_id, "model": model} if (provider_id or model) else None
    ep = ai_providers.resolve_endpoint(override, role="image")
    if ep is None:
        raise HTTPException(status_code=400, detail="未配置生图模型：请在「AI 接口管理」中选择默认生图模型")
    img_bytes = await image.read()
    mime = image.content_type or "image/jpeg"
    try:
        out_bytes, out_mime = ai_providers.image_edit(
            ep, prompt, img_bytes, mime_type=mime, size=size,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return Response(
        content=out_bytes,
        media_type=out_mime,
        headers={"X-Ai-Model": ep["model"], "X-Ai-Format": ep["format"]},
    )


@app.post("/api/mask/ai")
def api_mask_ai(req: AiMaskReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.media_type == "video":
        raise HTTPException(status_code=400, detail="视频编辑时蒙版不可用")
    cur_doc = _require_doc(ws)
    with _state_lock:
        src = np.array(cur_doc.active_full, copy=True)
    try:
        return segment.segment_local(src, req.target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


# ------------------------------------------------------------ 本地分割模型
@app.get("/api/ai/models")
def api_ai_models(_=Depends(_auth)):
    """本地像素级引擎状态：onnxruntime 可用性 + 各模型文件就绪情况。"""
    return {"runtime": segment.has_runtime(), "ready": segment.models_ready(),
            "models": segment.models_status()}


@app.post("/api/ai/models/download")
def api_ai_models_download(_=Depends(_auth)):
    """启动（或继续）后台下载全部本地模型；进度轮询 /api/ai/models/progress。"""
    if not segment.has_runtime():
        raise HTTPException(status_code=400,
                            detail="未安装 onnxruntime：pip install onnxruntime")
    return segment.start_download()


@app.get("/api/ai/models/progress")
def api_ai_models_progress(_=Depends(_auth)):
    return segment.download_progress()


@app.post("/api/ai/depth-relight")
def api_ai_depth_relight(req: DepthRelightReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.media_type == "video":
        raise HTTPException(status_code=400, detail="视频编辑时蒙版不可用")
    cur_doc = _require_doc(ws)
    with _state_lock:
        src = np.array(cur_doc.active_full, copy=True)
    try:
        return auto.suggest_depth_relight(
            src, preset=req.preset, strength=req.strength,
            near_bias=req.near_bias, masks_only=req.masks_only)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/ai/dof/pick")
def api_ai_dof_pick(req: DepthDofPickReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    cur_doc = _require_doc(ws)
    try:
        with _state_lock:
            return cur_doc.pick_dof_focus(req.x, req.y, dof_range=req.dof_range)
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/ai/dof")
def api_ai_dof(req: DepthDofReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    cur_doc = _require_doc(ws)
    try:
        with _state_lock:
            res = cur_doc.apply_dof(
                req.focus, req.aperture,
                dof_range=req.dof_range,
                bokeh_highlight=req.bokeh_highlight,
            )
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=502, detail=str(exc))
    _sync_sources(tab_id)
    return res


@app.post("/api/ai/dof/clear")
def api_ai_dof_clear(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    with _state_lock:
        serial = ws.doc.clear_dof()
    _sync_sources(tab_id)
    return {"serial": serial, "active": False}


@app.post("/api/ai/color-match")
async def api_ai_color_match(
    file: UploadFile | None = File(default=None),
    ref_id: int | None = Form(default=None),
    strength: float = Form(default=0.75),
    protect_subject: bool = Form(default=False),
    _=Depends(_auth),
    tab_id: str = Depends(_tab_id),
):
    ws = _get_ws(tab_id)
    cur_doc = _require_doc(ws)
    with _state_lock:
        src = np.array(cur_doc.active_full, copy=True)
        ref_arr = None
        if ref_id is not None:
            entry = ws.library.get(ref_id)
            if entry is None or entry["doc"].active_full is None:
                raise HTTPException(status_code=400, detail="参考图像不在图库中")
            ref_arr = np.array(entry["doc"].active_full, copy=True)
    if ref_arr is None:
        if file is None:
            raise HTTPException(status_code=400, detail="请上传参考图像或选择图库中的图像")
        data = await file.read()
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise HTTPException(status_code=400, detail="无法解码参考图像")
        ref_arr = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    try:
        return auto.match_reference_color(
            src, ref_arr, strength=strength, protect_subject=protect_subject)
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/histogram")
def api_histogram(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    src = ws.last_frames.get(FULL)
    if src is None:
        src = ws.last_frames.get(PREVIEW)
    if src is None:
        src = ws.doc.preview_src
    if src is None:
        src = ws.doc.source
    if src is None:
        return {"master": [0.0] * HIST_BINS, "red": [0.0] * HIST_BINS,
                "green": [0.0] * HIST_BINS, "blue": [0.0] * HIST_BINS}
    hist = linear_histograms(src)
    return {k: [float(v) for v in arr] for k, arr in hist.items()}


# ------------------------------------------------------------ 多标签页管理
class TabReq(BaseModel):
    tab_id: str


@app.post("/api/tabs/select")
def api_tab_select(req: TabReq, _=Depends(_auth)):
    tid = (req.tab_id or "default").strip() or "default"
    ws = _get_ws(tid)
    _sync_sources(tid)
    cur_v = ws.videos.current()
    return {
        "tab_id": tid,
        "media_type": ws.media_type,
        "images": ws.library.listing(ws.current_image_id()),
        "videos": ws.videos.listing(),
        "current_video": cur_v.to_summary(current=True) if cur_v else None,
        "lut": ws.lut_info(),
    }


@app.post("/api/tabs/close")
def api_tab_close(req: TabReq, _=Depends(_auth)):
    tid = (req.tab_id or "").strip()
    if not tid:
        return {"ok": True}
    with _state_lock:
        ws = _workspaces.get(tid)
        if ws is not None:
            ws.cleanup()
            if tid != "default":
                _workspaces.pop(tid, None)
            else:
                _set_ws_doc(ws, Document())
    if loop is not None:
        loop.clear_tab(tid)
    return {"ok": True}


# ------------------------------------------------------------ 视频导入 / 预览 / 截切 / 合并 / LUT 烧入
def _tab_video_dir(tab_id: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in tab_id) or "default"
    d = os.path.join(_VIDEO_TMP_ROOT, safe)
    os.makedirs(d, exist_ok=True)
    return d


def _load_video_frame_into_ws(ws: Workspace, asset: video_ops.VideoAsset,
                              time_sec: float | None = None) -> tuple[float, int]:
    t = asset.current_time if time_sec is None else float(time_sec)
    rgb, actual_t, frame_idx = video_ops.read_frame_at(asset, t)
    asset.current_time = actual_t
    d = Document(name=asset.name)
    d._set_source_array(rgb)
    with _state_lock:
        _set_ws_doc(ws, d)
    _sync_sources(ws.tab_id)
    return actual_t, frame_idx


class VideoOpenReq(BaseModel):
    path: str


class VideoSelectReq(BaseModel):
    id: int
    time: float | None = None


class VideoSeekReq(BaseModel):
    time: float


class VideoTrimReq(BaseModel):
    id: int | None = None
    start: float
    end: float
    replace: bool = False
    name: str = ""


class VideoSetTrimReq(BaseModel):
    id: int | None = None
    start: float
    end: float


class VideoMergeReq(BaseModel):
    ids: list[int]
    name: str = ""


class LutConfigReq(BaseModel):
    enabled: bool | None = None
    strength: float | None = None


class LutExportReq(BaseModel):
    adjustments: dict = {}
    size: int = 33
    title: str = "FernLens Grade"


class VideoExportReq(BaseModel):
    video_ids: list[int] | None = None
    adjustments: dict = {}
    use_lut: bool = True
    lut_strength: float | None = None
    output_path: str = ""


@app.post("/api/video/open")
def api_video_open(req: VideoOpenReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.media_type == "photo":
        raise HTTPException(status_code=400, detail="当前标签页已导入照片，不能再导入视频。请新建标签页后导入。")
    if not os.path.isfile(req.path):
        raise HTTPException(status_code=400, detail=f"找不到视频文件：{req.path}")
    try:
        vid = ws.videos.next_id()
        asset, first_rgb = video_ops.probe_video(req.path, vid, temp_file=False)
        ws.videos.add(asset)
        d = Document(name=asset.name)
        d._set_source_array(first_rgb)
        with _state_lock:
            _set_ws_doc(ws, d)
        _sync_sources(tab_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "video": asset.to_summary(current=True),
        "videos": ws.videos.listing(),
        "media_type": ws.media_type,
        "lut": ws.lut_info(),
    }


@app.post("/api/video/open-upload")
async def api_video_open_upload(file: UploadFile = File(...), _=Depends(_auth),
                                tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.media_type == "photo":
        raise HTTPException(status_code=400, detail="当前标签页已导入照片，不能再导入视频。请新建标签页后导入。")
    filename = file.filename or "video.mp4"
    ext = os.path.splitext(filename)[1].lower() or ".mp4"
    tmp_path = os.path.join(_tab_video_dir(tab_id), f"in_{uuid.uuid4().hex[:10]}{ext}")
    try:
        with open(tmp_path, "wb") as fp:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                fp.write(chunk)
        vid = ws.videos.next_id()
        base_name = os.path.splitext(os.path.basename(filename))[0]
        asset, first_rgb = video_ops.probe_video(tmp_path, vid, name=base_name, temp_file=True)
        ws.videos.add(asset)
        d = Document(name=asset.name)
        d._set_source_array(first_rgb)
        with _state_lock:
            _set_ws_doc(ws, d)
        _sync_sources(tab_id)
    except Exception as exc:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise HTTPException(status_code=400, detail=f"视频导入失败：{exc}")
    return {
        "video": asset.to_summary(current=True),
        "videos": ws.videos.listing(),
        "media_type": ws.media_type,
        "lut": ws.lut_info(),
    }


@app.get("/api/video/library")
def api_video_library(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    cur = ws.videos.current()
    return {
        "videos": ws.videos.listing(),
        "current": cur.to_summary(current=True) if cur else None,
        "media_type": ws.media_type,
        "lut": ws.lut_info(),
        "ffmpeg": video_ops.has_ffmpeg(),
    }


@app.post("/api/video/select")
def api_video_select(req: VideoSelectReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    asset = ws.videos.get(req.id)
    if asset is None:
        raise HTTPException(status_code=404, detail="视频片段不在图库中")
    ws.videos.current_id = asset.id
    try:
        actual_t, _ = _load_video_frame_into_ws(ws, asset, req.time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "video": asset.to_summary(current=True),
        "videos": ws.videos.listing(),
        "time": round(actual_t, 3),
        "serial": ws.doc.serial,
    }


@app.post("/api/video/remove")
def api_video_remove(req: SelectReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.videos.get(req.id) is None:
        raise HTTPException(status_code=400, detail="视频片段不在图库中")
    was_cur = ws.videos.current_id == req.id
    nxt = ws.videos.remove(req.id)
    if nxt is None:
        with _state_lock:
            _set_ws_doc(ws, Document())
        _sync_sources(tab_id)
    elif was_cur:
        _load_video_frame_into_ws(ws, nxt)
    return {
        "videos": ws.videos.listing(),
        "current": nxt.to_summary(current=True) if nxt else None,
        "media_type": ws.media_type,
    }


@app.get("/api/video/{video_id}/thumb")
def api_video_thumb(video_id: int, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    asset = ws.videos.get(video_id)
    if asset is None or not asset.thumb_jpeg:
        raise HTTPException(status_code=404, detail="视频缩略图不存在")
    return Response(content=asset.thumb_jpeg, media_type="image/jpeg")


@app.post("/api/video/seek")
def api_video_seek(req: VideoSeekReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    asset = ws.videos.current()
    if asset is None:
        raise HTTPException(status_code=400, detail="未打开视频")
    try:
        actual_t, frame_idx = _load_video_frame_into_ws(ws, asset, req.time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "time": round(actual_t, 3),
        "frame_index": frame_idx,
        "serial": ws.doc.serial,
        "width": asset.width,
        "height": asset.height,
    }


@app.post("/api/video/set-trim")
def api_video_set_trim(req: VideoSetTrimReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    asset = ws.videos.get(req.id) if req.id is not None else ws.videos.current()
    if asset is None:
        raise HTTPException(status_code=400, detail="未找到视频片段")
    s = float(np.clip(req.start, 0.0, max(0.0, asset.duration - 0.05)))
    e = float(np.clip(req.end, s + 0.05, asset.duration))
    asset.trim_start = s
    asset.trim_end = e
    return {"video": asset.to_summary(current=(asset.id == ws.videos.current_id)),
            "videos": ws.videos.listing()}


@app.post("/api/video/trim")
def api_video_trim(req: VideoTrimReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    """将视频片段按 [start, end] 真实截切为新视频（或替换原片段）并展示在胶卷条。"""
    ws = _get_ws(tab_id)
    asset = ws.videos.get(req.id) if req.id is not None else ws.videos.current()
    if asset is None:
        raise HTTPException(status_code=400, detail="未找到要截切的视频")
    try:
        new_id = ws.videos.next_id()
        trimmed, first_rgb = video_ops.trim_video_clip(
            asset, req.start, req.end, _tab_video_dir(tab_id), new_id, new_name=req.name)
        if req.replace:
            ws.videos.remove(asset.id)
        ws.videos.add(trimmed)
        d = Document(name=trimmed.name)
        d._set_source_array(first_rgb)
        with _state_lock:
            _set_ws_doc(ws, d)
        _sync_sources(tab_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "video": trimmed.to_summary(current=True),
        "videos": ws.videos.listing(),
    }


@app.post("/api/video/merge")
def api_video_merge(req: VideoMergeReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    """将多段已导入视频合并为一段新视频并展示在胶卷条。"""
    ws = _get_ws(tab_id)
    clips = [ws.videos.get(i) for i in req.ids]
    clips = [c for c in clips if c is not None]
    if len(clips) < 2:
        raise HTTPException(status_code=400, detail="请至少选择 2 段有效视频进行合并")
    try:
        new_id = ws.videos.next_id()
        merged, first_rgb = video_ops.merge_video_clips(
            clips, _tab_video_dir(tab_id), new_id, new_name=req.name)
        ws.videos.add(merged)
        d = Document(name=merged.name)
        d._set_source_array(first_rgb)
        with _state_lock:
            _set_ws_doc(ws, d)
        _sync_sources(tab_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "video": merged.to_summary(current=True),
        "videos": ws.videos.listing(),
    }


# ------------------------------------------------------------ 3D LUT (.cube) 导入/配置/导出
@app.post("/api/lut/upload")
async def api_lut_upload(file: UploadFile = File(...), _=Depends(_auth),
                         tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    data = await file.read()
    try:
        text = data.decode("utf-8", errors="ignore")
        name = os.path.splitext(os.path.basename(file.filename or "LUT"))[0]
        lut = video_ops.parse_cube_lut(text, name=name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"LUT 解析失败：{exc}")
    ws.lut = lut
    ws.lut_enabled = True
    ws.lut_strength = 100.0
    return {"lut": ws.lut_info()}


@app.post("/api/lut/config")
def api_lut_config(req: LutConfigReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if ws.lut is None:
        return {"lut": None}
    if req.enabled is not None:
        ws.lut_enabled = bool(req.enabled)
    if req.strength is not None:
        ws.lut_strength = float(np.clip(req.strength, 0.0, 100.0))
    return {"lut": ws.lut_info()}


@app.post("/api/lut/clear")
def api_lut_clear(_=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    ws.lut = None
    return {"lut": None}


@app.post("/api/lut/export")
def api_lut_export(req: LutExportReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    params = adjustments_from_dict(req.adjustments)
    lut, lut_str = ws.active_lut()
    text = video_ops.export_adjustments_to_cube(
        params, size=req.size, title=req.title or "FernLens Grade",
        extra_lut=lut, lut_strength=lut_str,
    )
    return Response(
        content=text.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="fernlens-grade.cube"'},
    )


# ------------------------------------------------------------ 视频烧入 LUT 与调色导出
@app.post("/api/video/export")
def api_video_export(req: VideoExportReq, _=Depends(_auth), tab_id: str = Depends(_tab_id)):
    ws = _get_ws(tab_id)
    if req.video_ids:
        clips = [ws.videos.get(i) for i in req.video_ids]
        clips = [c for c in clips if c is not None]
    else:
        cur = ws.videos.current()
        clips = [cur] if cur is not None else []
    if not clips:
        raise HTTPException(status_code=400, detail="没有可导出的视频片段")

    params = adjustments_from_dict(req.adjustments)
    params.masks = []
    lut, lut_str = ws.active_lut() if req.use_lut else (None, 0.0)
    if req.use_lut and ws.lut is not None and req.lut_strength is not None:
        lut = ws.lut
        lut_str = float(np.clip(req.lut_strength / 100.0, 0.0, 1.0))

    job_id = uuid.uuid4().hex[:12]
    safe_base = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in clips[0].name).strip() or "video"
    filename = f"{safe_base}_graded.mp4"
    out_path = req.output_path.strip() if req.output_path.strip() else os.path.join(
        _tab_video_dir(tab_id), f"export_{job_id}.mp4")
    if not os.path.splitext(out_path)[1]:
        out_path += ".mp4"

    job = {
        "job_id": job_id,
        "status": "running",
        "progress": 0,
        "done_frames": 0,
        "total_frames": 0,
        "error": "",
        "path": out_path,
        "filename": filename,
    }
    _export_jobs[job_id] = job

    def _progress(done: int, total: int):
        job["done_frames"] = int(done)
        job["total_frames"] = int(total)
        job["progress"] = int(round(100.0 * done / max(total, 1)))

    def _run_export():
        try:
            video_ops.export_graded_video(
                clips, params, out_path,
                lut=lut, lut_strength=lut_str,
                on_progress=_progress,
            )
            job["progress"] = 100
            job["status"] = "done"
        except Exception as exc:
            traceback.print_exc()
            job["status"] = "error"
            job["error"] = str(exc)

    if SYNC_MODE:
        _run_export()
    else:
        threading.Thread(target=_run_export, daemon=True, name=f"export-{job_id}").start()

    return {"job_id": job_id, "status": job["status"], "progress": job["progress"],
            "filename": filename, "output_path": out_path}


@app.get("/api/video/export/status/{job_id}")
def api_video_export_status(job_id: str, _=Depends(_auth)):
    job = _export_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    return {
        "job_id": job_id,
        "status": job["status"],
        "progress": job["progress"],
        "done_frames": job["done_frames"],
        "total_frames": job["total_frames"],
        "error": job["error"],
        "filename": job["filename"],
        "output_path": job["path"],
    }


@app.get("/api/video/export/download/{job_id}")
def api_video_export_download(job_id: str, _=Depends(_auth)):
    job = _export_jobs.get(job_id)
    if job is None or job["status"] != "done" or not os.path.exists(job["path"]):
        raise HTTPException(status_code=404, detail="导出文件尚未就绪")
    return FileResponse(job["path"], media_type="video/mp4", filename=job["filename"])


# ------------------------------------------------------------ WebSocket
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str = Query(default=""),
                      tab_id: str = Query(default="")):
    if _token and not _token_matches(token, _token):
        await ws.close(code=4401)
        return
    await ws.accept()
    _clients.add(ws)
    init_tab = (tab_id or "").strip() or None
    if init_tab:
        _client_tabs[ws] = init_tab
    try:
        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
            except ValueError:
                continue
            mtype = data.get("type")
            if mtype == "subscribe":
                sub_tab = str(data.get("tab_id") or "default").strip() or "default"
                _client_tabs[ws] = sub_tab
                continue
            if mtype != "render":
                continue
            kind = data.get("kind") or PREVIEW
            if kind not in (PREVIEW, FULL):
                continue
            try:
                rid = int(data.get("rid") or 0)
            except (TypeError, ValueError):
                continue
            try:
                edge = int(data.get("edge") or 0)
            except (TypeError, ValueError):
                edge = 0
            req_tab_id = str(data.get("tab_id") or "default").strip() or "default"
            _client_tabs[ws] = req_tab_id
            wsp = _get_ws(req_tab_id)
            params = adjustments_from_dict(data.get("adjustments"))
            if wsp.media_type == "video":
                params.masks = []
            lut, lut_str = wsp.active_lut()
            loop.submit(params, kind, client_rid=rid, edge=edge,
                        tab_id=req_tab_id, lut=lut, lut_strength=lut_str)
    except WebSocketDisconnect:
        pass
    finally:
        _clients.discard(ws)
        _client_tabs.pop(ws, None)


# ------------------------------------------------------------ 静态托管（打包后 Electron 直接加载本服务）
def _dist_dir() -> str:
    if getattr(sys, "frozen", False):     # PyInstaller：datas 落在 _MEIPASS/frontend_dist
        bundled = os.path.join(getattr(sys, "_MEIPASS", ""), "frontend_dist")
        if os.path.isdir(bundled):
            return bundled
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend", "dist")


_DIST_DIR = _dist_dir()
if os.path.isdir(_DIST_DIR):
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=_DIST_DIR, html=True), name="ui")


# ------------------------------------------------------------ 启动
def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    global _token
    ai_providers.ensure_config_file()
    parser = argparse.ArgumentParser(description="FernLens 本地服务端")
    parser.add_argument("--port", type=int, default=0, help="监听端口（0=自动）")
    parser.add_argument("--token", default="", help="访问令牌（默认随机生成）")
    parser.add_argument("--no-auth", action="store_true", help="关闭令牌校验")
    args = parser.parse_args()

    _token = "" if args.no_auth else (args.token or secrets.token_hex(8))
    port = args.port or _free_port()

    import uvicorn
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    print(f"FERNLENS_SERVER_READY http://127.0.0.1:{port} token={_token}", flush=True)
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
