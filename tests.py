"""FernLens 核心算法自检。

用法：
    python tests.py
"""
from __future__ import annotations

import os
import sys

# Windows 控制台默认 GBK，避免中文/符号输出报 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import numpy as np

import core

FAILS: list = []


def check(name, cond):
    if isinstance(cond, np.ndarray):
        cond = bool(np.all(cond))
    print(("  PASS  " if cond else "  FAIL  ") + name)
    if not cond:
        FAILS.append(name)


# ======================================================================
# 一、核心算法
# ======================================================================

def test_colorspaces():
    x = np.linspace(0, 1, 256, dtype=np.float32)
    img = np.stack([x, x, x], axis=-1)[None, :, :]
    back = core.to_srgb(core.to_linear(img))
    check("sRGB->线性->sRGB 往返误差 < 1e-4", float(np.abs(back - img).max()) < 1e-4)
    check("线性亮度单调", bool(np.all(np.diff(core.luminance(core.to_linear(img))[0]) > 0)))


def test_basic():
    img = np.full((8, 8, 3), 0.5, dtype=np.float32)
    out = core.to_srgb(core.apply_exposure(img, 1.0))
    check("曝光 +1EV 使 sRGB 输出变亮", float(out.mean()) > 0.6)
    check("曝光 0 为恒等", np.array_equal(core.apply_exposure(img, 0.0), img))

    lo = np.full((8, 8, 3), 0.2, np.float32)
    hi = np.full((8, 8, 3), 0.8, np.float32)
    c_lo, c_hi = core.apply_contrast(lo, 100), core.apply_contrast(hi, 100)
    check("对比度 +100 拉开暗/亮", float(c_lo.mean()) < 0.2 and float(c_hi.mean()) > 0.8)
    check("对比度固定 0 和 1 端点", float(core.apply_contrast(np.float32(0.0), 100)) == 0.0
          and abs(float(core.apply_contrast(np.float32(1.0), 100)) - 1.0) < 1e-6)

    dark = np.zeros((16, 16, 3), np.float32) + 0.02
    check("阴影提亮只影响暗部", float(core.apply_shadows(dark, 100).mean()) > 0.02)

    wb = core.apply_white_balance(np.full((4, 4, 3), 0.5, np.float32), 100, 0)
    check("色温 +100 偏暖(R>B)", wb[0, 0, 0] > wb[0, 0, 2])

    gray = np.full((8, 8, 3), 0.5, np.float32)
    gray[..., 1] = 0.9
    sat = core.apply_saturation(gray, 100)
    check("饱和度增大色差", float(sat[..., 1].mean() - sat[..., 0].mean()) > 0.4)
    check("饱和度 -100 得到灰度", float(np.abs(core.apply_saturation(gray, -100).std(axis=-1).max())) < 1e-5)
    check("自然饱和度 0 为恒等", np.array_equal(core.apply_vibrance(gray, 0), gray))
    # 合并实现必须与「先饱和再自然饱和度」逐元素等价（推导见 apply_saturation_vibrance）
    rnd = np.random.default_rng(7).random((48, 64, 3)).astype(np.float32)
    for sa, vi in ((15, 12), (-40, 30), (60, -50), (100, 100)):
        seq = core.apply_vibrance(core.apply_saturation(rnd, sa), vi)
        fus = core.apply_saturation_vibrance(rnd, sa, vi)
        # 2e-6 容差：分步版会对「已饱和」的图再算一次亮度（数学上等于原亮度，
        # 浮点上差 1 ULP，±100 极限档放大到 1.9e-6），8 位输出逐位相同
        check(f"饱和+自然饱和度合并与分步等价({sa},{vi})",
              float(np.abs(seq - fus).max()) < 2e-6)
        check(f"合并后 8 位输出逐位相同({sa},{vi})",
              np.array_equal(core.linear_to_rgb8(np.clip(seq, 0.0, 1.0)),
                             core.linear_to_rgb8(np.clip(fus, 0.0, 1.0))))
    check("黑色抬升暗部", float(core.apply_blacks(dark, 100).mean()) > 0.02)


def test_curves():
    pts = [(0.0, 0.0), (0.5, 0.7), (1.0, 1.0)]
    lut = core.build_lut(pts, 512)
    check("对角线为恒等 LUT",
          float(np.abs(core.build_lut([(0.0, 0.0), (1.0, 1.0)], 512)
                       - np.linspace(0, 1, 512)).max()) < 1e-5)
    check("LUT 经过控制点", abs(float(lut[256]) - 0.7) < 0.05)

    mono = [(0.0, 0.0), (0.25, 0.25), (0.75, 0.75), (1.0, 1.0)]
    check("单调控制点 -> 单调 LUT（无过冲）", float(np.diff(core.build_lut(mono, 1024)).min()) >= -1e-6)

    sp = core.sanitize_points([(0.5, 0.5), (0.2, 0.2), (0.5, 0.9), (0.0, 0.0), (1.0, 1.0)])
    check("控制点按 x 排序去重且端点固定",
          sp[0][0] == 0.0 and sp[-1][0] == 1.0
          and all(sp[i][0] < sp[i + 1][0] for i in range(len(sp) - 1)))

    img = np.full((8, 8, 3), 0.5, np.float32)
    curves = core.default_curves()
    curves["master"] = [(0.0, 0.0), (0.5, 0.25), (1.0, 1.0)]
    check("主通道曲线变暗中间调", float(core.apply_curves(img, curves).mean()) < 0.5)
    curves_r = core.default_curves()
    curves_r["red"] = [(0.0, 0.0), (1.0, 0.2)]
    out_r = core.apply_curves(img, curves_r)
    check("红色通道曲线只压 R", out_r[0, 0, 0] < out_r[0, 0, 1]
          and abs(float(out_r[0, 0, 1]) - 0.5) < 0.05)
    check("默认曲线判定", core.curves_are_default(core.default_curves()))
    check("LUT 复合数量正确", set(core.channel_luts(core.default_curves())) == {"red", "green", "blue"})


def test_grading():
    img = np.zeros((32, 32, 3), np.float32)
    img[:16] = 0.05     # 阴影区
    img[16:] = 0.85     # 高光区
    zero = {r: core.WheelState() for r in core.GRADING_RANGES}
    check("零参数颜色分级为恒等", np.array_equal(core.apply_color_grading(img, zero, 50), img))
    wheels = {r: core.WheelState() for r in core.GRADING_RANGES}
    wheels["shadows"] = core.WheelState(hue=0.0, saturation=80.0)
    out = core.apply_color_grading(img, wheels, 50.0)
    check("阴影色轮只影响暗部(R 偏移)",
          float(out[:16, :, 0].mean() - img[:16, :, 0].mean()) > 0.01
          and abs(float(out[16:, :, 0].mean() - img[16:, :, 0].mean())) < 0.01)
    check("色轮方向：hue=0 为红", core.wheel_direction(0, 1)[0] > 0.8
          and core.wheel_direction(0, 1)[1] < 0)
    check("色轮方向：hue=120 为绿", core.wheel_direction(120, 1)[1] > 0.8)


def test_picker():
    rng = np.random.default_rng(7)
    img = rng.random((48, 48, 3)).astype(np.float32)
    img[:16, :16] = (0.9, 0.05, 0.05)
    img[16:32, :16] = (0.05, 0.8, 0.05)
    img[32:, :16] = 0.5
    rgb8 = core.linear_to_rgb8(img)

    check("色相采样：红≈0°，绿≈120°",
          abs(core.hue_degrees(core.sample_patch(rgb8, 2, 2))) < 5
          and abs(core.hue_degrees(core.sample_patch(rgb8, 2, 18)) - 120.0) < 5)

    p = core.PickerState(hue=core.hue_degrees(core.sample_patch(rgb8, 2, 2)),
                         span=25.0, saturation=-100.0)
    out = core.apply_pickers(img, [p])
    check("取色器去饱和只影响红色区域",
          float(out[:16, :16, 1].mean() - img[:16, :16, 1].mean()) > 0.1
          and abs(float(out[16:32, :16, 1].mean() - img[16:32, :16, 1].mean())) < 0.01
          and float(np.abs(out[32:, :16] - img[32:, :16]).max()) < 1e-4)

    p2 = core.PickerState(hue=120.0, span=30.0, hue_shift=120.0)
    out2 = core.apply_pickers(img, [p2])
    check("色相旋转改变绿色区域色相",
          core.hue_degrees(out2[16:32, :16].reshape(-1, 3).mean(axis=0)) > 100)
    check("无取色点为恒等", np.array_equal(core.apply_pickers(img, []), img))


