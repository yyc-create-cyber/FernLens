"""FernLens GPU 加速（可选）：OpenCL 融合内核。

设计：
- 通过 PyOpenCL 自动探测 OpenCL 设备，只使用 GPU（NVIDIA GeForce / AMD / Intel
  均走同一套 OpenCL 路径，与厂商无关）；找不到 GPU 时视为不可用，
  core 自动回退到 CPU（NumPy 分块并行）。
- 只加速"纯逐像素"阶段：白平衡 -> 基础 -> 曲线 -> 颜色分级 -> 黑白，
  整条链融合成单个内核，一次上传、一次下载、无中间缓冲。
  含效果（卷积类）/蒙版/取色器时仍走 CPU（见 core._gpu_eligible），
  避免设备间来回搬运抵消收益。
- GPU 与 CPU 的浮点实现存在微小舍入差异，属正常（视觉不可辨）。
- 环境变量 FERNLENS_NO_GPU=1 可强制关闭。
"""
from __future__ import annotations

import threading
import traceback

import numpy as np

_lock = threading.Lock()
_state = None          # None=未初始化, False=不可用, dict=就绪
_fail_logged = False

_KERNEL = r"""
float sstep(float e0, float e1, float x) {
    float t = (x - e0) * (1.0f / (e1 - e0));
    t = clamp(t, 0.0f, 1.0f);
    return t * t * (3.0f - 2.0f * t);
}

// 基础影调（白平衡 -> 曝光 -> 对比度 -> 高光/阴影/白色/黑色 -> 饱和度/自然饱和度）
// 抽成一个设备函数：整链内核与「只做基础」内核共用同一份实现，
// 两条 GPU 路径才不会各自漂移。公式逐行对应 core.apply_basic。
inline float3 basic_step(float3 v,
    const float gr, const float gg, const float gb,
    const float exposure_mult,
    const float contrast_a,
    const float hi_k,
    const float sh_k1, const float sh_k2,
    const float wh_k1, const float wh_k2,
    const float bl_k,
    const float sat_mult,
    const float vib_a)
{
    const float3 LUMW = (float3)(0.2126f, 0.7152f, 0.0722f);
    v *= (float3)(gr, gg, gb);
    v *= exposure_mult;

    if (contrast_a != 0.0f) {
        float a = contrast_a;
        float3 vc = clamp(v, 0.0f, 1.0f);
        float3 s = vc * vc * 3.0f - vc * vc * vc * 2.0f;   // smoothstep(clamp(v,0,1))
        if (a > 0.0f) {
            float3 s2 = s * s * 3.0f - s * s * s * 2.0f;
            v = v * (1.0f - a) + s2 * a;
        } else {
            float c = 2.0f * a;
            float3 t = vc * (1.0f - vc) * (vc - 0.5f);
            v = v + c * t;
        }
    }
    if (hi_k != 0.0f)
        v *= 1.0f + hi_k * sstep(0.35f, 0.95f, dot(v, LUMW));
    if (sh_k1 != 0.0f || sh_k2 != 0.0f) {
        float mw = 1.0f - sstep(0.0f, 0.45f, dot(v, LUMW));
        v *= 1.0f + sh_k1 * mw;
        v += sh_k2 * mw;
    }
    if (wh_k1 != 0.0f || wh_k2 != 0.0f) {
        float mw = sstep(0.55f, 1.0f, dot(v, LUMW));
        v *= 1.0f + wh_k1 * mw;
        v += wh_k2 * mw;
    }
    if (bl_k != 0.0f)
        v += bl_k * (1.0f - sstep(0.0f, 0.40f, dot(v, LUMW)));
    if (sat_mult != 1.0f) {
        float lum = dot(v, LUMW);
        v = lum + (v - lum) * sat_mult;
    }
    if (vib_a != 0.0f) {
        float lum = dot(v, LUMW);
        float mx = max(v.x, max(v.y, v.z));
        float mn = min(v.x, min(v.y, v.z));
        float sat = (mx - mn) / (mx + mn + 1e-5f);
        float wv = (vib_a > 0.0f ? 1.0f - sat : sat) * vib_a + 1.0f;
        v = lum + (v - lum) * wv;
    }
    return v;
}

// 只做基础影调，输入输出都是 float32 线性光（不裁切、不编码）。
// 有效果算子的渲染路径用它替换 CPU 的 apply_basic，效果/蒙版仍留在 CPU。
__kernel void basic_frame(
    __global const float *src,
    __global float *dst,
    const int w,
    const int h,
    const float gr, const float gg, const float gb,
    const float exposure_mult,
    const float contrast_a,
    const float hi_k,
    const float sh_k1, const float sh_k2,
    const float wh_k1, const float wh_k2,
    const float bl_k,
    const float sat_mult,
    const float vib_a)
{
    int i = get_global_id(0);
    if (i >= w * h)
        return;
    float3 v = basic_step(vload3(i, src), gr, gg, gb, exposure_mult,
                          contrast_a, hi_k, sh_k1, sh_k2, wh_k1, wh_k2,
                          bl_k, sat_mult, vib_a);
    vstore3(v, i, dst);
}

// 与 core.py 一致的整条逐像素链：
// 基础影调 -> 曲线 LUT -> 颜色分级 -> 黑白 -> sRGB 编码
__kernel void process_frame(
    __global const float *src,
    __global const float *luts,      // 3*lut_n，主通道已复合，R/G/B 依次排列
    __global const float *woff,      // nwheels * 3 色轮偏移向量
    __global const float *wexp,      // nwheels 蒙版指数
    __global const int   *wkind,     // nwheels 范围类别 0阴影 1中间调 2高光 3全局
    __global const uchar *srgb_lut,  // 65536 项 sRGB 编码表（与 CPU 完全同一张表）
    const int nwheels,
    const int lut_n,
    const int use_curves,            // 曲线为恒等时与 CPU 一样跳过该步
    const int w,
    const int h,
    const float gr, const float gg, const float gb,   // 白平衡增益
    const float exposure_mult,
    const float contrast_a,
    const float hi_k,
    const float sh_k1, const float sh_k2,
    const float wh_k1, const float wh_k2,
    const float bl_k,
    const float sat_mult,
    const float vib_a,
    const float bw_k,
    __global uchar *dst)
{
    const float3 LUMW = (float3)(0.2126f, 0.7152f, 0.0722f);
    int i = get_global_id(0);
    if (i >= w * h)
        return;
    float3 v = basic_step(vload3(i, src), gr, gg, gb, exposure_mult,
                          contrast_a, hi_k, sh_k1, sh_k2, wh_k1, wh_k2,
                          bl_k, sat_mult, vib_a);

    // 曲线：LUT 查表（与 CPU 一致：截断取整后夹取；恒等曲线时与 CPU 一样跳过）
    if (use_curves != 0) {
        int ir = clamp(convert_int_sat(v.x * (lut_n - 1)), 0, lut_n - 1);
        int ig = clamp(convert_int_sat(v.y * (lut_n - 1)), 0, lut_n - 1);
        int ib = clamp(convert_int_sat(v.z * (lut_n - 1)), 0, lut_n - 1);
        v = (float3)(luts[ir], luts[lut_n + ig], luts[2 * lut_n + ib]);
    }

    if (nwheels > 0) {
        float lum = dot(v, LUMW);
        for (int k = 0; k < nwheels; ++k) {
            float m;
            int kd = wkind[k];
            if (kd == 0)
                m = 1.0f - sstep(0.0f, 0.5f, lum);
            else if (kd == 1) {
                m = 1.0f - fabs(2.0f * lum - 1.0f) * 1.6f;
                m = clamp(m, 0.0f, 1.0f);
            } else if (kd == 2)
                m = sstep(0.5f, 1.0f, lum);
            else
                m = 1.0f;
            m = pow(m, wexp[k]);
            v += m * vload3(k, woff);
        }
    }

    if (bw_k != 0.0f) {
        float lum = dot(v, LUMW);
        v = v * (1.0f - bw_k) + lum * bw_k;
    }

    // 裁剪 -> sRGB 编码 -> uint8（16 位量化查表，与 CPU 的 linear_to_rgb8 同一张表，
    // 因此 GPU 预览与 CPU 保存按位一致，不受 float32 pow 的舍入差异影响）
    v = clamp(v, 0.0f, 1.0f);
    // rint 的「四舍六入五成双」由 rint() 完成（convert_int_sat 只做截断），与 CPU 的 np.rint 对齐
    int ir = clamp(convert_int_sat(rint(v.x * 65535.0f)), 0, 65535);
    int ig = clamp(convert_int_sat(rint(v.y * 65535.0f)), 0, 65535);
    int ib = clamp(convert_int_sat(rint(v.z * 65535.0f)), 0, 65535);
    uchar3 o = (uchar3)(srgb_lut[ir], srgb_lut[ig], srgb_lut[ib]);
    vstore3(o, i, dst);
}

// ======================================================================
// 降噪 / 降噪-杂色 / 增加噪点 GPU 内核（感知域 YCrCb 双边滤波 + 确定性黑白颗粒）
// ======================================================================
inline float lin_to_gamma_1(float x) {
    float v = max(x, 0.0f);
    if (v <= 0.0031308f) return v * 12.92f;
    return 1.055f * pow(v, 1.0f / 2.4f) - 0.055f;
}

inline float gamma_to_lin_1(float x) {
    float v = clamp(x, 0.0f, 1.0f);
    if (v <= 0.04045f) return v * (1.0f / 12.92f);
    return pow((v + 0.055f) * (1.0f / 1.055f), 2.4f);
}

inline float3 rgb_to_ycc_g(float3 rgb) {
    float y  = 0.299f * rgb.x + 0.587f * rgb.y + 0.114f * rgb.z;
    float cr = (rgb.x - y) * 0.713f + 0.5f;
    float cb = (rgb.z - y) * 0.564f + 0.5f;
    return (float3)(y, cr, cb);
}

inline float3 ycc_to_rgb_g(float3 ycc) {
    float y = ycc.x;
    float cr = ycc.y - 0.5f;
    float cb = ycc.z - 0.5f;
    float r = y + 1.403f * cr;
    float g = y - 0.714f * cr - 0.344f * cb;
    float b = y + 1.773f * cb;
    return (float3)(r, g, b);
}

inline float hash_u01(uint n) {
    n = (n ^ 61u) ^ (n >> 16u);
    n *= 9u;
    n = n ^ (n >> 4u);
    n *= 0x27d4eb2du;
    n = n ^ (n >> 15u);
    return (float)(n & 0x00ffffffu) * (1.0f / 16777216.0f);
}

// 确定性黑白颗粒（Irwin-Hall 近似高斯，零均值，与 CPU 完全同公式）
inline float grain_sample(int x, int y) {
    uint seed = (uint)y * 374761393u + (uint)x * 668265263u;
    float u1 = hash_u01(seed ^ 0x9e3779b9u);
    float u2 = hash_u01(seed ^ 0x85ebca6bu);
    float u3 = hash_u01(seed ^ 0xc2b2ae35u);
    return (u1 + u2 + u3 - 1.5f) * 1.1547005f;
}

__kernel void rgb_to_ycc_frame(
    __global const float *src,
    __global float *dst_ycc,
    const int w,
    const int h)
{
    int i = get_global_id(0);
    if (i >= w * h) return;
    float3 lin = vload3(i, src);
    float3 g = (float3)(lin_to_gamma_1(lin.x), lin_to_gamma_1(lin.y), lin_to_gamma_1(lin.z));
    vstore3(rgb_to_ycc_g(g), i, dst_ycc);
}

// 黑白/亮度降噪：暗部自适应范围权重双边滤波，保留 Cr/Cb 不动
__kernel void denoise_luma_kernel(
    __global const float *src_ycc,
    __global float *dst_ycc,
    const int w,
    const int h,
    const int radius,
    const int step,
    const float inv_2ss,
    const float inv_2sr)
{
    int x = get_global_id(0);
    int y = get_global_id(1);
    if (x >= w || y >= h) return;
    int idx = y * w + x;
    float3 center = vload3(idx, src_ycc);
    float cy = center.x;
    // 暗部噪声在感知域更显著，适当放宽暗部范围权重、收紧亮部以保留质感
    float shadow_boost = 1.0f + 0.42f * (1.0f - clamp(cy * 2.2f, 0.0f, 1.0f));
    float eff_inv_2sr = inv_2sr / (shadow_boost * shadow_boost);
    float acc = 0.0f;
    float wsum = 0.0f;
    for (int dy = -radius; dy <= radius; ++dy) {
        int ny = clamp(y + dy * step, 0, h - 1);
        float dy2 = (float)(dy * dy);
        for (int dx = -radius; dx <= radius; ++dx) {
            int nx = clamp(x + dx * step, 0, w - 1);
            float ny_val = src_ycc[(ny * w + nx) * 3];
            float diff = ny_val - cy;
            float wt = exp(-((float)(dx * dx) + dy2) * inv_2ss - diff * diff * eff_inv_2sr);
            acc += ny_val * wt;
            wsum += wt;
        }
    }
    float out_y = wsum > 1e-6f ? (acc / wsum) : cy;
    vstore3((float3)(out_y, center.y, center.z), idx, dst_ycc);
}

// 亮度细节回注：基于去噪图 Sobel 梯度保护相干边缘与纹理，同时保持平坦区与暗部干净
__kernel void denoise_luma_blend(
    __global const float *orig_ycc,
    __global const float *den_ycc,
    __global float *dst_ycc,
    const int w,
    const int h,
    const float base_gain,
    const float max_gain,
    const float thresh)
{
    int x = get_global_id(0);
    int y = get_global_id(1);
    if (x >= w || y >= h) return;
    int idx = y * w + x;
    float3 orig = vload3(idx, orig_ycc);
    float3 den  = vload3(idx, den_ycc);

    int xm = max(x - 1, 0), xp = min(x + 1, w - 1);
    int ym = max(y - 1, 0), yp = min(y + 1, h - 1);
    float y00 = den_ycc[(ym * w + xm) * 3];
    float y01 = den_ycc[(ym * w + x ) * 3];
    float y02 = den_ycc[(ym * w + xp) * 3];
    float y10 = den_ycc[(y  * w + xm) * 3];
    float y12 = den_ycc[(y  * w + xp) * 3];
    float y20 = den_ycc[(yp * w + xm) * 3];
    float y21 = den_ycc[(yp * w + x ) * 3];
    float y22 = den_ycc[(yp * w + xp) * 3];
    float gx = (y02 + 2.0f * y12 + y22) - (y00 + 2.0f * y10 + y20);
    float gy = (y20 + 2.0f * y21 + y22) - (y00 + 2.0f * y01 + y02);
    float grad = hypot(gx, gy) * 0.25f;

    float t = sstep(thresh, thresh * 3.2f, grad);
    float shadow_att = 0.65f + 0.35f * sstep(0.05f, 0.40f, den.x);
    float k = base_gain + (max_gain - base_gain) * t * shadow_att;
    float y_out = clamp(den.x + (orig.x - den.x) * k, 0.0f, 1.0f);
    vstore3((float3)(y_out, den.y, den.z), idx, dst_ycc);
}

// 降噪-杂色：支持 à-trous 步长的紧致亮度引导联合双边滤波，消除大块彩噪且防跨边渗色
__kernel void denoise_chroma_kernel(
    __global const float *src_ycc,
    __global float *dst_ycc,
    const int w,
    const int h,
    const int radius,
    const int step,
    const float inv_2ss,
    const float inv_2sc,
    const float inv_2sy)
{
    int x = get_global_id(0);
    int y = get_global_id(1);
    if (x >= w || y >= h) return;
    int idx = y * w + x;
    float3 center = vload3(idx, src_ycc);
    float acc_cr = 0.0f;
    float acc_cb = 0.0f;
    float wsum = 0.0f;
    for (int dy = -radius; dy <= radius; ++dy) {
        int ny = clamp(y + dy * step, 0, h - 1);
        float dy2 = (float)(dy * dy);
        for (int dx = -radius; dx <= radius; ++dx) {
            int nx = clamp(x + dx * step, 0, w - 1);
            float3 nb = vload3(ny * w + nx, src_ycc);
            float dy_l = nb.x - center.x;
            float dcr  = nb.y - center.y;
            float dcb  = nb.z - center.z;
            float dist_s = (float)(dx * dx) + dy2;
            float wt = exp(-dist_s * inv_2ss - (dcr * dcr + dcb * dcb) * inv_2sc - dy_l * dy_l * inv_2sy);
            acc_cr += nb.y * wt;
            acc_cb += nb.z * wt;
            wsum += wt;
        }
    }
    float out_cr = wsum > 1e-6f ? (acc_cr / wsum) : center.y;
    float out_cb = wsum > 1e-6f ? (acc_cb / wsum) : center.z;
    vstore3((float3)(center.x, out_cr, out_cb), idx, dst_ycc);
}

// YCrCb 感知域 -> 线性光 RGB，同时可选叠加确定性黑白颗粒
__kernel void ycc_to_rgb_frame(
    __global const float *src_ycc,
    __global float *dst_lin,
    const int w,
    const int h,
    const float grain_amp)
{
    int i = get_global_id(0);
    if (i >= w * h) return;
    float3 g = ycc_to_rgb_g(vload3(i, src_ycc));
    if (grain_amp > 0.0f) {
        int y = i / w;
        int x = i - y * w;
        float lum = clamp(0.299f * g.x + 0.587f * g.y + 0.114f * g.z, 0.0f, 1.0f);
        float env = 0.35f + 0.65f * (4.0f * lum * (1.0f - lum));
        float delta = grain_sample(x, y) * grain_amp * env;
        g += (float3)(delta, delta, delta);
    }
    float3 lin = (float3)(gamma_to_lin_1(g.x), gamma_to_lin_1(g.y), gamma_to_lin_1(g.z));
    vstore3(lin, i, dst_lin);
}

// 单独增加黑白噪点（无降噪时的单次内核快速路径）
__kernel void add_grain_frame(
    __global const float *src_lin,
    __global float *dst_lin,
    const int w,
    const int h,
    const float grain_amp)
{
    int i = get_global_id(0);
    if (i >= w * h) return;
    float3 lin = vload3(i, src_lin);
    float3 g = (float3)(lin_to_gamma_1(lin.x), lin_to_gamma_1(lin.y), lin_to_gamma_1(lin.z));
    int y = i / w;
    int x = i - y * w;
    float lum = clamp(0.299f * g.x + 0.587f * g.y + 0.114f * g.z, 0.0f, 1.0f);
    float env = 0.35f + 0.65f * (4.0f * lum * (1.0f - lum));
    float delta = grain_sample(x, y) * grain_amp * env;
    g += (float3)(delta, delta, delta);
    float3 out = (float3)(gamma_to_lin_1(g.x), gamma_to_lin_1(g.y), gamma_to_lin_1(g.z));
    vstore3(out, i, dst_lin);
}
"""