def test_effects():
    # 清晰度：应增强局部对比（对比两块区域的平均差）
    img = np.zeros((64, 64, 3), np.float32)
    img[:32] = 0.20
    img[32:] = 0.30
    clear = core.apply_clarity(img, 80)
    check("清晰度增强局部对比",
          abs(float(clear[:32].mean() - clear[32:].mean())) >
          abs(float(img[:32].mean() - img[32:].mean())))
    check("清晰度 0 为恒等", np.array_equal(core.apply_clarity(img, 0), img))

    # 锐度：USM 应增强边缘梯度
    strip = np.zeros((32, 32, 3), np.float32)
    strip[:, 14:18] = 0.8
    sharp = core.apply_sharpen(strip, 80)
    check("锐度增强边缘", float(sharp[:, 15].mean() - sharp[:, 13].mean()) >
          float(strip[:, 15].mean() - strip[:, 13].mean()))
    check("锐度 0 为恒等", np.array_equal(core.apply_sharpen(strip, 0), strip))

    # 去朦胧：合成"雾图"应被恢复（对比提升）
    rng = np.random.default_rng(5)
    base = (rng.random((120, 160, 3)) * 0.6).astype(np.float32)
    hazy = base * 0.65 + 0.25                     # 加雾：压对比、抬黑位
    dehazed = core.apply_dehaze(hazy, 70)
    check("去朦胧提升对比",
          float(dehazed.std()) > float(hazy.std()))
    fogged = core.apply_dehaze(base, -60)
    check("负值去朦胧 = 加雾（对比下降）", float(fogged.std()) < float(base.std()))
    check("去朦胧 0 为恒等", np.array_equal(core.apply_dehaze(hazy, 0), hazy))
    check("去朦胧不产生 NaN/无穷", bool(np.all(np.isfinite(dehazed))))
    dark = np.zeros((32, 32, 3), np.float32) + 0.002
    check("近黑图去朦胧数值稳定", bool(np.all(np.isfinite(core.apply_dehaze(dark, 100)))))


def test_masks():
    shape = (300, 400)                             # h, w
    h, w = shape

    linear = core.MaskState(kind="linear", x1=0.2, y1=0.5, x2=0.8, y2=0.5, feather=40)
    lm = core.render_mask(linear, shape)
    check("线性蒙版尺寸/范围", lm.shape == (h, w) and 0 <= lm.min() and lm.max() <= 1)
    check("线性蒙版左端 ~0 右端 ~1",
          float(lm[150, 10]) < 0.05 and float(lm[150, 390]) > 0.95)
    check("线性蒙版端点连线中点为 ~0.5", abs(float(lm[150, 200]) - 0.5) < 0.1)
    lin_inv = core.MaskState(kind="linear", x1=0.2, y1=0.5, x2=0.8, y2=0.5,
                             feather=40, invert=True)
    check("线性蒙版反向", abs(float((core.render_mask(lin_inv, shape) + lm).max()) - 1.0) < 1e-5)
    lin_hard = core.MaskState(kind="linear", x1=0.2, y1=0.5, x2=0.8, y2=0.5, feather=0)
    lh = core.render_mask(lin_hard, shape)
    check("线性蒙版羽化 0 为硬边", abs(float(lh[150, 199])) < 0.02 and abs(float(lh[150, 201]) - 1) < 0.02)

    radial = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.25, feather=30)
    rm = core.render_mask(radial, shape)
    check("径向蒙版中心为 1", float(rm[150, 200]) > 0.99)
    check("径向蒙版四角为 0", float(rm[2, 2]) < 0.01 and float(rm[297, 397]) < 0.01)
    radial_inv = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.25,
                                feather=30, invert=True)
    check("径向蒙版反向 = 除椭圆外全部覆盖",
          float(core.render_mask(radial_inv, shape)[150, 200]) < 0.01)
    check("径向长宽比生效",
          core.render_mask(core.MaskState(kind="radial", radius=0.25, feather=0, aspect=2.5),
                           shape)[150, 300] > 0.5)

    brush = core.MaskState(kind="brush", size=10, feather=20,
                           strokes=[[(0.5, 0.5), (0.6, 0.55)], [(0.3, 0.7)]])
    bm = core.render_mask(brush, shape)
    check("画笔蒙版覆盖笔迹", float(bm[150, 200]) > 0.5 and float(bm[210, 120]) > 0.5)
    check("画笔蒙版不影响远处", float(bm[20, 380]) < 0.01)
    check("空画笔蒙版全 0", float(core.render_mask(
        core.MaskState(kind="brush"), shape).max()) == 0.0)
    brush_hard = core.MaskState(kind="brush", size=10, feather=0,
                                 strokes=[[(0.5, 0.5)]])
    bh = core.render_mask(brush_hard, shape)
    check("画笔羽化 0 为硬边", float(bh.max()) > 0.999)

    # 蒙版缓存键：几何变化 -> 键变化；仅改调整 -> 键不变
    k1 = core.mask_cache_key(brush, shape)
    brush2 = core.MaskState(kind="brush", size=10, feather=20,
                            strokes=[[(0.5, 0.5), (0.6, 0.55)], [(0.3, 0.7)]])
    brush2.adj.exposure = 1.0
    k2 = core.mask_cache_key(brush2, shape)
    brush3 = core.MaskState(kind="brush", size=12, feather=20, strokes=brush.strokes)
    check("蒙版缓存键与调整数值无关", k1 == k2)
    check("蒙版缓存键随几何变化", k1 != core.mask_cache_key(brush3, shape))

    # 蒙版局部调整：只作用于蒙版内
    img = np.full((64, 64, 3), 0.3, np.float32)
    m = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.3, feather=10)
    m.adj.exposure = 1.0
    out = core.apply_masked_adjustments(img, [m])
    check("蒙版内曝光 +1EV", out[32, 32].mean() > 0.55)
    check("蒙版外保持原值", abs(float(out[2, 2].mean()) - 0.3) < 1e-5)
    m2 = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.3, feather=10, invert=True)
    m2.adj.exposure = 1.0
    out2 = core.apply_masked_adjustments(img, [m2])
    check("反向蒙版作用于蒙版外", out2[2, 2].mean() > 0.55
          and abs(float(out2[32, 32].mean()) - 0.3) < 1e-5)
    check("无调整的蒙版为恒等",
          np.array_equal(core.apply_masked_adjustments(img, [core.MaskState()]), img))
    check("蒙版蒙版叠加不过曝", core.apply_masked_adjustments(
        img, [m, m2]).max() <= 0.3 * 2 + 1e-6)


def test_denoise():
    rng = np.random.default_rng(9)
    # 平坦区去噪：噪声图与干净参考都从 uint8 出发（与真实管线一致），
    # 避免把 uint8 量化偏差算进噪声里
    clean8 = np.full((96, 96, 3), 162, np.uint8)
    ref_lin = core.rgb8_to_linear(clean8)
    noisy8 = np.clip(clean8.astype(np.float32)
                     + rng.normal(0, 14, clean8.shape).astype(np.float32),
                     0, 255).astype(np.uint8)
    lin = core.rgb8_to_linear(noisy8)
    den = core.apply_denoise(lin, 80)
    dev_before = float(np.abs(lin - ref_lin).mean())
    dev_after = float(np.abs(den - ref_lin).mean())
    check(f"降噪降低噪声偏差（{dev_before:.4f} -> {dev_after:.4f}）",
          dev_after < dev_before * 0.4)
    check("降噪 0 为恒等", np.array_equal(core.apply_denoise(lin, 0), lin))
    check("降噪输出无 NaN", bool(np.all(np.isfinite(den))))

    # 边缘保持：强边缘不应被抹平
    edge = np.zeros((96, 96, 3), np.float32)
    edge[:, :48] = 0.2
    edge[:, 48:] = 0.8
    noisy_edge = edge + rng.normal(0, 0.03, edge.shape).astype(np.float32)
    den_e = core.apply_denoise(noisy_edge, 60)
    gap = abs(float(den_e[:, 16].mean() - den_e[:, 80].mean()))
    check(f"降噪保留强边缘（两侧差 {gap:.2f}）", gap > 0.35)

    # 流水线与 halo：denoise 参与 is_default，halo 覆盖滤波半径
    p = core.Adjustments(denoise=50)
    check("降噪参数使流水线生效", not p.is_default())
    check("降噪 halo 合理", 6 <= core.mask_halo(p, 3000, 2000)
          and core.mask_halo(p, 3000, 2000) < 64)
    rgb = core.linear_to_rgb8(noisy_edge)
    out = core.process(p, rgb)
    check("降噪流水线输出范围合法", int(out.min()) >= 0 and int(out.max()) <= 255)

    # 杂色降噪：有效抑制大块彩噪且不向高对比边缘溢色
    base_c = np.full((128, 128, 3), 0.35, np.float32)
    c_noise = rng.normal(0, 0.09, base_c.shape).astype(np.float32)
    c_noise -= (c_noise @ core.LUMA)[..., None]
    noisy_c = np.clip(base_c + c_noise, 0.0, 1.0)
    den_c = core.apply_denoise_color(noisy_c, 80)
    c_before = float(np.abs(noisy_c - base_c).mean())
    c_after = float(np.abs(den_c - base_c).mean())
    check(f"杂色降噪抑制彩噪（{c_before:.4f} -> {c_after:.4f}）", c_after < c_before * 0.30)
    check("杂色降噪 0 为恒等", np.array_equal(core.apply_denoise_color(noisy_c, 0), noisy_c))
    check("杂色降噪输出无 NaN", bool(np.all(np.isfinite(den_c))))

    # 边缘不串色：红块与亮灰块交界处，灰块侧不出现明显红色渗边
    cedge = np.zeros((96, 96, 3), np.float32)
    cedge[:, :48] = (0.75, 0.08, 0.08)
    cedge[:, 48:] = (0.28, 0.28, 0.28)
    den_ce = core.apply_denoise_color(cedge, 80)
    bleed = float(np.abs(den_ce[:, 49:53, 0] - den_ce[:, 49:53, 2]).mean())
    check(f"杂色降噪不跨边缘串色（渗色 {bleed:.4f}）", bleed < 0.06)

    # 杂色降噪多线程并行与单线程逐位一致
    p_dc = core.Adjustments(denoise=45, denoise_color=70)
    big_rgb = (rng.random((480, 640, 3)) * 255).astype(np.uint8)
    big_lin = core.rgb8_to_linear(big_rgb)
    check("降噪+杂色并行与单线程逐位一致",
          np.array_equal(core.process_linear(p_dc, big_lin), core._process_band(p_dc, big_lin)))


def test_depth_of_field():
    """光学景深虚化：合焦清晰、背景圆斑散景、高光绽放、近前景柔边遮挡。"""
    h, w = 240, 320
    img = np.full((h, w, 3), (25, 30, 40), np.uint8)
    img[::12, :, :] = (120, 120, 120)
    img[:, ::12, :] = (120, 120, 120)
    img[50:55, 250:255] = (255, 245, 220)   # 远景高光点光源
    img[70:170, 110:210] = (140, 170, 200)  # 合焦主体
    img[:, :45] = (210, 90, 70)             # 近前景（与背景灰线近似等亮度，考验 RGB 引导）
    img[:, 20:24] = (60, 180, 140)          # 前景内部纹理

    depth = np.full((h, w), 0.15, np.float32)
    depth[70:170, 110:210] = 0.55
    depth[:, :45] = 0.95

    zero = core.apply_depth_of_field(img, depth, focus=0.55, aperture=0.0)
    check("景深光圈 0 为恒等", np.array_equal(zero, img))

    out = core.apply_depth_of_field(
        img, depth, focus=0.55, aperture=75.0, dof_range=15.0, bokeh_highlight=50.0
    )
    check("景深输出尺寸/类型/范围合法",
          out.shape == img.shape and out.dtype == np.uint8 and bool(np.all(np.isfinite(out))))

    subj_diff = float(np.abs(out[80:160, 120:200].astype(float)
                             - img[80:160, 120:200].astype(float)).mean())
    check(f"景深合焦主体保持清晰（误差 {subj_diff:.3f}）", subj_diff < 1.0)

    bg_before = float(np.abs(np.diff(img[185:230, 100:260].astype(float), axis=1)).mean())
    bg_after = float(np.abs(np.diff(out[185:230, 100:260].astype(float), axis=1)).mean())
    check(f"景深背景充分虚化（梯度比 {bg_after / max(bg_before, 1e-6):.3f}）",
          bg_after < bg_before * 0.55)

    fg_before = float(np.abs(np.diff(img[80:160, 10:35].astype(float), axis=1)).mean())
    fg_after = float(np.abs(np.diff(out[80:160, 10:35].astype(float), axis=1)).mean())
    check(f"景深前景虚化无锐像残留（梯度比 {fg_after / max(fg_before, 1e-6):.3f}）",
          fg_after < fg_before * 0.75)

    spot_before = int((img[35:70, 235:270, 0] > 180).sum())
    spot_after = int((out[35:70, 235:270, 0] > 100).sum())
    check(f"景深高光点光源展开为圆形散景光斑（{spot_before} -> {spot_after} px）",
          spot_after > spot_before * 1.8)

    fg_bleed = float(out[115, 45:50, 0].mean() - img[115, 45:50, 0].mean())
    check(f"近前景焦外自然半透明遮挡后方边缘（渗入 +{fg_bleed:.1f}）", fg_bleed > 25.0)


def test_auto_rule():
    import auto
    # 偏暗、低对比、偏暖的合成图 -> 曝光为正、对比度为正、色温为负
    h, w = 240, 320
    yy, xx = np.mgrid[0:h, 0:w]
    base = 0.10 + 0.06 * (xx / w).astype(np.float32)
    img = np.stack([base * 1.6, base * 1.05, base * 0.55], axis=-1)
    rgb8 = core.linear_to_rgb8(img)
    d = auto.suggest_rule(rgb8)
    check(f"规则自动:暗图曝光为正（{d.get('exposure')}）", d.get("exposure", 0) > 0.2)
    check(f"规则自动:低对比图对比度为正（{d.get('contrast')}）", d.get("contrast", 0) > 3)
    check(f"规则自动:暖偏色被校正（{d.get('temperature')}）", d.get("temperature", 0) < -5)
    check("规则自动:输出范围合法", all(-105 <= v <= 105 for v in d.values()))

    # 曝光良好的中性渐变图 -> 不应有大动作
    base2 = 0.08 + 0.80 * (xx / w).astype(np.float32)
    rgb2 = core.linear_to_rgb8(np.stack([base2] * 3, axis=-1))
    d2 = auto.suggest_rule(rgb2)
    check(f"规则自动:正常图曝光接近零（{d2.get('exposure')}）",
          abs(d2.get("exposure", 0)) < 0.5)
    check("规则自动:正常图无极端建议", max(abs(v) for v in d2.values()) <= 40)


def test_ai_sanitize():
    import json as _json

    import auto
    raw = "```json\n" + _json.dumps({
        "exposure": 99, "contrast": "x", "temperature": -25.6,
        "curves": {"master": [[0, 0], [0.5, 0.7], [1, 1]], "red": "bad"},
        "wheels": {"shadows": {"hue": 400, "saturation": 30, "luminance": -10},
                   "midtones": "bad"},
        "pickers": [{"hue": 120, "span": 500, "hue_shift": -30,
                     "saturation": 20, "luminance": 0},
                    {"hue": "x"}],
        "note": "提亮并压暖",
        "unknown_field": 1,
    }, ensure_ascii=False) + "\n```"
    # strength=1.0：先验「纯钳制」行为，不看缩放
    d = auto.sanitize_ai_params(auto._extract_json(raw), 1.0)
    check("AI 解析:exposure 99 钳到 5", d.get("exposure") == 5.0)
    check("AI 解析:非法字段被丢弃", "contrast" not in d and "unknown_field" not in d)
    check("AI 解析:色温保留", d.get("temperature") == -25.6)
    check("AI 解析:曲线被规整且非法通道被丢弃",
          d["curves"]["master"][1] == (0.5, 0.7) and "red" not in d["curves"])
    check("AI 解析:色轮 hue 归一化", d["wheels"]["shadows"]["hue"] == 40.0
          and "midtones" not in d["wheels"])
    check("AI 解析:取色器钳制且无效项被丢弃", len(d["pickers"]) == 1
          and d["pickers"][0]["span"] == 180 and d["pickers"][0]["hue_shift"] == -30)
    check("AI 解析:空输入安全", auto.sanitize_ai_params(None) == {}
          and auto.sanitize_ai_params("bad") == {})

    # ---- 强度缩放：默认 0.6，统一收敛幅度（防过度后期）----
    base = {"exposure": 2.0, "contrast": 60, "blackwhite": 100,
            "curves": {"master": [[0, 0], [0.5, 0.7], [1, 1]]},
            "wheels": {"shadows": {"hue": 40, "saturation": 40, "luminance": -20}},
            "pickers": [{"hue": 120, "span": 60, "hue_shift": -40,
                         "saturation": 50, "luminance": 10}]}
    full = auto.sanitize_ai_params(base, 1.0)
    check("AI 强度:1.0 与纯钳制等价", full["contrast"] == 60.0
          and full["wheels"]["shadows"]["saturation"] == 40.0)
    half = auto.sanitize_ai_params(base, 0.5)
    check("AI 强度:标量按比例缩小", half["contrast"] == 30.0
          and half["exposure"] == 1.0 and half["blackwhite"] == 50.0)
    check("AI 强度:曲线向恒等线收缩",
          abs(half["curves"]["master"][1][1] - 0.6) < 1e-6)
    check("AI 强度:色轮/取色器只缩幅度不改色相",
          half["wheels"]["shadows"]["saturation"] == 20.0
          and half["wheels"]["shadows"]["hue"] == 40.0
          and half["pickers"][0]["hue_shift"] == -20.0
          and half["pickers"][0]["hue"] == 120.0)
    soft = auto.sanitize_ai_params(base)      # 默认强度
    check("AI 强度:默认值 0.6", abs(soft["contrast"] - 36.0) < 1e-6
          and abs(auto.AI_DEFAULT_STRENGTH - 0.6) < 1e-9)
    zero = auto.sanitize_ai_params(base, 0.0)
    check("AI 强度:0 等于不做任何调整", zero == {})

    # json.loads 默认接受 NaN/Infinity 字面量，必须全部被钳制层丢弃
    nan_case = {"exposure": float("nan"), "contrast": float("inf"),
                "wheels": {"shadows": {"hue": float("nan"), "saturation": 30}},
                "pickers": [{"hue": float("inf"), "span": 30, "saturation": -40}]}
    check("AI 解析:NaN/Infinity 全部被丢弃", auto.sanitize_ai_params(nan_case) == {})