def _init():
    """惰性初始化 OpenCL；返回状态 dict 或 False。"""
    global _state
    with _lock:
        if _state is not None:
            return _state
        try:
            import pyopencl as cl
            gpus = []
            plat_name = ""
            for plat in cl.get_platforms():
                for dev in plat.get_devices(cl.device_type.GPU):
                    gpus.append(dev)
                    plat_name = plat_name or plat.name
            if not gpus:
                raise RuntimeError("未找到 OpenCL GPU 设备")
            dev = max(gpus, key=lambda d: d.max_compute_units)
            ctx = cl.Context([dev])
            prog = cl.Program(ctx, _KERNEL).build()
            _state = {
                "ctx": ctx,
                "queue": cl.CommandQueue(ctx),
                "k_process": cl.Kernel(prog, "process_frame"),
                "k_basic": cl.Kernel(prog, "basic_frame"),
                "k_rgb_to_ycc": cl.Kernel(prog, "rgb_to_ycc_frame"),
                "k_denoise_luma": cl.Kernel(prog, "denoise_luma_kernel"),
                "k_denoise_luma_blend": cl.Kernel(prog, "denoise_luma_blend"),
                "k_denoise_chroma": cl.Kernel(prog, "denoise_chroma_kernel"),
                "k_ycc_to_rgb": cl.Kernel(prog, "ycc_to_rgb_frame"),
                "k_add_grain": cl.Kernel(prog, "add_grain_frame"),
                "bufs": {},      # npix -> 缓冲区组（保留少量，预览/全图来回切换不抖动）
                "bufs_f32": {},
                "bufs_noise": {},
                "desc": f"{dev.name.strip()} ({plat_name})",
            }
            print(f"[FernLens] GPU 加速已启用：{_state['desc']}", flush=True)
        except Exception as exc:
            print(f"[FernLens] GPU 加速不可用（{exc}），使用 CPU 多核", flush=True)
            _state = False
        return _state


def available() -> bool:
    return _init() is not False


def device_name() -> str:
    st = _init()
    return st["desc"] if st else ""


def _exec_gpu(fn, params, lin: np.ndarray, label: str) -> np.ndarray | None:
    st = _init()
    if st is False:
        return None
    try:
        with _lock:
            return fn(st, params, lin)
    except Exception:
        global _fail_logged
        if not _fail_logged:
            _fail_logged = True
            traceback.print_exc()
            print(f"[FernLens] {label}失败，本次已回退 CPU", flush=True)
        return None


def _get_bufs(cache: dict, key: int, factory):
    ent = cache.get(key)
    if ent is None:
        if len(cache) >= 3:
            cache.clear()
        ent = factory()
        cache[key] = ent
    return ent


def process_simple(params, lin: np.ndarray) -> np.ndarray | None:
    """处理纯逐像素参数集（白平衡/基础/黑白/曲线/颜色分级），返回 uint8 RGB。

    不可用或失败时返回 None，由 core 回退 CPU 路径。
    """
    return _exec_gpu(_run, params, lin, "GPU 处理")


def _basic_scalars(params) -> list:
    """基础影调的标量参数（顺序与内核一致，公式与 core.apply_basic 一一对应）。"""
    import core

    f32 = np.float32
    if params.temperature or params.tint:
        gains = core._wb_gains(params.temperature, params.tint)
        gr, gg, gb = (float(gains[0]), float(gains[1]), float(gains[2]))
    else:
        gr = gg = gb = 1.0
    return [
        f32(gr), f32(gg), f32(gb),
        f32(2.0 ** float(params.exposure)),
        f32(np.clip(params.contrast / 100.0, -1.0, 1.0)),
        f32(params.highlights / 100.0 * 1.8),
        f32(params.shadows / 100.0 * 0.6), f32(params.shadows / 100.0 * 0.10),
        f32(params.whites / 100.0 * 0.9), f32(params.whites / 100.0 * 0.06),
        f32(params.blacks / 100.0 * 0.09),
        f32(1.0 + params.saturation / 100.0),
        f32(params.vibrance / 100.0),
    ]