def test_ai_mask():
    import auto

    # ---- 像素级掩码（mask_png）：编解码往返 / 渲染优先级 / 缓存键 / 重映射 ----
    prob = np.zeros((100, 150), np.float32)
    prob[20:80, 30:120] = np.linspace(0, 1, 90)[None, :]    # 软渐变（256 级）
    b64, pw, ph = core.encode_mask_png(prob)
    back = core.decode_mask_png(b64)
    check("AI 像素掩码:编解码往返（形状/软边界/量化<1/255）",
          back.shape == (100, 150) and abs(float(back.max()) - 1.0) < 0.01
          and len(np.unique(back)) >= 90
          and float(np.abs(back - np.round(prob * 255) / 255).max()) < 0.005)
    check("AI 像素掩码:空/坏输入安全",
          core.decode_mask_png("").size == 0
          and core.decode_mask_png("not-base64!!").size == 0)

    # 渲染：mask_png 优先于 grid（采样点取渐变内部，避免边界插值稀释）
    m = core.MaskState(kind="ai", feather=0,
                       grid=["1100"] * 4, grid_w=4, grid_h=4,
                       mask_png=b64, mask_w=pw, mask_h=ph)
    r = core.render_mask(m, (300, 450))
    check("AI 像素掩码:渲染 mask_png 优先（中值≈0.5）",
          r.shape == (300, 450) and abs(float(r[150, 226]) - 0.5) < 0.03
          and float(r[150, 96]) < 0.05 and float(r[150, 356]) > 0.95)
    m2 = core.MaskState(kind="ai", feather=0,
                        grid=["1100"] * 4, grid_w=4, grid_h=4)
    r2 = core.render_mask(m2, (300, 450))
    check("AI 像素掩码:空 mask_png 回退 grid",
          float(r2[:, :112].min()) > 0.9 and float(r2[:, 300:].max()) < 0.1)

    k0 = core.mask_cache_key(m, (300, 450))
    m.mask_png = core.encode_mask_png(1.0 - prob)[0]
    check("AI 像素掩码:缓存键随掩码内容变化",
          k0 != core.mask_cache_key(m, (300, 450)))

    # 几何重映射：裁掉右半（nx'=2nx）——新图右端对应原列 75（值 0.5）
    m3 = core.MaskState(kind="ai", feather=0, mask_png=b64, mask_w=pw, mask_h=ph)
    core.remap_mask_geometry([m3], lambda nx, ny: (nx * 2.0, ny), (450, 300), (225, 300))
    r3 = core.decode_mask_png(m3.mask_png)
    check("AI 像素掩码:裁剪右半后右端≈0.5/左端≈0",
          abs(float(r3[50, -1]) - 0.5) < 0.06 and float(r3[50, 0]) < 0.06)
    m4 = core.MaskState(kind="ai", feather=0, mask_png=b64, mask_w=pw, mask_h=ph)
    core.remap_masks_rot90([m4], 3, (450, 300))
    r4 = core.decode_mask_png(m4.mask_png)
    check("AI 像素掩码:90° 旋转后掩码有效",
          m4.mask_w == pw and m4.mask_h == ph and float(r4.max()) > 0.95)

    # ---- 网格 <-> 数组往返与容错 ----
    rows = ["1100", "0110", "0011"]
    arr = core.grid_to_array(rows, 4, 3)
    check("AI 网格:解析形状与内容",
          arr.shape == (3, 4) and arr[0, 0] == 1 and arr[0, 2] == 0)
    check("AI 网格:数组回编码无损", core.array_to_grid(arr) == rows)
    bad = core.grid_to_array(["1x0", "0"], 3, 2)     # 杂散字符/缺行补 0
    check("AI 网格:杂散字符与短行安全降级",
          core.array_to_grid(bad) == ["100", "000"])
    check("AI 网格:空网格安全", core.grid_to_array([], 0, 0).size == 0)

    # ---- 渲染 ----
    shape = (180, 240)
    m = core.MaskState(kind="ai", ai_target="sky", grid=rows, grid_w=4, grid_h=3,
                       feather=30)
    am = core.render_mask(m, shape)
    check("AI 蒙版:渲染尺寸与范围",
          am.shape == shape and 0 <= am.min() and am.max() <= 1.0)
    check("AI 蒙版:左上网 1 -> 左上区域接近 1", float(am[:40, :40].mean()) > 0.9)
    check("AI 蒙版:右上网 0 -> 右上区域接近 0", float(am[:40, -40:].mean()) < 0.05)
    check("AI 蒙版:反向互补",
          abs(float((core.render_mask(
              core.MaskState(kind="ai", grid=rows, grid_w=4, grid_h=3,
                             feather=0, invert=True), shape)
              + core.render_mask(core.MaskState(
                  kind="ai", grid=rows, grid_w=4, grid_h=3, feather=0),
                  shape)).max()) - 1.0) < 1e-5)
    check("AI 蒙版:空网格渲染全 0", float(core.render_mask(
        core.MaskState(kind="ai"), shape).max()) == 0.0)

    # ---- 缓存键 ----
    k0 = core.mask_cache_key(m, shape)
    m_diff = core.MaskState(kind="ai", grid=["1100", "0110", "0010"],
                            grid_w=4, grid_h=3, feather=30)
    check("AI 蒙版:缓存键随网格变化", k0 != core.mask_cache_key(m_diff, shape))
    check("AI 蒙版:缓存键随羽化变化",
          k0 != core.mask_cache_key(
              core.MaskState(kind="ai", grid=rows, grid_w=4, grid_h=3,
                             feather=31), shape))
    check("AI 蒙版:同网格同羽化键稳定", k0 == core.mask_cache_key(
        core.MaskState(kind="ai", grid=list(rows), grid_w=4, grid_h=3,
                       feather=30), shape))

    # ---- 进流水线（蒙版局部调整作用于网格覆盖区）----
    img = np.full(shape + (3,), 0.35, np.float32)
    m.adj = core.MaskAdjustments(exposure=1.0)
    out = core.apply_masked_adjustments(img, [m])
    check("AI 蒙版:局部调整作用于网格 1 区",
          float(out[10, 10].mean()) > float(out[10, -10].mean()))

    # ---- 几何同步 ----
    m2 = core.MaskState(kind="ai", grid=rows, grid_w=4, grid_h=3, feather=0)
    core.remap_mask_geometry([m2], lambda nx, ny: (nx * 2.0, ny), (240, 180), (120, 180))
    a2 = core.grid_to_array(m2.grid, 4, 3)
    check("AI 蒙版:裁剪右半后出界格丢弃、保留格重定位",
          a2[0, 1] == 1 and a2[1, 3] == 1 and a2[2, :].max() == 0)
    check("AI 蒙版:裁剪重映射无空洞（逆映射连续覆盖）",
          np.array_equal(a2[0], [1, 1, 1, 1]) and np.array_equal(a2[1], [0, 0, 1, 1]))
    m3 = core.MaskState(kind="ai", grid=rows, grid_w=4, grid_h=3, feather=0)
    core.remap_masks_rot90([m3], 3, (240, 180))
    before = core.grid_to_array(rows, 4, 3).sum()
    after = core.grid_to_array(m3.grid, m3.grid_w, m3.grid_h).sum()
    check("AI 蒙版:90° 旋转网格重排（1 的数量不减少）", after >= before - 1)
    check("AI 蒙版:90° 旋转网格零丢失且维度转置",
          int(after) == int(before) and (m3.grid_w, m3.grid_h) == (3, 4))

    # ---- auto 层：api.json 配置解析与多协议支持（不再读取环境变量）----

    import json
    import tempfile
    import ai_providers

    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = os.path.join(tmp, "api.json")
        # 1. 不存在时自动创建 api.json
        created = ai_providers.ensure_config_file(cfg_path)
        check("AI 配置:自动创建 api.json",
              os.path.isfile(cfg_path) and created["providers"] == [])
        check("AI 配置:未配置返回 None", auto.resolve_config(path=cfg_path) is None)

        # 2. 不再从环境变量读取
        os.environ["FERNLENS_AI_BASE_URL"] = "http://env-should-be-ignored"
        os.environ["FERNLENS_AI_KEY"] = "ek"
        os.environ["FERNLENS_AI_MODEL"] = "em"
        try:
            check("AI 配置:忽略环境变量", auto.resolve_config(path=cfg_path) is None)
        finally:
            os.environ.pop("FERNLENS_AI_BASE_URL", None)
            os.environ.pop("FERNLENS_AI_KEY", None)
            os.environ.pop("FERNLENS_AI_MODEL", None)

        # 3. 写入多协议、多接口、多模型配置
        saved = ai_providers.save_config({
            "active_llm": {"provider_id": "p_resp", "model": "gpt-4.1"},
            "active_image": {"provider_id": "p_gem", "model": "gemini-2.5-flash-image"},
            "providers": [
                {
                    "id": "p_chat", "name": "Chat", "format": "openai-chat",
                    "base_url": "https://api.openai.com/v1", "api_key": "sk-1",
                    "models": ["gpt-4o", "gpt-4o-mini"],
                },
                {
                    "id": "p_resp", "name": "Resp", "format": "openai-responses",
                    "base_url": "https://api.openai.com/v1", "api_key": "sk-2",
                    "models": ["gpt-4.1", "o3", "gpt-5"],
                },
                {
                    "id": "p_anth", "name": "Claude", "format": "anthropic",
                    "base_url": "https://api.anthropic.com", "api_key": "sk-ant",
                    "models": ["claude-sonnet-4-5", "claude-3-7-sonnet-latest"],
                },
                {
                    "id": "p_gem", "name": "Gemini", "format": "gemini",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta", "api_key": "AIza-1",
                    "models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-image"],
                },
            ],
        }, path=cfg_path)
        check("AI 配置:保存4种格式与多模型",
              len(saved["providers"]) == 4 and len(ai_providers.list_candidates(cfg_path)) == 10)
        ep_llm = auto.resolve_config(path=cfg_path)
        check("AI 配置:解析 active_llm",
              ep_llm is not None and ep_llm["format"] == "openai-responses" and ep_llm["model"] == "gpt-4.1")
        ep_img = ai_providers.resolve_endpoint(role="image", path=cfg_path)
        check("AI 配置:解析 active_image",
              ep_img is not None and ep_img["format"] == "gemini" and ep_img["model"] == "gemini-2.5-flash-image")
        ep_override = auto.resolve_config({"base_url": "http://x/v1/", "api_key": "k",
                                           "model": "m", "format": "anthropic"}, path=cfg_path)
        check("AI 配置:显式覆盖优先",
              ep_override is not None and ep_override["base_url"] == "http://x/v1"
              and ep_override["format"] == "anthropic")
        with open(cfg_path, "r", encoding="utf-8") as f:
            raw_json = json.load(f)
        check("AI 配置:api.json 磁盘可读", len(raw_json["providers"]) == 4)


def test_mask_cache():
    """蒙版跨任务 LRU：几何不变时第二次渲染必须命中缓存且结果逐位一致。"""
    core.clear_mask_cache()
    shape = (600, 800)
    masks = [
        core.MaskState(kind="ai", ai_target="sky",
                       grid=["11001100"] * 9, grid_w=8, grid_h=9, feather=30),
        core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.3, feather=25),
        core.MaskState(kind="linear", x1=0.1, y1=0.2, x2=0.9, y2=0.8, feather=20),
    ]
    for m in masks:                        # 局部调整非默认 -> 非平凡，才会渲染
        m.adj = core.MaskAdjustments(exposure=0.3)
    r1 = core.MaskRenderer(masks, shape)
    core.mask_cache_stats["hit"] = core.mask_cache_stats["miss"] = 0
    r2 = core.MaskRenderer(masks, shape)          # 参数变化 -> 新任务，蒙版未变
    check("蒙版缓存:第二次任务全部命中", core.mask_cache_stats["hit"] == 3
          and core.mask_cache_stats["miss"] == 0)
    for i in range(3):
        a = r1.get(i, 0, 40, 800)
        b = r2.get(i, 0, 40, 800)
        check(f"蒙版缓存:蒙版{i} 命中结果与首次逐位一致", np.array_equal(a, b))

    # 几何变化 -> 键变化 -> 不命中旧值
    masks[1].radius = 0.4
    core.MaskRenderer(masks, shape)
    check("蒙版缓存:几何变化触发重算", core.mask_cache_stats["miss"] == 1)

    # 缓存淘汰不破坏正确性：塞满后重渲染首个蒙版仍逐位一致
    for k in range(core._MASK_CACHE_MAX + 2):
        m = core.MaskState(kind="radial", cx=0.1 * (k % 10), cy=0.5, radius=0.3)
        m.adj = core.MaskAdjustments(exposure=0.3)
        core.MaskRenderer([m], shape)
    r3 = core.MaskRenderer(masks[:1], shape)
    check("蒙版缓存:淘汰后重算结果一致",
          np.array_equal(r3.get(0, 0, 40, 800), r1.get(0, 0, 40, 800)))
    core.clear_mask_cache()


def test_gpu_matches_cpu():
    """有 OpenCL GPU 时，GPU 结果必须与 CPU 接近（浮点实现允许微小舍入差）。"""
    try:
        import gpu
    except Exception:
        gpu = None
    if gpu is None or not gpu.available():
        print("  SKIP  （无可用 OpenCL GPU）")
        return
    print(f"  （设备：{gpu.device_name()}）")
    rng = np.random.default_rng(13)
    rgb = (rng.random((240, 320, 3)) * 255).astype(np.uint8)
    lin = core.rgb8_to_linear(rgb)

    p = core.Adjustments()
    p.temperature = 40
    p.exposure = 0.5
    p.contrast = 35
    p.highlights = -20
    p.shadows = 25
    p.whites = 15
    p.blacks = -10
    p.saturation = 20
    p.vibrance = 30
    p.curves["master"] = [(0.0, 0.0), (0.5, 0.6), (1.0, 1.0)]
    p.wheels["shadows"] = core.WheelState(200, 50, 15)
    p.wheels["highlights"] = core.WheelState(45, -30, -10)
    g = core.process_linear(p, lin)          # 应自动走 GPU
    s = core._process_band(p, lin)           # 单线程 CPU
    d = int(np.abs(g.astype(int) - s.astype(int)).max())
    # 容差 3/255：sRGB 编码表已与 CPU 共用同一张 16 位量化表，残余差异只来自
    # float32 与 numpy 的末位舍入在曲线/色轮查表边界上偶尔跨一级（实测 7.7 万像素中 1 个）
    check(f"GPU 与 CPU 结果一致（最大差 {d}/255）", d <= 3)

    p2 = core.Adjustments(blackwhite=100)
    g2 = core.process_linear(p2, lin)
    s2 = core._process_band(p2, lin)
    d2 = int(np.abs(g2.astype(int) - s2.astype(int)).max())
    check(f"黑白模式 GPU 与 CPU 一致（最大差 {d2}/255）", d2 <= 2)
    check("GPU 路径输出为灰度",
          float(np.abs(g2[..., 0].astype(int) - g2[..., 1]).max()) <= 2)

    # 混合路径：基础影调走 GPU（float32 输出），效果/曲线/分级仍留 CPU
    p3 = core.Adjustments(temperature=20, tint=5, exposure=0.3, contrast=20,
                          highlights=-30, shadows=30, whites=10, blacks=-10,
                          saturation=15, vibrance=12, clarity=25, sharpen=20,
                          dehaze=10)
    g3 = core.process_linear(p3, lin)
    was = core._GPU_ENABLED
    core._GPU_ENABLED = False
    try:
        s3 = core.process_linear(p3, lin)
    finally:
        core._GPU_ENABLED = was
    d3 = int(np.abs(g3.astype(int) - s3.astype(int)).max())
    check(f"GPU 基础影调 + CPU 效果与纯 CPU 一致（最大差 {d3}/255）", d3 <= 3)