def _run(st, params, lin: np.ndarray) -> np.ndarray:
    import core

    h, w = lin.shape[:2]
    npix = h * w
    src = np.ascontiguousarray(lin, dtype=np.float32)

    # ---- 主机侧预计算 ----
    luts = core.channel_luts(params.curves)
    lut_arr = np.concatenate([luts["red"], luts["green"], luts["blue"]]) \
        .astype(np.float32)
    use_curves = 0 if core.curves_are_default(params.curves) else 1
    srgb_lut = np.ascontiguousarray(
        core._srgb_encode_lut().reshape(-1), dtype=np.uint8)

    exp = core.blend_exponent(params.blend)
    offs, exps, kinds = [], [], []
    for idx, name in enumerate(core.GRADING_RANGES):
        wl = params.wheels.get(name)
        if wl is None or not (wl.saturation or wl.luminance):
            continue
        vec = core.wheel_direction(wl.hue, wl.saturation / 100.0) * core.SAT_STRENGTH
        vec = vec + core.LUMA * np.float32(wl.luminance / 100.0 * core.LUM_STRENGTH)
        offs.append(vec)
        exps.append(exp)
        kinds.append(idx)
    if offs:
        off_arr = np.ascontiguousarray(np.stack(offs), np.float32)
        exp_arr = np.asarray(exps, np.float32)
        kind_arr = np.asarray(kinds, np.int32)
    else:
        off_arr = np.zeros((1, 3), np.float32)
        exp_arr = np.zeros(1, np.float32)
        kind_arr = np.zeros(1, np.int32)

    f32 = np.float32
    args = [
        np.int32(len(offs)), np.int32(core.LUT_SIZE), np.int32(use_curves),
        np.int32(w), np.int32(h),
        *_basic_scalars(params),
        f32(np.clip(params.blackwhite / 100.0, 0.0, 1.0)),   # 与 CPU 一致饱和到 [0,1]
    ]

    # ---- 缓冲区（按像素数复用）----
    import pyopencl as cl
    mf = cl.mem_flags
    ctx = st["ctx"]
    b_src, b_lut, b_off, b_exp, b_kind, b_srgb, b_dst = _get_bufs(
        st["bufs"], npix,
        lambda: (
            cl.Buffer(ctx, mf.READ_ONLY, size=src.nbytes),
            cl.Buffer(ctx, mf.READ_ONLY, size=lut_arr.nbytes),
            cl.Buffer(ctx, mf.READ_ONLY, size=4 * 3 * 4),
            cl.Buffer(ctx, mf.READ_ONLY, size=4 * 4),
            cl.Buffer(ctx, mf.READ_ONLY, size=4 * 4),
            cl.Buffer(ctx, mf.READ_ONLY, size=65536),
            cl.Buffer(ctx, mf.WRITE_ONLY, size=npix * 3),
        ),
    )

    q = st["queue"]
    out = np.empty((h, w, 3), np.uint8)
    cl.enqueue_copy(q, b_src, src)
    cl.enqueue_copy(q, b_lut, lut_arr)
    cl.enqueue_copy(q, b_off, off_arr)
    cl.enqueue_copy(q, b_exp, exp_arr)
    cl.enqueue_copy(q, b_kind, kind_arr)
    cl.enqueue_copy(q, b_srgb, srgb_lut)
    st["k_process"](
        q, ((npix + 255) // 256 * 256,), (256,),
        b_src, b_lut, b_off, b_exp, b_kind, b_srgb, *args, b_dst)
    cl.enqueue_copy(q, out, b_dst, is_blocking=True)
    return out


def process_basic_linear(params, lin: np.ndarray) -> np.ndarray | None:
    """只跑基础影调，返回 float32 线性光（不裁切）。失败返回 None。

    给「带效果算子」的渲染路径用：GPU 顶掉 CPU 的 apply_basic，
    效果/曲线/分级/蒙版仍按原有顺序在 CPU 上执行，因此画面语义不变。
    """
    return _exec_gpu(_run_basic, params, lin, "GPU 基础影调")


def _run_basic(st, params, lin: np.ndarray) -> np.ndarray:
    h, w = lin.shape[:2]
    npix = h * w
    src = np.ascontiguousarray(lin, dtype=np.float32)

    import pyopencl as cl
    mf = cl.mem_flags
    ctx = st["ctx"]
    b_src, b_dst = _get_bufs(
        st["bufs_f32"], npix,
        lambda: (
            cl.Buffer(ctx, mf.READ_ONLY, size=src.nbytes),
            cl.Buffer(ctx, mf.WRITE_ONLY, size=src.nbytes),
        ),
    )

    q = st["queue"]
    out = np.empty((h, w, 3), np.float32)
    cl.enqueue_copy(q, b_src, src)
    st["k_basic"](
        q, ((npix + 255) // 256 * 256,), (256,),
        b_src, b_dst, np.int32(w), np.int32(h), *_basic_scalars(params))
    cl.enqueue_copy(q, out, b_dst, is_blocking=True)
    return out


def process_noise_linear(
    lin: np.ndarray,
    denoise: float = 0.0,
    denoise_color: float = 0.0,
    grain: float = 0.0,
) -> np.ndarray | None:
    """在 OpenCL GPU 上执行：黑白降噪(denoise) -> 降噪-杂色(denoise_color) -> 增加黑白噪点(grain)。

    输入输出均为 float32 线性光 RGB (H,W,3)。不可用或失败时返回 None，由 core 回退 CPU。
    """
    if not (denoise or denoise_color or grain):
        return lin
    st = _init()
    if st is False:
        return None
    try:
        with _lock:
            return _run_noise(st, lin, float(denoise), float(denoise_color), float(grain))
    except Exception:
        global _fail_logged
        if not _fail_logged:
            _fail_logged = True
            traceback.print_exc()
            print("[FernLens] GPU 降噪/噪点处理失败，本次已回退 CPU", flush=True)
        return None


def _run_noise(
    st,
    lin: np.ndarray,
    denoise: float,
    denoise_color: float,
    grain: float,
) -> np.ndarray:
    import pyopencl as cl
    h, w = lin.shape[:2]
    npix = h * w
    src = np.ascontiguousarray(lin, dtype=np.float32)
    mf = cl.mem_flags
    ctx = st["ctx"]
    q = st["queue"]
    g1d = ((npix + 255) // 256 * 256,)
    l1d = (256,)
    g2d = ((w + 15) // 16 * 16, (h + 15) // 16 * 16)
    l2d = (16, 16)

    grain_amp = np.float32(np.clip(grain / 100.0, 0.0, 1.0) * 0.14)

    # 快速路径：仅增加黑白噪点，无需 YCrCb 双边滤波
    if denoise <= 0.0 and denoise_color <= 0.0 and grain > 0.0:
        b_src, b_dst = _get_bufs(
            st["bufs_f32"], npix,
            lambda: (
                cl.Buffer(ctx, mf.READ_ONLY, size=src.nbytes),
                cl.Buffer(ctx, mf.WRITE_ONLY, size=src.nbytes),
            ),
        )
        out = np.empty((h, w, 3), np.float32)
        cl.enqueue_copy(q, b_src, src)
        st["k_add_grain"](q, g1d, l1d, b_src, b_dst, np.int32(w), np.int32(h), grain_amp)
        cl.enqueue_copy(q, out, b_dst, is_blocking=True)
        return out

    b_in, b_ycc0, b_ping, b_pong = _get_bufs(
        st["bufs_noise"], npix,
        lambda: (
            cl.Buffer(ctx, mf.READ_WRITE, size=src.nbytes),
            cl.Buffer(ctx, mf.READ_WRITE, size=src.nbytes),
            cl.Buffer(ctx, mf.READ_WRITE, size=src.nbytes),
            cl.Buffer(ctx, mf.READ_WRITE, size=src.nbytes),
        ),
    )

    cl.enqueue_copy(q, b_in, src)
    st["k_rgb_to_ycc"](q, g1d, l1d, b_in, b_ycc0, np.int32(w), np.int32(h))
    cur = b_ycc0
    alt = b_ping

    # 1. 黑白/亮度降噪（细尺度 + 步长 2 粗尺度 à-trous 保边双边 + Sobel 梯度纹理回注）
    if denoise > 0.0:
        a = float(np.clip(denoise / 100.0, 0.0, 1.0))
        sigma_space = 1.8 + 2.8 * a
        sigma_y = 0.022 + 0.048 * a
        radius_fine = int(min(5, max(2, round(sigma_space * 1.2))))
        inv_2ss_f = np.float32(0.5 / (sigma_space * sigma_space))
        inv_2sr_f = np.float32(0.5 / ((sigma_y * 0.85) ** 2))
        st["k_denoise_luma"](q, g2d, l2d, b_ycc0, b_ping,
                             np.int32(w), np.int32(h), np.int32(radius_fine), np.int32(1),
                             inv_2ss_f, inv_2sr_f)
        # 第二遍步长 2（à-trous）：等效覆盖 2x 低频噪斑且保持核心半径小、执行快
        step_l = 2 if a > 0.25 else 1
        radius_c = int(min(4, max(2, round(sigma_space * 0.9))))
        inv_2sr_c = np.float32(0.5 / ((sigma_y * 1.05) ** 2))
        st["k_denoise_luma"](q, g2d, l2d, b_ping, b_pong,
                             np.int32(w), np.int32(h), np.int32(radius_c), np.int32(step_l),
                             inv_2ss_f, inv_2sr_c)
        base_gain = np.float32(max(0.0, 0.16 * (1.0 - a)))
        max_gain = np.float32(max(float(base_gain), 0.44 * (1.0 - 0.52 * a)))
        thresh = np.float32(0.015 + 0.018 * a)
        st["k_denoise_luma_blend"](q, g2d, l2d, b_ycc0, b_pong, b_ping,
                                   np.int32(w), np.int32(h), base_gain, max_gain, thresh)
        cur = b_ping
        alt = b_pong

    # 2. 降噪-杂色（两遍 à-trous 紧致亮度引导联合双边：去细彩噪 + 除大块色斑，防跨边渗色）
    if denoise_color > 0.0:
        ac = float(np.clip(denoise_color / 100.0, 0.0, 1.0))
        sigma_space_c = 2.0 + 3.2 * ac
        sigma_c = 0.05 + 0.26 * ac
        sigma_yg = 0.055 + 0.075 * ac
        radius_c = int(min(5, max(2, round(sigma_space_c * 1.1))))
        inv_2ss_c = np.float32(0.5 / (sigma_space_c * sigma_space_c))
        inv_2sc = np.float32(0.5 / (sigma_c * sigma_c))
        inv_2sy = np.float32(0.5 / (sigma_yg * sigma_yg))
        # Pass 1: 细尺度去彩噪粒子（step=1）
        st["k_denoise_chroma"](q, g2d, l2d, cur, alt,
                               np.int32(w), np.int32(h), np.int32(radius_c), np.int32(1),
                               inv_2ss_c, inv_2sc, inv_2sy)
        cur, alt = alt, cur
        # Pass 2: 粗尺度 à-trous 去大块紫绿噪斑（step=2）
        st["k_denoise_chroma"](q, g2d, l2d, cur, alt,
                               np.int32(w), np.int32(h), np.int32(radius_c), np.int32(2),
                               inv_2ss_c, inv_2sc, inv_2sy)
        cur, alt = alt, cur

    # 3. 转回线性光 + 可选黑白颗粒
    out = np.empty((h, w, 3), np.float32)
    st["k_ycc_to_rgb"](q, g1d, l1d, cur, b_in, np.int32(w), np.int32(h), grain_amp)
    cl.enqueue_copy(q, out, b_in, is_blocking=True)
    return out