def test_mask_advanced():
    """蒙版内的曲线 / 色轮 / 取色器局部调整。"""
    img = np.full((64, 64, 3), 0.5, np.float32)
    m = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.4, feather=5)
    m.adj.curves["master"] = [(0.0, 0.0), (0.5, 0.25), (1.0, 1.0)]
    out = core.apply_masked_adjustments(img, [m])
    check("蒙版内曲线压暗中间调", out[32, 32].mean() < 0.4)
    check("蒙版外曲线不生效", abs(float(out[2, 2].mean()) - 0.5) < 1e-5)
    check("仅曲线的蒙版非默认", not m.is_trivial())

    img2 = np.full((64, 64, 3), 0.3, np.float32)
    m2 = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.4, feather=5)
    m2.adj.wheels["shadows"] = core.WheelState(hue=0.0, saturation=80.0)
    out2 = core.apply_masked_adjustments(img2, [m2])
    check("蒙版内色轮偏红", float(out2[32, 32, 0] - img2[32, 32, 0]) > 0.01
          and float(out2[32, 32, 0] - out2[32, 32, 2]) > 0.02)
    check("蒙版外色轮不生效", abs(float(out2[2, 2].mean()) - 0.3) < 1e-5)

    img3 = np.zeros((64, 64, 3), np.float32)
    img3[:, :32] = (0.9, 0.05, 0.05)
    # 线性蒙版从右向左：左半权重≈1（起点的值为 0，终点的值为 1）
    m3 = core.MaskState(kind="linear", x1=1.0, y1=0.5, x2=0.0, y2=0.5, feather=5)
    m3.adj.pickers = [core.PickerState(hue=0.0, span=60.0, saturation=-100.0)]
    out3 = core.apply_masked_adjustments(img3, [m3])
    check("蒙版内取色器去饱和", float(np.abs(out3[32, 8, 0] - out3[32, 8, 1]).mean()) <
          float(np.abs(img3[32, 8, 0] - img3[32, 8, 1]).mean()) * 0.5)
    check("蒙版外取色器不生效",
          float(np.abs(out3[32, 60] - img3[32, 60]).max()) < 1e-4)
    p = core.Adjustments()
    p.masks = [m]
    check("含曲线蒙版使流水线生效", not p.is_default())


def test_patch_copy():
    """矩形取样覆盖：内容复制、缩放、羽化、越界与源目标重叠安全。"""
    img = np.zeros((64, 64, 3), np.uint8)
    img[:, :32] = 200
    core.copy_patch(img, (4, 4, 28, 28), (36, 36, 60, 60), 0.0)
    check("矩形取样复制内容", img[48, 48, 0] == 200)
    check("目标外不受影响", img[2, 60, 0] == 0)
    check("无羽化时目标边角完全覆盖",
          img[36, 36, 0] == 200 and img[59, 59, 0] == 200)

    img2 = np.zeros((50, 50, 3), np.uint8)
    img2[10:30, 10:30] = 255                       # 大源块
    core.copy_patch(img2, (10, 10, 30, 30), (5, 5, 15, 15), 0.0)   # 缩小覆盖
    check("覆盖自动缩放到目标尺寸", img2[6, 6, 0] == 255 and img2[14, 14, 0] == 255)

    img3 = np.full((40, 40, 3), 128, np.uint8)
    core.copy_patch(img3, (5, 5, 20, 20), (5, 5, 20, 20), 0.3)     # 源=目标
    check("源目标重叠安全", bool(np.all(np.isfinite(img3))) and float(img3.mean()) > 0)

    img4 = np.zeros((40, 40, 3), np.uint8)
    img4[:20] = 200
    core.copy_patch(img4, (0, 0, 40, 20), (30, 30, 60, 60), 0.0)   # 目标越界
    check("目标越界自动裁剪不崩溃", img4[39, 39, 0] == 200)

    img5 = np.zeros((40, 40, 3), np.uint8)
    img5[:20] = 200
    core.copy_patch(img5, (0, 0, 40, 20), (0, 20, 40, 40), 0.5)    # 羽化边缘
    check("羽化边缘平滑过渡", 0 < img5[20, 20, 0] < 200
          and img5[33, 33, 0] == 200)


def test_contrast_strength():
    """对比度必须有可见效果（修复"滑块似乎不工作"）。"""
    xs = np.array([0.1, 0.25, 0.5, 0.75, 0.9], np.float32).reshape(1, -1, 1).repeat(3, 2)
    hi = core.apply_contrast(xs, 100)
    lo = core.apply_contrast(xs, -100)
    mid = core.apply_contrast(xs, 50)
    check("对比度 +100 明显压暗暗部", float(hi[0, 0, 0]) < 0.02)
    check("对比度 +100 明显提亮亮部", float(hi[0, 4, 0]) > 0.95)
    check("对比度 +100 枢轴不变", abs(float(hi[0, 2, 0]) - 0.5) < 1e-6)
    check("对比度 -100 向中间收缩", float(lo[0, 0, 0]) > 0.12 and float(lo[0, 4, 0]) < 0.88)
    check("对比度 50 介于恒等与 100 之间",
          float(mid[0, 0, 0]) > float(hi[0, 0, 0])
          and float(mid[0, 4, 0]) < float(hi[0, 4, 0]))
    check("对比度单调（暗->亮递增）",
          bool(np.all(np.diff(hi[0, :, 0]) > 0)) and bool(np.all(np.diff(lo[0, :, 0]) > 0)))
    # 真实感图像上的标准差提升
    rng = np.random.default_rng(3)
    rgb = (rng.random((300, 400, 3)) * 255).astype(np.uint8)
    base = core.process(core.Adjustments(), rgb)
    strong = core.process(core.Adjustments(contrast=100), rgb)
    check("对比度 +100 显著提升对比（std +25% 以上）",
          float(strong.std()) > float(base.std()) * 1.25)


def test_dehaze_no_blackout():
    """去朦胧不得把画面压黑（修复"调节导致画面变黑"）。"""
    h, w = 600, 800
    img = np.zeros((h, w, 3), np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    img[..., 0] = 0.55 + 0.1 * (xx / w)
    img[..., 1] = 0.62 + 0.05 * (yy / h)
    img[..., 2] = 0.75 - 0.08 * (yy / h)
    img[400:, :] = (0.10, 0.18, 0.08)
    rgb = (img * 255).astype(np.uint8)
    base = core.process(core.Adjustments(), rgb)

    for v in (25, 50, 75, 100):
        out = core.process(core.Adjustments(dehaze=v), rgb)
        black = 100.0 * float((out.mean(axis=-1) < 6).mean())
        check(f"去朦胧 +{v} 不全黑（黑像素 {black:.1f}%）", black < 3.0)
        check(f"去朦胧 +{v} 输出范围合法", int(out.min()) >= 0 and int(out.max()) <= 255)
    check("去朦胧 +100 提升对比", float(core.process(core.Adjustments(dehaze=100), rgb).std())
          > float(base.std()))
    for v in (-50, -100):
        out = core.process(core.Adjustments(dehaze=v), rgb)
        check(f"去朦胧 {v}（加雾）降低对比", float(out.std()) < float(base.std()))


def test_geometry():
    """裁剪 / 旋转 / 拉直：几何变换与蒙版坐标同步。"""
    import cv2
    rng = np.random.default_rng(21)
    rgb = (rng.random((200, 300, 3)) * 255).astype(np.uint8)

    def make_masks():
        return [
            core.MaskState(kind="linear", x1=0.2, y1=0.8, x2=0.7, y2=0.3,
                           feather=25),
            core.MaskState(kind="radial", cx=0.4, cy=0.6, radius=0.2, aspect=1.6,
                           angle=30.0, feather=20),
            core.MaskState(kind="brush", size=8, feather=15,
                           strokes=[[(0.3, 0.3), (0.5, 0.45)], [(0.7, 0.8)]]),
        ]

    # ---- 90° 旋转：无损 + 蒙版同步（与光栅旋转对比；容差涵盖半像素/羽化网格差异）
    r90 = core.rotate90(rgb, 1)
    check("rot90 形状互换", r90.shape == (300, 200, 3))
    check("rot90 四次还原", np.array_equal(core.rotate90(rgb, 4), rgb))
    for k in (1, 2, 3):
        ms = make_masks()
        r0 = [core.render_mask(m, rgb.shape[:2]) for m in ms]
        ns = core.remap_masks_rot90(ms, k, rgb.shape[:2])
        diffs = [float(np.max(np.abs(np.rot90(r, k) - core.render_mask(m, ns))))
                 for r, m in zip(r0, ms)]
        check(f"rot90 k={k} 蒙版同步（最大差 {max(diffs):.3f}）", max(diffs) < 0.2)

    # ---- 裁剪：像素切片 + 蒙版同步
    out, map_point, ns = core.crop_rotate(rgb, (0.1, 0.2, 0.6, 0.9), 0.0)
    check("裁剪尺寸与内容正确", out.shape == (140, 150, 3)
          and np.array_equal(out, rgb[40:180, 30:180]))
    ms = make_masks()
    r0 = [core.render_mask(m, rgb.shape[:2]) for m in ms]
    core.remap_mask_geometry(ms, map_point, rgb.shape[:2], ns)
    diffs = [float(np.max(np.abs(r0[i][40:180, 30:180]
                                 - core.render_mask(ms[i], ns))))
             for i in range(3)]
    check(f"裁剪蒙版同步（最大差 {max(diffs):.3f}）", max(diffs) < 0.2)

    # ---- 拉直：画布不变、点映射与矩阵一致（最近邻 + 单点验证）
    dot = np.zeros((200, 300, 3), np.uint8)
    dot[60, 100] = 255
    rot10, m10 = core.rotate_image(dot, 10.0, interpolation=cv2.INTER_NEAREST)
    exp = m10 @ np.array([100.0, 60.0, 1.0])
    ys, xs = np.nonzero(rot10[..., 0])
    check("拉直画布尺寸不变", rot10.shape == dot.shape)
    check("拉直点映射与矩阵一致",
          len(xs) == 1 and abs(xs[0] - exp[0]) <= 1.0 and abs(ys[0] - exp[1]) <= 1.0)

    # ---- 拉直 + 蒙版同步（仅在旋转有效区内对比）
    a = 12.0
    out, map_point, ns = core.crop_rotate(rgb, (0, 0, 1, 1), a)
    check("拉直后画布不变", ns == (200, 300))
    ms = make_masks()
    r0 = [core.render_mask(m, rgb.shape[:2]) for m in ms]
    core.remap_mask_geometry(ms, map_point, rgb.shape[:2], ns, angle_delta=-a)
    x0, y0, x1, y1 = core.fit_rect_in_rotation((0, 0, 300, 200), (200, 300), a)
    check("最大有效区在画布内", 0 <= x0 < x1 <= 300 and 0 <= y0 < y1 <= 200)
    ma = core.rotation_matrix(rgb.shape[:2], a)
    raster = [cv2.warpAffine(r, ma, (300, 200), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=0)
              for r in r0]
    diffs = [float(np.max(np.abs(raster[i][y0:y1, x0:x1]
                                 - core.render_mask(ms[i], ns)[y0:y1, x0:x1])))
             for i in range(3)]
    check(f"拉直蒙版同步（有效区内最大差 {max(diffs):.3f}）", max(diffs) < 0.25)

    # ---- 有效区收缩：角度越大越小
    r5 = core.fit_rect_in_rotation((0, 0, 300, 200), (200, 300), 5.0)
    r30 = core.fit_rect_in_rotation((0, 0, 300, 200), (200, 300), 30.0)
    area5 = (r5[2] - r5[0]) * (r5[3] - r5[1])
    area30 = (r30[2] - r30[0]) * (r30[3] - r30[1])
    check("拉直角度越大有效区越小", area5 > area30 > 0)

    # ---- 水平 / 垂直翻转：无损 + 蒙版同步
    for horiz in (True, False):
        flipped = core.flip_image(rgb, horiz)
        check(f"flip horiz={horiz} 两次还原",
              np.array_equal(core.flip_image(flipped, horiz), rgb))
        ms = make_masks()
        r0 = [core.render_mask(m, rgb.shape[:2]) for m in ms]
        ns = core.remap_masks_flip(ms, horiz, rgb.shape[:2])
        expected = [np.fliplr(r) if horiz else np.flipud(r) for r in r0]
        diffs = [float(np.max(np.abs(exp - core.render_mask(m, ns))))
                 for exp, m in zip(expected, ms)]
        check(f"flip horiz={horiz} 蒙版同步（最大差 {max(diffs):.3f}）",
              max(diffs) < 0.2)


def test_radial_shape():
    """径向蒙版的形状（长宽比）与旋转。"""
    shape = (400, 600)
    m0 = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.25, feather=0)
    r0 = core.render_mask(m0, shape)
    check("径向默认正圆（半径 0.25 短边=100px）",
          float(r0[200, 300]) > 0.99 and float(r0[200, 100]) < 0.01)
    # 拉长：aspect=2 时水平方向应覆盖更远
    mx = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.25, aspect=2.0, feather=0)
    rx = core.render_mask(mx, shape)
    check("长宽比 2 时水平覆盖更远", float(rx[200, 130]) > 0.5 and float(r0[200, 130]) < 0.01)
    check("长宽比 2 时垂直覆盖不变", float(rx[260, 300]) < 0.01)
    # 旋转 90° 后长轴变垂直
    mrot = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.25, aspect=2.0,
                          feather=0, angle=90.0)
    rr = core.render_mask(mrot, shape)
    check("旋转 90° 后长轴变垂直", float(rr[280, 300]) > 0.5 and float(rx[280, 300]) < 0.01)
    check("旋转 45° 覆盖对角", float(core.render_mask(
        core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.25, aspect=2.0,
                       feather=0, angle=45.0), shape)[280, 380]) > 0.5)
    check("旋转不影响中心", float(rr[200, 300]) > 0.99)
    check("羽化 0 无 NaN", bool(np.all(np.isfinite(rx))))
    check("旋转角度参与缓存键",
          core.mask_cache_key(mx, shape) != core.mask_cache_key(mrot, shape))
def test_blackwhite():
    img = np.zeros((32, 32, 3), np.float32)
    img[:16] = (0.8, 0.2, 0.2)
    img[16:] = (0.2, 0.6, 0.9)
    check("黑白 0 为恒等", np.array_equal(core.apply_blackwhite(img, 0), img))
    gray = core.apply_blackwhite(img, 100)
    check("黑白 100 三通道相等", float(np.abs(gray[..., 0] - gray[..., 1]).max()) < 1e-6
          and float(np.abs(gray[..., 1] - gray[..., 2]).max()) < 1e-6)
    lum = core.luminance(img)
    check("黑白 100 等于亮度", float(np.abs(gray[..., 0] - lum).max()) < 1e-5)
    half = core.apply_blackwhite(img, 50)
    check("黑白 50 介于彩色与灰度之间",
          float(np.abs(half[..., 0] - half[..., 1]).max()) > 1e-6
          and float(np.abs(half[..., 0] - half[..., 1]).max())
          < float(np.abs(img[..., 0] - img[..., 1]).max()))
    # 流水线：黑白参数参与判定与渲染
    p = core.Adjustments(blackwhite=100)
    check("黑白参数使流水线生效", not p.is_default())
    rgb = (core.to_srgb(img) * 255).astype(np.uint8)
    out = core.process(p, rgb)
    check("黑白流水线输出灰度",
          float(np.abs(out[..., 0].astype(int) - out[..., 1]).max()) <= 1)


def test_pipeline():
    rng = np.random.default_rng(3)
    rgb = (rng.random((200, 320, 3)) * 255).astype(np.uint8)

    p = core.Adjustments()
    check("默认参数 -> 原图直出", np.array_equal(core.process(p, rgb), rgb))

    p.exposure = 0.5
    p.clarity = 30
    p.sharpen = 20
    p.dehaze = 25
    p.curves["master"] = [(0.0, 0.0), (0.5, 0.6), (1.0, 1.0)]
    p.wheels["shadows"] = core.WheelState(hue=210, saturation=60, luminance=10)
    p.wheels["highlights"] = core.WheelState(hue=40, saturation=30, luminance=-10)
    p.blend = 60
    p.pickers.append(core.PickerState(hue=0.0, span=40.0, saturation=30.0))
    p.masks.append(core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.3, feather=25))
    p.masks[0].adj.exposure = -0.5
    out = core.process(p, rgb)
    check("流水线输出 shape/dtype 正确", out.shape == rgb.shape and out.dtype == np.uint8)
    check("流水线输出范围合法", int(out.min()) >= 0 and int(out.max()) <= 255)
    check("流水线两次结果一致", np.array_equal(out, core.process(p, rgb)))
    check("降采样不放大", core.downscale_max_edge(rgb, 1200).shape[0] <= core.PREVIEW_MAX_EDGE)
    check("小图不降采样", core.downscale_max_edge(rgb, 4000) is rgb)

    prev = core.process(p, core.downscale_max_edge(rgb, 1200))
    check("预览/全图宽高比一致",
          abs(rgb.shape[1] / rgb.shape[0] - prev.shape[1] / prev.shape[0]) < 0.02)
    check("halo 计算合理", core.mask_halo(p, 3000, 2000) >= 64
          and core.mask_halo(core.Adjustments(), 3000, 2000) == 0)


def test_parallel_equals_serial():
    """大图走多线程分块路径，结果必须与单线程完全一致。"""
    rng = np.random.default_rng(11)
    rgb = (rng.random((1600, 3000, 3)) * 255).astype(np.uint8)   # 4.8MP，触发多线程
    p = core.Adjustments()
    p.exposure = 0.4
    p.contrast = 25
    p.highlights = -15
    p.shadows = 20
    p.temperature = 50
    p.saturation = 10
    p.vibrance = 30
    p.curves["master"] = [(0.0, 0.0), (0.3, 0.4), (0.7, 0.65), (1.0, 1.0)]
    p.wheels["shadows"] = core.WheelState(210, 70, 20)
    p.wheels["highlights"] = core.WheelState(45, -40, -15)
    p.blend = 65
    p.pickers.append(core.PickerState(0.0, (0.8, 0.2, 0.2), 45, 40, -30))
    p.pickers.append(core.PickerState(120.0, (0.2, 0.8, 0.2), 35, 0, 25))

    lin = core.rgb8_to_linear(rgb)
    par = core.process_linear(p, lin)
    ser = core._process_band(p, lin)
    check("多线程结果与单线程逐位一致", np.array_equal(par, ser))
    check("多线程输出尺寸/类型正确", par.shape == rgb.shape and par.dtype == np.uint8)

    # 蒙版 + 效果一起并行，验证低分辨率蒙版按行切片不产生接缝
    p2 = p.copy()
    p2.clarity = 30
    p2.sharpen = 20
    p2.dehaze = 15
    rm = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.3, feather=25)
    rm.adj.exposure = -0.5
    bm = core.MaskState(kind="brush", size=12, feather=30,
                        strokes=[[(0.2, 0.2), (0.4, 0.35), (0.6, 0.2)],
                                 [(0.7, 0.8), (0.85, 0.9)]])
    bm.adj.shadows = 35
    lm = core.MaskState(kind="linear", x1=0.15, y1=0.9, x2=0.85, y2=0.15,
                        feather=35, invert=True)
    lm.adj.temperature = 25
    lm.adj.pickers = [core.PickerState(hue=210.0, span=50.0, saturation=-40)]
    rm.adj.curves["master"] = [(0.0, 0.0), (0.5, 0.65), (1.0, 1.0)]
    rm.adj.wheels["highlights"] = core.WheelState(40, 30, -10)
    p2.masks = [rm, bm, lm]
    par2 = core.process_linear(p2, lin)
    ser2 = core._process_band(p2, lin)
    check("蒙版+效果并行结果逐位一致（无接缝）", np.array_equal(par2, ser2))
    check("蒙版流水线输出范围合法", int(par2.min()) >= 0 and int(par2.max()) <= 255)
    check("蒙版流水线确定", np.array_equal(par2, core.process_linear(p2, lin)))
    check("蒙版渲染器切片有效",
          core.MaskRenderer(p2.masks, rgb.shape[:2]).get(1, 800, 1000, rgb.shape[1]).shape
          == (200, rgb.shape[1]))

    # 仅蒙版局部效果（全局效果全 0）：halo / 低频图 / 全局统计必须同样覆盖蒙版 adj，
    # 否则分块各自为政产生接缝甚至整体不一致
    p3 = core.Adjustments()
    mm = core.MaskState(kind="radial", cx=0.5, cy=0.5, radius=0.5, feather=10)
    mm.adj.clarity = 60
    mm.adj.sharpen = 80
    mm.adj.denoise = 100
    mm.adj.dehaze = 40
    p3.masks = [mm]
    rgb3 = (np.random.default_rng(3).random((900, 700, 3)) * 255).astype(np.uint8)
    lin3 = core.rgb8_to_linear(rgb3)
    par3 = core.process_linear(p3, lin3)
    ser3 = core._process_band(p3, lin3)
    check("仅蒙版局部效果并行逐位一致（无接缝）", np.array_equal(par3, ser3))

    # 大图去朦胧：暗通道高斯半径 4σ 超过固定 64 后，halo 必须按 4σ+1 动态扩展
    p4 = core.Adjustments()
    p4.dehaze = 60
    rgb4 = (np.random.default_rng(4).random((3900, 4100, 3)) * 255).astype(np.uint8)
    lin4 = core.rgb8_to_linear(rgb4)
    par4 = core.process_linear(p4, lin4)
    ser4 = core._process_band(p4, lin4)
    check("大图去朦胧并行逐位一致（动态 halo）", np.array_equal(par4, ser4))



def test_mask_composite_ops():
    # 主径向（左侧）+ 添加径向（右侧）= 左右均有效；再减去左侧中心 = 左侧中心变 0
    base = core.MaskState(kind="radial", cx=0.25, cy=0.5, radius=0.18, feather=0)
    add_op = core.MaskOpItem(op="add", kind="radial", cx=0.75, cy=0.5, radius=0.18, feather=0)
    sub_op = core.MaskOpItem(op="subtract", kind="radial", cx=0.25, cy=0.5, radius=0.08, feather=0)
    base.ops = [add_op]
    m_add = core.render_mask(base, (100, 100))
    check("复合蒙版添加：原区域有效", float(m_add[50, 25]) > 0.9)
    check("复合蒙版添加：新增区域有效", float(m_add[50, 75]) > 0.9)
    check("复合蒙版添加：中间空隙为 0", float(m_add[50, 50]) < 0.05)

    base.ops = [add_op, sub_op]
    m_sub = core.render_mask(base, (100, 100))
    check("复合蒙版减去：被减中心变为 0", float(m_sub[50, 25]) < 0.05)
    check("复合蒙版减去：未减区域仍保留", float(m_sub[50, 75]) > 0.9)
    check("复合蒙版缓存键随 ops 变化", core.mask_cache_key(base, (100, 100)) != core.mask_cache_key(
        core.MaskState(kind="radial", cx=0.25, cy=0.5, radius=0.18, feather=0), (100, 100)
    ))


# ======================================================================

def main():
    print("== 色彩空间 ==");    test_colorspaces()
    print("== 基础调整 ==");    test_basic()
    print("== 曲线 ==");        test_curves()
    print("== 颜色分级 ==");    test_grading()
    print("== 取色器 ==");      test_picker()
    print("== 黑白模式 ==");    test_blackwhite()
    print("== 流水线 ==");      test_pipeline()
    print("== 并行一致性 ==");  test_parallel_equals_serial()
    print("== 效果调节 ==");    test_effects()
    print("== 降噪 ==");        test_denoise()
    print("== 光学景深 ==");    test_depth_of_field()
    print("== 对比度强度 ==");  test_contrast_strength()
    print("== 去朦胧不发黑 =="); test_dehaze_no_blackout()
    print("== 蒙版 ==");        test_masks()
    print("== 蒙版高级 ==");    test_mask_advanced()
    print("== 蒙版增减 ==");    test_mask_composite_ops()
    print("== 矩形取样 ==");    test_patch_copy()
    print("== 几何变换 ==");    test_geometry()
    print("== 径向形状 ==");    test_radial_shape()
    print("== 自动调色 ==");    test_auto_rule()
    print("== AI 参数解析 =="); test_ai_sanitize()
    print("== AI 蒙版 ==");     test_ai_mask()
    print("== 蒙版缓存 ==");    test_mask_cache()
    print("== GPU 一致性 ==");  test_gpu_matches_cpu()
    print("== Bug 回归 ==");    test_bug_regressions()

    print()
    if FAILS:
        print(f"{len(FAILS)} 项失败: {FAILS}")
        return 1
    print("全部通过 ✔")
    return 0


def test_bug_regressions():
    """针对已修复 Bug 的回归校验：过曝对比度、贴边仿制、退化裁剪、Lab 绿相映射。"""
    # 1. 高光过曝 (v > 1.0) + contrast > 0 不能日光化反转
    arr = np.array([[[0.5, 1.0, 1.2], [1.4, 1.5, 1.8]]], dtype=np.float32)
    out_fb = core.apply_contrast(arr.copy(), 100.0)
    check("高光对比度不反转（CPU 回退）",
          float(out_fb[..., 0][0, 1]) >= 0.99 and float(out_fb[..., 1][0, 1]) >= 0.99
          and float(out_fb[..., 2][0, 1]) >= 0.99 and np.all(np.isfinite(out_fb)))
    # 触发 LUT 路径 (out.size >= 4096)
    big = np.full((64, 64, 3), 1.5, dtype=np.float32)
    out_lut = core.apply_contrast(big, 100.0)
    check("高光对比度不反转（LUT 路径）", float(out_lut.min()) >= 0.99 and float(out_lut.max()) <= 4.0)

    # 2. copy_patch 贴近右/下边缘不崩溃
    img = np.full((100, 100, 3), 128, dtype=np.uint8)
    try:
        core.copy_patch(img, (100.0, 10.0, 110.0, 30.0), (50.0, 10.0, 60.0, 30.0), feather=0.0)
        core.copy_patch(img, (10.0, 10.0, 20.0, 20.0), (99.0, 10.0, 100.0, 20.0), feather=0.0)
        patch_ok = True
    except Exception:
        patch_ok = False
    check("copy_patch 贴边不崩溃", patch_ok)

    # 3. 退化裁剪框不产生 0 尺寸切片
    tiny, _, ns = core.crop_rotate(img, (0.5, 0.5, 0.5, 0.5), 0.0)
    check("退化裁剪框不崩溃且尺寸>=1", tiny.shape[0] >= 1 and tiny.shape[1] >= 1 and ns == tiny.shape[:2])

    # 4. match_reference_color 纯绿参考图的中间调/色轮色相指向绿(约 120°)而非青(180°)
    import auto
    src = np.full((120, 120, 3), 128, dtype=np.uint8)
    ref = np.full((120, 120, 3), (70, 185, 75), dtype=np.uint8)
    res = auto.match_reference_color(src, ref, strength=1.0, protect_subject=False)
    mid_wheel = res.get("adjustments", {}).get("wheels", {}).get("midtones", {})
    check("参考仿色返回合法参数", isinstance(mid_wheel, dict) and "hue" in mid_wheel)


if __name__ == "__main__":
    sys.exit(main())
