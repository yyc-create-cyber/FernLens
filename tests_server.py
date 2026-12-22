"""server.py API 层自检。运行：python tests_server.py

在 FERNLENS_SYNC=1 下运行（渲染在请求线程内同步完成，结果确定）。
关键用例：同一参数下，API 保存的 PNG 与直接调用 core.process 的输出逐位一致。
"""
from __future__ import annotations

import os
import struct
import tempfile
import traceback

os.environ["FERNLENS_SYNC"] = "1"      # 必须在 import server 之前设置

import cv2
import numpy as np
from fastapi.testclient import TestClient

import core
import segment
import server
from core import Adjustments, MaskAdjustments, MaskState

_TOKEN = "test-token-123"
client = TestClient(server.app)
_server_url = "/api"


def _auth(path: str) -> str:
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}token={_TOKEN}"


def _get(path: str, **kw):
    return client.get(_auth(path), **kw)


def _post(path: str, **kw):
    return client.post(_auth(path), **kw)


def _post_json(path: str, payload: dict):
    return client.post(_auth(path), json=payload)


def _recv_frame(ws) -> bytes:
    """收下一个二进制帧，跳过途中的文本事件（busy/saved 等）。"""
    for _ in range(32):
        msg = ws.receive()
        if "bytes" in msg:
            return msg["bytes"]
    raise AssertionError("等了 32 条消息也没等到二进制帧")


def _make_image(h: int = 240, w: int = 320, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    base = np.zeros((h, w, 3), np.float32)
    base[..., 0] = xx / max(w - 1, 1)          # 水平红渐变
    base[..., 1] = yy / max(h - 1, 1)          # 垂直绿渐变
    base[..., 2] = 0.5
    img = base * 200 + rng.integers(-28, 28, (h, w, 3))     # 加噪，保证算子有内容可算
    return np.clip(img, 0, 255).astype(np.uint8)


def _rich_adjustments() -> dict:
    """一组覆盖多阶段流水线的非默认参数（含一条蒙版）。"""
    a = Adjustments()
    a.temperature = 25.0
    a.tint = -10.0
    a.exposure = 0.6
    a.contrast = 30.0
    a.highlights = -25.0
    a.shadows = 35.0
    a.whites = 10.0
    a.blacks = -15.0
    a.saturation = 18.0
    a.vibrance = 22.0
    a.clarity = 20.0
    a.sharpen = 15.0
    a.dehaze = 12.0
    a.curves["master"] = [(0.0, 0.05), (0.5, 0.55), (1.0, 0.95)]
    a.curves["red"] = [(0.0, 0.0), (0.5, 0.45), (1.0, 1.0)]
    from core import WheelState
    a.wheels["shadows"] = WheelState(hue=200.0, saturation=25.0, luminance=-8.0)
    a.wheels["highlights"] = WheelState(hue=45.0, saturation=12.0, luminance=5.0)

    m = MaskState(kind="linear", name="测试蒙版", feather=40.0,
                  x1=0.2, y1=0.3, x2=0.8, y2=0.7)
    m.adj = MaskAdjustments(exposure=0.4, contrast=15.0, saturation=10.0)
    a.masks = [m]
    return server.adjustments_to_dict(a)


# ======================================================================
# 用例
# ======================================================================
def test_meta_and_auth():
    r = _get("/api/meta")
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["app"] == "FernLens"
    assert isinstance(meta["rawpy"], bool)
    assert meta["hist_bins"] == core.HIST_BINS

    # 错误 token 必须拒绝
    r2 = client.get("/api/meta", params={"token": "wrong"})
    assert r2.status_code == 401


def test_open_and_meta_width_height():
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image()
        p = os.path.join(tmp, "输入 测试.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        r = _post_json("/api/open", {"path": p})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["width"] == img.shape[1] and body["height"] == img.shape[0]
        assert isinstance(body["serial"], int)

    # 不存在的文件 -> 400
    missing = os.path.join(tempfile.gettempdir(), "fernlens_definitely_missing_xyz.png")
    r = _post_json("/api/open", {"path": missing})
    assert r.status_code == 400


def test_open_bad_file():
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "不是图.png")
        open(p, "wb").write(b"not an image at all")
        r = _post_json("/api/open", {"path": p})
        assert r.status_code == 400


def test_save_bitwise_parity_with_core():
    """核心验收：API 保存的 PNG 与 core.process 直接输出逐位一致。"""
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image()
        src_p = os.path.join(tmp, "parity 输入.png")
        out_p = os.path.join(tmp, "parity 输出.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(src_p)
        assert _post_json("/api/open", {"path": src_p}).status_code == 200

        adj = _rich_adjustments()
        r = _post_json("/api/save", {"path": out_p, "adjustments": adj})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["saved"] is True, "同步模式下保存应已完成"

        got = cv2.cvtColor(cv2.imdecode(
            np.fromfile(out_p, dtype=np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)

        # 服务端路径：rgb8_to_linear_mt + process_linear（多线程线性光转换）
        params = server.adjustments_from_dict(adj)
        expect_mt = core.process_linear(params, core.rgb8_to_linear_mt(img))
        assert np.array_equal(got, expect_mt), \
            f"API 输出与 process_linear/mt 不一致，最大差 " \
            f"{int(np.abs(got.astype(int) - expect_mt.astype(int)).max())}/255"

        # core.process（单线程转换）与多线程转换应逐位一致（README 声明）
        expect_st = core.process(params, img)
        assert np.array_equal(expect_mt, expect_st), "多线程与单线程转换结果不一致"


def test_save_default_params_short_path():
    """未传 adjustments 时按默认参数保存，且可省略扩展名。"""
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(64, 64, seed=7)
        src_p = os.path.join(tmp, "in.png")
        out_p = os.path.join(tmp, "out")            # 无扩展名 -> 补 .jpg
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(src_p)
        _post_json("/api/open", {"path": src_p})
        r = _post_json("/api/save", {"path": out_p})
        assert r.status_code == 200
        assert os.path.isfile(out_p + ".jpg")


def test_ws_render_frame():
    """WS 渲染：二进制帧头 [uint32 rid][uint8 kind] + 可解码 JPEG。"""
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(96, 128, seed=3)
        p = os.path.join(tmp, "ws.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        with client.websocket_connect(_auth("/ws")) as ws:
            ws.send_json({"type": "render", "rid": 501, "kind": "preview",
                          "adjustments": _rich_adjustments()})
            data = _recv_frame(ws)
            rid, kind = struct.unpack(">IB", data[:5])
            assert rid == 501
            assert kind == 0, "preview 帧的 kind 应为 0"
            frame = cv2.imdecode(np.frombuffer(data[5:], np.uint8), cv2.IMREAD_COLOR)
            assert frame is not None and frame.ndim == 3
            assert max(frame.shape[0], frame.shape[1]) <= 1200

            # 全图请求 kind 应为 1
            ws.send_json({"type": "render", "rid": 502, "kind": "full",
                          "adjustments": {}})
            data = _recv_frame(ws)
            rid, kind = struct.unpack(">IB", data[:5])
            assert (rid, kind) == (502, 1)

            # 坏消息不能断连接
            ws.send_text("not json")
            ws.send_json({"type": "render", "rid": 503, "kind": "bogus",
                          "adjustments": {}})
            ws.send_json({"type": "render", "rid": 504, "kind": "full",
                          "adjustments": {}})
            rid, _ = struct.unpack(">IB", _recv_frame(ws)[:5])
            assert rid == 504


def test_ws_bad_token_rejected():
    rejected = False
    try:
        with client.websocket_connect("/ws?token=wrong") as ws:
            ws.receive_bytes()
    except Exception:
        rejected = True
    assert rejected, "错误 token 不应连上 WebSocket"


def test_serialization_roundtrip():
    """参数序列化往返必须无损（多线程渲染一致性的前提）。"""
    adj = _rich_adjustments()
    params = server.adjustments_from_dict(adj)
    again = server.adjustments_to_dict(params)
    params2 = server.adjustments_from_dict(again)
    d1, d2 = server.adjustments_to_dict(params), server.adjustments_to_dict(params2)
    assert d1 == d2

    # 蒙版结构逐字段一致
    m1, m2 = params.masks[0], params2.masks[0]
    assert (m1.kind, m1.feather, m1.x1, m1.y2, m1.invert) == \
           (m2.kind, m2.feather, m2.x1, m2.y2, m2.invert)
    assert m1.adj.exposure == m2.adj.exposure
    assert m1.adj.wheels == m2.adj.wheels

    # 缺省/垃圾输入不崩溃，字段回退默认
    p = server.adjustments_from_dict({"exposure": "垃圾", "curves": {"master": "xx"},
                                      "masks": [{"kind": 123}, None]})
    assert p.exposure == 0.0
    assert p.masks[0].kind in ("linear", "radial", "brush", "polygon", "ai")


def test_stamp_apply_and_undo():
    with tempfile.TemporaryDirectory() as tmp:
        img = np.zeros((100, 200, 3), np.uint8)
        img[:, :100] = (255, 0, 0)      # 左半红
        img[:, 100:] = (0, 0, 255)      # 右半蓝
        p = os.path.join(tmp, "stamp.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})
        serial_after_open = server.doc.serial

        before = server.doc.retouch_full if server.doc.retouch_full is not None \
            else server.doc.source
        assert tuple(before[75, 150]) == (0, 0, 255)

        # 把左上红块复制到右下
        r = _post_json("/api/stamp", {"src_rect": [0.0, 0.0, 0.5, 0.5],
                                      "dst_rect": [0.5, 0.5, 1.0, 1.0],
                                      "feather": 0})
        assert r.status_code == 200
        assert r.json()["serial"] == serial_after_open + 1
        after = server.doc.retouch_full
        assert tuple(after[75, 150]) == (255, 0, 0), "盖印后右下应为红"

        # 撤销一笔 -> 恢复蓝（撤销最后一笔后工作副本清空，与旧版一致）
        r = _post_json("/api/stamp/undo", {})
        assert r.status_code == 200
        assert server.doc.retouch_full is None
        restored = server.doc.source
        assert tuple(restored[75, 150]) == (0, 0, 255), "撤销后应恢复原样"


def test_crop_and_rotate():
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(100, 200, seed=5)
        p = os.path.join(tmp, "geom.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        m_dict = {"kind": "linear", "x1": 0.5, "y1": 0.5, "x2": 0.8, "y2": 0.5}

        # 先旋转：200x100 顺时针 -> 100x200
        r = _post_json("/api/geometry/rotate", {"clockwise": True, "masks": []})
        assert r.status_code == 200
        assert r.json()["width"] == 100 and r.json()["height"] == 200

        # 再裁剪：旋转后为 100x200，取横向左半 -> 50x200
        # 线性蒙版端点线性重映射：(0.5-0.0)/0.5 = 1.0
        r = _post_json("/api/geometry/crop",
                       {"rect": [0.0, 0.0, 0.5, 1.0], "angle": 0.0,
                        "masks": [m_dict]})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["width"] == 50 and body["height"] == 200
        assert body["baked"] is False
        assert len(body["masks"]) == 1
        assert abs(body["masks"][0]["x1"] - 1.0) < 1e-6

        # 水平翻转：尺寸不变，线性蒙版 x 坐标镜像 (0.2 -> 0.8)
        m_flip = {"kind": "linear", "x1": 0.2, "y1": 0.3, "x2": 0.6, "y2": 0.7}
        r = _post_json("/api/geometry/flip", {"horizontal": True, "masks": [m_flip]})
        assert r.status_code == 200, r.text
        fbody = r.json()
        assert fbody["width"] == 50 and fbody["height"] == 200
        assert abs(fbody["masks"][0]["x1"] - 0.8) < 1e-6
        assert abs(fbody["masks"][0]["y1"] - 0.3) < 1e-6

        # 旋转 180°：尺寸不变，蒙版坐标中心对称 (0.2, 0.3) -> (0.8, 0.7)
        r = _post_json("/api/geometry/rotate", {"clockwise": True, "turns": 2, "masks": [m_flip]})
        assert r.status_code == 200, r.text
        r180 = r.json()
        assert r180["width"] == 50 and r180["height"] == 200
        assert abs(r180["masks"][0]["x1"] - 0.8) < 1e-6
        assert abs(r180["masks"][0]["y1"] - 0.7) < 1e-6


def test_histogram():
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(64, 64, seed=9)
        p = os.path.join(tmp, "hist.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})
        r = _get("/api/histogram")
        assert r.status_code == 200
        h = r.json()
        assert set(h) == {"master", "red", "green", "blue"}
        assert all(len(v) == core.HIST_BINS for v in h.values())
        assert max(h["master"]) > 0


def test_auto_rule():
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(64, 64, seed=11)
        p = os.path.join(tmp, "auto.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})
        r = _post_json("/api/auto", {"mode": "rule"})
        assert r.status_code == 200, r.text
        assert "adjustments" in r.json()


def test_ai_endpoints_with_mock():
    """AI 端点（测试连接 / AI 蒙版 / AI 调色）：mock 掉网络，只测协议与接线。"""
    cfg = {"base_url": "http://mock/v1", "api_key": "k", "model": "mock-vl"}

    # ---- /api/ai/test：成功与失败 ----
    orig_fetch = server.auto.fetch_models

    def fake_fetch(base, key, timeout=8, fmt="openai-chat"):
        if key == "k":
            return ["mock-vl", "mock-text"]
        raise RuntimeError("401 unauthorized")

    server.auto.fetch_models = fake_fetch
    try:
        r = _post_json("/api/ai/test", {"config": cfg})
        assert r.status_code == 200, r.text
        assert r.json()["models"] == ["mock-vl", "mock-text"]
        r = _post_json("/api/ai/test", {"config": {**cfg, "api_key": "bad"}})
        assert r.status_code == 502 and "连接失败" in r.json()["detail"]
        r = _post_json("/api/ai/test", {"config": {"base_url": "", "api_key": ""}})
        assert r.status_code == 400
    finally:
        server.auto.fetch_models = orig_fetch

    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(64, 80, seed=15)
        p = os.path.join(tmp, "ai.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})


        # ---- /api/auto mode=ai：mock suggest_ai，验证 config / intent 透传 ----
        orig_suggest = server.auto.suggest_ai
        seen = {}

        def fake_suggest(rgb8, config=None, timeout=90, intent="", strength=0.6):
            seen["intent"] = intent
            seen["strength"] = strength
            return {"exposure": 0.3}, "mock note", f"mock@{config['base_url']}"

        server.auto.suggest_ai = fake_suggest
        try:
            r = _post_json("/api/auto", {"mode": "ai", "config": cfg,
                                         "intent": "  日系胶片 "})
            assert r.status_code == 200, r.text
            assert r.json()["adjustments"]["exposure"] == 0.3
            assert r.json()["model"] == "mock@http://mock/v1"
            assert seen["intent"] == "日系胶片", seen
            assert seen["strength"] == server.auto.AI_DEFAULT_STRENGTH, seen

            # 显式强度透传，且钳制到 0..1
            r = _post_json("/api/auto", {"mode": "ai", "config": cfg,
                                        "strength": 0.35})
            assert r.status_code == 200, r.text
            assert abs(seen["strength"] - 0.35) < 1e-9, seen
            r = _post_json("/api/auto", {"mode": "ai", "config": cfg,
                                        "strength": 9})
            assert abs(seen["strength"] - 1.0) < 1e-9, seen
        finally:
            server.auto.suggest_ai = orig_suggest


def test_ai_mask_requires_image():
    # 显式清空文档（前面用例都开过图）
    server.doc.__init__()
    r = _post_json("/api/mask/ai", {"target": "subject"})
    assert r.status_code == 400 and "未打开图像" in r.json()["detail"]


def test_ai_mask_save_parity():
    """AI 蒙版经 JSON 往返（_mask_from_dict）后与直接构造的 core 参数逐位一致。"""
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(96, 128, seed=21)
        src_p = os.path.join(tmp, "ai parity.png")
        out_p = os.path.join(tmp, "ai parity out.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(src_p)
        _post_json("/api/open", {"path": src_p})

        grid = ["110000", "111000", "011100", "001110", "000111", "000011"]
        adj = {
            "temperature": 12.0, "exposure": 0.35, "contrast": 18.0,
            "masks": [{
                "kind": "ai", "name": "AI 主体 1", "feather": 30, "invert": False,
                "ai_target": "subject", "grid": grid, "grid_w": 6, "grid_h": 6,
                "adj": {"exposure": 0.8, "saturation": -20.0},
            }],
        }
        r = _post_json("/api/save", {"path": out_p, "adjustments": adj})
        assert r.status_code == 200 and r.json()["saved"] is True, r.text
        got = cv2.cvtColor(cv2.imdecode(
            np.fromfile(out_p, dtype=np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)

        params = server.adjustments_from_dict(adj)
        m = params.masks[0]
        assert m.kind == "ai" and m.grid == grid and (m.grid_w, m.grid_h) == (6, 6)
        assert m.adj.exposure == 0.8
        expect = core.process_linear(params, core.rgb8_to_linear_mt(img))
        assert np.array_equal(got, expect), "AI 蒙版 JSON 往返渲染应与 core 直接构造逐位一致"

        # 序列化往返（WS 渲染路径同款解析）
        again = server.adjustments_from_dict(server.adjustments_to_dict(params))
        assert server.adjustments_to_dict(again) == server.adjustments_to_dict(params)

        # 脏数据安全：坏网格/超大网格被钳制，不崩溃
        dirty = server.adjustments_from_dict({"masks": [{
            "kind": "ai", "grid": ["12x"], "grid_w": 99999, "grid_h": -3}]})
        dm = dirty.masks[0]
        assert dm.grid_w == 512 and dm.grid_h == 0 and dm.grid == []


def test_pick():
    with tempfile.TemporaryDirectory() as tmp:
        img = np.zeros((50, 50, 3), np.uint8)
        img[:] = (200, 100, 50)      # RGB
        p = os.path.join(tmp, "pick.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})
        r = _post_json("/api/pick", {"x": 25, "y": 25})
        assert r.status_code == 200
        c = r.json()
        assert abs(c["r"] - 200 / 255) < 1e-4
        assert abs(c["g"] - 100 / 255) < 1e-4
        assert 0.0 <= c["hue"] < 360.0


def test_defaults():
    r = _get("/api/defaults")
    assert r.status_code == 200
    d = r.json()["adjustments"]
    assert d["exposure"] == 0.0
    assert d["curves"]["master"] == [[0.0, 0.0], [1.0, 1.0]]
    assert set(d["wheels"]) == {"shadows", "midtones", "highlights", "global"}


def test_open_upload_and_render_download():
    """浏览器模式：上传打开 + 渲染下载（PNG 无损，须与 /api/save 一致）。"""
    img = _make_image(80, 120, seed=13)
    ok, buf = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    assert ok
    r = client.post(_auth("/api/open-upload"),
                    files={"file": ("测试 上传.png", buf.tobytes(), "image/png")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["width"] == 120 and body["height"] == 80

    r = client.post(_auth("/api/open-upload"),
                    files={"file": ("垃圾.bin", b"xxx", "application/octet-stream")})
    assert r.status_code == 400

    adj = _rich_adjustments()
    r = _post_json("/api/render", {"adjustments": adj, "format": "png"})
    assert r.status_code == 200, r.text
    got = cv2.cvtColor(cv2.imdecode(np.frombuffer(r.content, np.uint8),
                                    cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    expect = core.process_linear(server.adjustments_from_dict(adj),
                                 core.rgb8_to_linear_mt(img))
    assert np.array_equal(got, expect), "下载渲染与直接调用 core 不一致"

    r = _post_json("/api/render", {"adjustments": {}, "format": "bmp"})
    assert r.status_code == 400


def test_library_multi_image():
    """多图导入：入列/列表/切换（参数隔离）/缩略图/删除与自动切换。"""
    server.library.clear()
    server.doc = server.Document()

    def upload(h, w, seed, name):
        img = _make_image(h, w, seed=seed)
        ok, buf = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        assert ok
        r = client.post(_auth("/api/open-upload"),
                        files={"file": (name, buf.tobytes(), "image/png")})
        assert r.status_code == 200, r.text
        return r.json()

    a = upload(100, 200, 31, "甲.png")
    b = upload(120, 180, 32, "乙.png")
    assert a["id"] != b["id"]
    assert b["library"] == 2

    r = _get("/api/library")
    assert r.status_code == 200
    imgs = r.json()["images"]
    assert len(imgs) == 2
    assert [i["name"] for i in imgs] == ["甲", "乙"]
    assert imgs[0]["current"] is False and imgs[1]["current"] is True

    # 切回第一张：当前文档换成甲（尺寸对得上）
    r = _post_json("/api/library/select", {"id": a["id"]})
    assert r.status_code == 200 and r.json()["width"] == 200 and r.json()["height"] == 100
    assert server.doc.source.shape == (100, 200, 3)

    # 参数隔离：对甲调曝光保存，切到乙再切回，甲的画面不变、乙不受甲参数影响
    adj = server.adjustments_to_dict(server.adjustments_from_dict(
        {"exposure": 1.0, "masks": []}))
    r = _post_json("/api/render", {"adjustments": adj, "format": "png"})
    assert r.status_code == 200
    frame_a = np.frombuffer(r.content, np.uint8)
    _post_json("/api/library/select", {"id": b["id"]})
    assert server.doc.source.shape == (120, 180, 3)      # 文档已切换
    r = _post_json("/api/render", {"adjustments": adj, "format": "png"})
    assert r.status_code == 200
    assert np.frombuffer(r.content, np.uint8).size != frame_a.size   # 尺寸即不同

    # 缩略图：可解码且最长边 <= 240
    r = _get(f"/api/library/{a['id']}/thumb")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    thumb = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert thumb is not None and max(thumb.shape[:2]) <= 240
    assert _get("/api/library/99999/thumb").status_code == 404

    # 删除当前图（乙）-> 自动切到相邻；再删光 -> 回到空文档
    r = _post_json("/api/library/remove", {"id": b["id"]})
    assert r.status_code == 200
    imgs = r.json()["images"]
    assert len(imgs) == 1 and imgs[0]["id"] == a["id"] and imgs[0]["current"] is True
    assert server.doc.source.shape == (100, 200, 3)
    r = _post_json("/api/library/remove", {"id": a["id"]})
    assert r.json()["images"] == []
    assert server.doc.source is None
    assert _get("/api/meta").json()["width"] == 0

    # 不存在的条目
    assert _post_json("/api/library/remove", {"id": a["id"]}).status_code == 400
    assert _post_json("/api/library/select", {"id": a["id"]}).status_code == 400


def test_ai_mask_local_engine():
    """本地像素级引擎：engine=local 路由 + 模型状态端点（mock 推理，不依赖真实模型）。"""
    # 模型状态端点（真实现：读 models/ 目录；不依赖权重存在与否）
    r = _get("/api/ai/models")
    assert r.status_code == 200, r.text
    st = r.json()
    assert isinstance(st["runtime"], bool)
    assert set(st["models"]) == {
        "sam_encoder", "sam_decoder", "u2net", "skyseg", "yolov8n", "depth_anything_v2",
    }

    # 下载端点幂等启动（不真正等下载完成，只验证接线；用假目录避免碰真模型）
    orig_status = segment.models_status
    orig_start = segment.start_download
    orig_runtime = segment.has_runtime
    segment.models_status = lambda: {"u2net": {"file": "u2net.onnx", "ready": False, "size": 0}}
    segment.start_download = lambda: {"started": True}
    segment.has_runtime = lambda: True
    try:
        r = _post_json("/api/ai/models/download", {})
        assert r.status_code == 200 and r.json()["started"] is True
        r = _get("/api/ai/models/progress")
        assert r.status_code == 200 and "models" in r.json()
    finally:
        segment.models_status = orig_status
        segment.start_download = orig_start
        segment.has_runtime = orig_runtime

    # engine=local：mock segment_local 返回像素掩码，验证路由与 mask_png 往返
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(96, 128, seed=33)
        p = os.path.join(tmp, "local ai.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        calls: list = []

        def fake_local(rgb8, target):
            calls.append((target, rgb8.shape))
            import core as _core
            prob = np.zeros(rgb8.shape[:2], np.float32)
            prob[: rgb8.shape[0] // 2] = 1.0               # 上半为 1
            b64, w, h = _core.encode_mask_png(prob)
            return {"target": target, "mask_png": b64, "width": w, "height": h,
                    "model": "mock-local"}

        orig_seg = server.segment.segment_local
        server.segment.segment_local = fake_local
        try:
            r = _post_json("/api/mask/ai", {"target": "sky", "engine": "local"})
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["mask_png"] and body["width"] == 128
            assert calls[-1] == ("sky", (96, 128, 3))
        finally:
            server.segment.segment_local = orig_seg

        # 像素掩码经保存路径逐位一致（_mask_from_dict 解析 mask_png 后渲染）
        adj = {"masks": [{"kind": "ai", "mask_png": body["mask_png"],
                          "mask_w": body["width"], "mask_h": body["height"],
                          "feather": 0, "adj": {"exposure": 0.8}}]}
        out_p = os.path.join(tmp, "local out.png")
        r = _post_json("/api/save", {"path": out_p, "adjustments": adj})
        assert r.status_code == 200 and r.json()["saved"] is True
        params = server.adjustments_from_dict(adj)
        assert params.masks[0].mask_png == body["mask_png"]
        expect = core.process_linear(params, core.rgb8_to_linear_mt(img))
        got = cv2.cvtColor(cv2.imdecode(
            np.fromfile(out_p, dtype=np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        assert np.array_equal(got, expect), "本地像素掩码 JSON 往返应与 core 逐位一致"

        # 未识别到目标 -> 400（ValueError 路径）
        server.segment.segment_local = lambda rgb8, t: (_ for _ in ()).throw(
            ValueError("画面中未识别到「天空」"))
        try:
            r = _post_json("/api/mask/ai", {"target": "sky", "engine": "local"})
            assert r.status_code == 400 and "天空" in r.json()["detail"]
        finally:
            server.segment.segment_local = orig_seg


def test_stamp_brush_and_undo():
    """Photoshop 风格画笔仿制图章：采样点 + 涂抹笔迹 + 渲染生效 + 撤销恢复。"""
    with tempfile.TemporaryDirectory() as tmp:
        img = np.zeros((120, 200, 3), np.uint8)
        img[:, :100] = (240, 20, 20)
        img[:, 100:] = (20, 20, 240)
        p = os.path.join(tmp, "brush_stamp.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        r = _post_json("/api/stamp/brush", {
            "src_start": [0.25, 0.5],
            "points": [[0.75, 0.5], [0.82, 0.5]],
            "radius": 0.12,
            "feather": 0.0,
            "opacity": 100.0,
        })
        assert r.status_code == 200, r.text
        after = server.doc.retouch_full
        assert after[60, 150, 0] > 200 and after[60, 150, 2] < 50

        # 确认 /api/render 真正读取图章修改后的 active_full
        rr = _post_json("/api/render", {"adjustments": {}, "format": "png"})
        assert rr.status_code == 200
        rendered = cv2.cvtColor(
            cv2.imdecode(np.frombuffer(rr.content, np.uint8), cv2.IMREAD_COLOR),
            cv2.COLOR_BGR2RGB)
        assert rendered[60, 150, 0] > 200

        r = _post_json("/api/stamp/undo", {})
        assert r.status_code == 200
        assert server.doc.retouch_full is None
        assert tuple(server.doc.source[60, 150]) == (20, 20, 240)


def test_depth_relight_real_model():
    """使用 HuggingFace 下载的 Depth Anything V2 本地模型测试景深蒙版与立体调色。"""
    if not segment.models_status()["depth_anything_v2"]["ready"]:
        print("    [跳过] depth_anything_v2 模型未就绪")
        return
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(240, 320, seed=19)
        cv2.circle(img, (160, 140), 55, (235, 190, 145), -1)
        p = os.path.join(tmp, "depth_test.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        r = _post_json("/api/ai/depth-relight", {
            "preset": "studio",
            "strength": 1.0,
            "near_bias": 0.0,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert len(data["masks"]) == 2
        assert data["masks"][0]["ai_target"] == "depth_near"
        assert data["masks"][1]["ai_target"] == "depth_far"
        assert data["depth_preview_png"]
        assert data["masks"][0]["adj"]["exposure"] > 0
        assert data["masks"][1]["adj"]["exposure"] < 0

        r2 = _post_json("/api/mask/ai", {"target": "depth_near", "engine": "local"})
        assert r2.status_code == 200, r2.text
        assert r2.json()["mask_png"]


def test_color_match():
    """AI 参考仿色：支持上传参考图与图库参考图，返回可编辑参数与主色调色板。"""
    with tempfile.TemporaryDirectory() as tmp:
        src = _make_image(160, 220, seed=7)
        ref = np.zeros((160, 220, 3), np.uint8)
        ref[:80] = (230, 175, 110)   # 暖高光
        ref[80:] = (45, 75, 95)      # 青阴影
        ps = os.path.join(tmp, "src.png")
        pr = os.path.join(tmp, "ref.png")
        cv2.imencode(".png", cv2.cvtColor(src, cv2.COLOR_RGB2BGR))[1].tofile(ps)
        cv2.imencode(".png", cv2.cvtColor(ref, cv2.COLOR_RGB2BGR))[1].tofile(pr)

        r_ref = _post_json("/api/open", {"path": pr})
        ref_id = r_ref.json()["id"]
        _post_json("/api/open", {"path": ps})

        # 图库参考匹配
        r = client.post(_auth("/api/ai/color-match"),
                        data={"ref_id": str(ref_id), "strength": "0.8", "protect_subject": "true"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["adjustments"] and len(body["ref_palette"]) == 5 and len(body["src_palette"]) == 5

        # 文件上传参考匹配
        with open(pr, "rb") as f:
            r2 = client.post(_auth("/api/ai/color-match"),
                             files={"file": ("ref.png", f, "image/png")},
                             data={"strength": "0.75"})
        assert r2.status_code == 200, r2.text
        assert r2.json()["adjustments"]


def test_depth_of_field_real_model():
    """使用 HuggingFace Depth Anything V2 本地模型测试 AI 调节景深（取点对焦 + 光学散景虚化 + 清除）。"""
    if not segment.models_status()["depth_anything_v2"]["ready"]:
        print("    [跳过] depth_anything_v2 模型未就绪")
        return
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(240, 320, seed=53)
        # 添加网格高频纹理以便衡量虚化效果
        img[::8, :] = np.clip(img[::8, :].astype(np.int32) + 45, 0, 255).astype(np.uint8)
        cv2.circle(img, (160, 145), 54, (235, 195, 150), -1)
        cv2.circle(img, (160, 145), 24, (80, 50, 40), 2)
        p = os.path.join(tmp, "dof_test.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        # 1. 画布点击取焦（选中中心主体）
        rp = _post_json("/api/ai/dof/pick", {"x": 0.5, "y": 0.6, "dof_range": 12.0})
        assert rp.status_code == 200, rp.text
        pick_data = rp.json()
        assert 0.0 <= pick_data["focus"] <= 1.0
        assert pick_data["depth_preview_png"]

        # 2. 应用大光圈景深虚化
        r = _post_json("/api/ai/dof", {
            "focus": pick_data["focus"],
            "aperture": 85.0,
            "dof_range": 10.0,
            "bokeh_highlight": 40.0,
        })
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["active"] is True
        assert body["depth_preview_png"]

        rr = _post_json("/api/render", {"adjustments": {}, "format": "png"})
        assert rr.status_code == 200
        blurred = cv2.cvtColor(
            cv2.imdecode(np.frombuffer(rr.content, np.uint8), cv2.IMREAD_COLOR),
            cv2.COLOR_BGR2RGB)
        assert blurred.shape == img.shape
        diff = np.abs(blurred.astype(np.float32) - img.astype(np.float32)).mean()
        assert diff > 1.0, f"景深虚化应对焦外产生可观变化，实测 diff={diff}"

        # 焦外像素清晰度（梯度能量）下降
        depth_map = segment.estimate_depth(img)
        far_mask = np.abs(depth_map - pick_data["focus"]) > 0.25
        if np.any(far_mask):
            g_orig = cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), cv2.CV_32F)
            g_blur = cv2.Laplacian(cv2.cvtColor(blurred, cv2.COLOR_RGB2GRAY), cv2.CV_32F)
            assert np.abs(g_blur[far_mask]).mean() < np.abs(g_orig[far_mask]).mean() * 0.85

        # 3. 清除景深恢复原图
        rc = _post_json("/api/ai/dof/clear", {})
        assert rc.status_code == 200 and rc.json()["active"] is False
        assert np.array_equal(server.doc.active_full, img)


def test_polygon_mask():
    """自定义多边形蒙版：渲染、羽化、反向、序列化往返、旋转重映射与局部调色生效。"""
    pts = [(0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)]
    m_hard = core.MaskState(kind="polygon", points=pts, feather=0.0, invert=False)
    m_soft = core.MaskState(kind="polygon", points=pts, feather=40.0, invert=False)
    m_inv = core.MaskState(kind="polygon", points=pts, feather=0.0, invert=True)
    m_empty = core.MaskState(kind="polygon", points=[(0.1, 0.1), (0.5, 0.5)], feather=0.0)
    m_empty.adj.exposure = 2.0

    r_hard = core.render_mask(m_hard, (100, 100))
    assert r_hard[50, 50] > 0.99 and r_hard[5, 5] < 0.01

    r_soft = core.render_mask(m_soft, (100, 100))
    # 羽化后边界附近出现过渡灰度
    assert 0.01 < r_soft[25, 50] < 0.99

    r_inv = core.render_mask(m_inv, (100, 100))
    assert r_inv[50, 50] < 0.01 and r_inv[5, 5] > 0.99

    assert m_empty.is_trivial() is True
    assert core.render_mask(m_empty, (64, 64)).max() == 0.0

    # 旋转 90° 后顶点坐标同步
    rot_m = core.MaskState(kind="polygon", points=[(0.2, 0.3), (0.8, 0.3), (0.5, 0.7)])
    core.remap_masks_rot90([rot_m], 1, (100, 100))
    assert abs(rot_m.points[0][0] - 0.3) < 1e-6 and abs(rot_m.points[0][1] - 0.8) < 1e-6

    # 服务端序列化 + 局部调色渲染
    with tempfile.TemporaryDirectory() as tmp:
        img = np.full((120, 120, 3), 100, np.uint8)
        p = os.path.join(tmp, "poly.png")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})

        adj = {
            "masks": [{
                "kind": "polygon",
                "name": "Polygon 1",
                "enabled": True,
                "invert": False,
                "feather": 0,
                "points": pts,
                "adj": {"exposure": 1.5},
            }],
        }
        parsed = server.adjustments_from_dict(adj)
        assert parsed.masks[0].kind == "polygon" and len(parsed.masks[0].points) == 4
        rr = _post_json("/api/render", {"adjustments": adj, "format": "png"})
        assert rr.status_code == 200
        out = cv2.cvtColor(
            cv2.imdecode(np.frombuffer(rr.content, np.uint8), cv2.IMREAD_COLOR),
            cv2.COLOR_BGR2RGB)
        # 多边形中心提亮，多边形外保持原值
        assert out[60, 60, 0] > 140
        assert abs(int(out[5, 5, 0]) - 100) <= 2


def test_ai_config_json_and_multiprovider():
    """api.json 自动创建、无限接口与多模型读写、4 种格式请求转换。"""
    import ai_providers
    orig_path_fn = ai_providers.config_path
    orig_http_json = ai_providers._http_json

    with tempfile.TemporaryDirectory() as tmp:
        cfg_file = os.path.join(tmp, "api.json")
        ai_providers.config_path = lambda: cfg_file
        try:
            # 1. GET /api/ai/config 自动创建 api.json
            r = _get("/api/ai/config")
            assert r.status_code == 200, r.text
            assert os.path.isfile(cfg_file)
            assert r.json()["providers"] == []

            # 2. PUT /api/ai/config 写入 5 个接口（覆盖 4 种协议）及每接口多模型
            payload = {
                "active_llm": {"provider_id": "p2", "model": "gpt-4.1"},
                "active_image": {"provider_id": "p4", "model": "gemini-2.5-flash-image"},
                "strength": 0.75,
                "intent": "电影感",
                "providers": [
                    {"id": "p1", "name": "OAI Chat", "format": "openai-chat",
                     "base_url": "https://api.openai.com/v1", "api_key": "k1",
                     "models": ["gpt-4o", "gpt-4o-mini"]},
                    {"id": "p2", "name": "OAI Resp", "format": "openai-responses",
                     "base_url": "https://api.openai.com", "api_key": "k2",
                     "models": ["gpt-4.1", "o3", "gpt-5"]},
                    {"id": "p3", "name": "Claude", "format": "anthropic",
                     "base_url": "https://api.anthropic.com", "api_key": "k3",
                     "models": ["claude-sonnet-4-5", "claude-3-7-sonnet-latest"]},
                    {"id": "p4", "name": "Gemini", "format": "gemini",
                     "base_url": "https://generativelanguage.googleapis.com", "api_key": "k4",
                     "models": ["gemini-2.5-flash", "gemini-2.5-flash-image"]},
                    {"id": "p5", "name": "Custom Relay", "format": "openai-chat",
                     "base_url": "https://relay.example.com/v1", "api_key": "k5",
                     "models": ["qwen-vl-max", "deepseek-chat"]},
                ],
            }
            r = client.put(_auth("/api/ai/config"), json=payload)
            assert r.status_code == 200, r.text
            saved = r.json()
            assert len(saved["providers"]) == 5
            assert saved["active_llm"]["model"] == "gpt-4.1"

            # 3. 验证 4 种格式在 /api/ai/chat 下的请求构造与响应解析
            calls = []

            def fake_http(url, method="GET", headers=None, payload=None, timeout=90):
                calls.append((url, method, headers, payload))
                if url.endswith("/responses"):
                    return {"output_text": "resp-ok"}
                if url.endswith("/chat/completions"):
                    return {"choices": [{"message": {"content": "chat-ok"}}]}
                if url.endswith("/messages"):
                    return {"content": [{"type": "text", "text": "anth-ok"}]}
                if ":generateContent" in url:
                    return {"candidates": [{"content": {"parts": [{"text": "gem-ok"}]}}]}
                raise AssertionError(f"unexpected url: {url}")

            ai_providers._http_json = fake_http
            msgs = [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": [
                    {"type": "text", "text": "hi"},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}},
                ]},
            ]

            r1 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "p1", "model": "gpt-4o"})
            assert r1.status_code == 200 and r1.json()["text"] == "chat-ok"
            assert calls[-1][0] == "https://api.openai.com/v1/chat/completions"

            r2 = _post_json("/api/ai/chat", {"messages": msgs})  # 默认 active_llm -> p2 (openai-responses)
            assert r2.status_code == 200 and r2.json()["text"] == "resp-ok"
            assert calls[-1][0] == "https://api.openai.com/v1/responses"
            assert calls[-1][3]["instructions"] == "sys"
            assert calls[-1][3]["input"][0]["content"][1]["type"] == "input_image"

            r3 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "p3", "model": "claude-sonnet-4-5"})
            assert r3.status_code == 200 and r3.json()["text"] == "anth-ok"
            assert calls[-1][0] == "https://api.anthropic.com/v1/messages"
            assert calls[-1][2]["x-api-key"] == "k3"
            assert calls[-1][3]["messages"][0]["content"][1]["type"] == "image"

            r4 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "p4", "model": "gemini-2.5-flash"})
            assert r4.status_code == 200 and r4.json()["text"] == "gem-ok"
            assert calls[-1][0] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
            assert calls[-1][2]["x-goog-api-key"] == "k4"
            assert calls[-1][3]["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "image/jpeg"
        finally:
            ai_providers.config_path = orig_path_fn
            ai_providers._http_json = orig_http_json


def test_ai_presets_kind_settings_and_image_formats():
    """验证 kind/preset/settings 持久化、模型参数透传、火山方舟与通义百炼生图协议。"""
    import base64
    import ai_providers
    orig_path_fn = ai_providers.config_path
    orig_http_json = ai_providers._http_json

    with tempfile.TemporaryDirectory() as tmp:
        cfg_file = os.path.join(tmp, "api.json")
        ai_providers.config_path = lambda: cfg_file
        try:
            payload = {
                "active_llm": {"provider_id": "ds1", "model": "deepseek-chat"},
                "active_image": {"provider_id": "bd1", "model": "doubao-seededit-3-0-i2i-250628"},
                "providers": [
                    {
                        "id": "ds1", "name": "DeepSeek", "kind": "llm", "preset": "deepseek",
                        "format": "openai-chat", "base_url": "https://api.deepseek.com/v1",
                        "api_key": "sk-ds", "models": ["deepseek-chat"],
                        "settings": {"temperature": 0.25, "max_tokens": 4096, "top_p": 0.85,
                                     "timeout": 60, "system_prompt": "偏好电影胶片感"},
                    },
                    {
                        "id": "bd1", "name": "字节跳动", "kind": "image", "preset": "bytedance-img",
                        "format": "volcengine-image", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
                        "api_key": "ark-k", "models": ["doubao-seededit-3-0-i2i-250628"],
                        "settings": {"size": "adaptive", "timeout": 120},
                    },
                    {
                        "id": "qw1", "name": "通义千问", "kind": "image", "preset": "qwen-img",
                        "format": "dashscope-image", "base_url": "https://dashscope.aliyuncs.com/api/v1",
                        "api_key": "qw-k", "models": ["qwen-image-edit"],
                        "settings": {"size": "1024x1024"},
                    },
                    {
                        "id": "gem1", "name": "Gemini 生图", "kind": "image", "preset": "gemini-img",
                        "format": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
                        "api_key": "gm-k", "models": ["gemini-2.5-flash-image-preview"],
                        "settings": {"aspect_ratio": "16:9"},
                    },
                ],
            }
            r = client.put(_auth("/api/ai/config"), json=payload)
            assert r.status_code == 200, r.text
            saved = r.json()
            assert saved["providers"][0]["kind"] == "llm"
            assert saved["providers"][0]["preset"] == "deepseek"
            assert saved["providers"][0]["settings"]["max_tokens"] == 4096
            assert saved["providers"][1]["format"] == "volcengine-image"
            assert saved["providers"][2]["format"] == "dashscope-image"

            calls = []
            tiny_png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nFAKE").decode("ascii")

            def fake_http(url, method="GET", headers=None, payload=None, timeout=90):
                calls.append((url, method, headers, payload, timeout))
                if url.endswith("/chat/completions"):
                    return {"choices": [{"message": {"content": "ds-ok"}}]}
                if url.endswith("/images/generations"):
                    return {"data": [{"b64_json": tiny_png_b64}]}
                if url.endswith("/services/aigc/multimodal-generation/generation"):
                    return {
                        "output": {
                            "choices": [{
                                "message": {"content": [{"image": f"data:image/png;base64,{tiny_png_b64}"}]}
                            }]
                        }
                    }
                if ":generateContent" in url:
                    return {
                        "candidates": [{
                            "content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": tiny_png_b64}}]}
                        }]
                    }
                if url.endswith("/models"):
                    return {"data": [{"id": "qwen-image-edit"}]}
                raise AssertionError(f"unexpected url: {url}")

            ai_providers._http_json = fake_http

            # 1. LLM settings 透传验证
            rc = _post_json("/api/ai/chat", {"messages": [{"role": "user", "content": "hi"}]})
            assert rc.status_code == 200 and rc.json()["text"] == "ds-ok"
            body = calls[-1][3]
            assert body["temperature"] == 0.25 and body["max_tokens"] == 4096 and body["top_p"] == 0.85
            assert calls[-1][4] == 60
            assert body["messages"][0]["role"] == "system" and "电影胶片感" in body["messages"][0]["content"]

            # 2. 字节跳动火山方舟生图协议验证
            r_bd = client.post(
                _auth("/api/ai/image-edit"),
                data={"prompt": "黄昏氛围", "provider_id": "bd1", "model": "doubao-seededit-3-0-i2i-250628"},
                files={"image": ("s.jpg", b"\xff\xd8\xff\xd9", "image/jpeg")},
            )
            assert r_bd.status_code == 200 and r_bd.content.startswith(b"\x89PNG")
            assert calls[-1][0] == "https://ark.cn-beijing.volces.com/api/v3/images/generations"
            assert calls[-1][3]["size"] == "adaptive"

            # 3. 通义百炼 qwen-image-edit 协议验证
            r_qw = client.post(
                _auth("/api/ai/image-edit"),
                data={"prompt": "雪山背景", "provider_id": "qw1", "model": "qwen-image-edit"},
                files={"image": ("s.jpg", b"\xff\xd8\xff\xd9", "image/jpeg")},
            )
            assert r_qw.status_code == 200 and r_qw.content.startswith(b"\x89PNG")
            assert calls[-1][0] == "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
            assert calls[-1][3]["parameters"]["size"] == "1024*1024"

            # 4. Gemini aspect_ratio 参数验证
            r_gm = client.post(
                _auth("/api/ai/image-edit"),
                data={"prompt": "胶片色调", "provider_id": "gem1", "model": "gemini-2.5-flash-image-preview"},
                files={"image": ("s.jpg", b"\xff\xd8\xff\xd9", "image/jpeg")},
            )
            assert r_gm.status_code == 200 and r_gm.content.startswith(b"\x89PNG")
            assert calls[-1][3]["generationConfig"]["imageConfig"]["aspectRatio"] == "16:9"

            # 5. DashScope 拉取模型自动映射 compatible-mode/v1/models
            models = ai_providers.fetch_models("dashscope-image", "https://dashscope.aliyuncs.com/api/v1", "qw-k")
            assert models == ["qwen-image-edit"]
            assert calls[-1][0] == "https://dashscope.aliyuncs.com/compatible-mode/v1/models"
        finally:
            ai_providers.config_path = orig_path_fn
            ai_providers._http_json = orig_http_json


def test_thinking_depth_and_ai_mask_control():
    """验证自定义思考深度（4 种协议 + 不支持时自动降级）与 AI 修图控制蒙版（add/update/delete/resolve）。"""
    import json
    import ai_providers
    import segment
    orig_path_fn = ai_providers.config_path
    orig_http_json = ai_providers._http_json
    orig_seg_local = segment.segment_local

    with tempfile.TemporaryDirectory() as tmp:
        cfg_file = os.path.join(tmp, "api.json")
        ai_providers.config_path = lambda: cfg_file
        img_path = os.path.join(tmp, "scene.png")
        cv2.imencode(".png", cv2.cvtColor(_make_image(48, 64), cv2.COLOR_RGB2BGR))[1].tofile(img_path)
        assert _post_json("/api/open", {"path": img_path}).status_code == 200

        try:
            payload = {
                "active_llm": {"provider_id": "o1", "model": "o3"},
                "providers": [
                    {
                        "id": "o1", "name": "OAI Chat", "kind": "llm", "format": "openai-chat",
                        "base_url": "https://api.openai.com/v1", "api_key": "k1", "models": ["o3"],
                        "settings": {"thinking_effort": "high"},
                    },
                    {
                        "id": "r1", "name": "OAI Resp", "kind": "llm", "format": "openai-responses",
                        "base_url": "https://api.openai.com/v1", "api_key": "k2", "models": ["gpt-5"],
                        "settings": {"thinking_effort": "medium"},
                    },
                    {
                        "id": "a1", "name": "Claude", "kind": "llm", "format": "anthropic",
                        "base_url": "https://api.anthropic.com", "api_key": "k3", "models": ["claude-sonnet-4-5"],
                        "settings": {"thinking_effort": "high", "thinking_budget": 6000, "max_tokens": 2048},
                    },
                    {
                        "id": "g1", "name": "Gemini", "kind": "llm", "format": "gemini",
                        "base_url": "https://generativelanguage.googleapis.com/v1beta",
                        "api_key": "k4", "models": ["gemini-2.5-flash"],
                        "settings": {"thinking_effort": "low", "thinking_budget": 2048},
                    },
                ],
            }
            r = client.put(_auth("/api/ai/config"), json=payload)
            assert r.status_code == 200, r.text
            saved_p = {p["id"]: p for p in r.json()["providers"]}
            assert saved_p["a1"]["settings"]["thinking_effort"] == "high"
            assert saved_p["a1"]["settings"]["thinking_budget"] == 6000

            calls = []
            reject_reasoning_once = {"flag": False}

            def fake_http(url, method="GET", headers=None, payload=None, timeout=90):
                calls.append((url, payload, timeout))
                if url.endswith("/chat/completions"):
                    if reject_reasoning_once["flag"] and "reasoning_effort" in (payload or {}):
                        reject_reasoning_once["flag"] = False
                        raise RuntimeError("400: Unrecognized request argument supplied: reasoning_effort")
                    # 若是 /api/auto 的精修请求，返回带 masks 的 JSON
                    user_txt = str(payload["messages"][-1]["content"])
                    if "资深商业修图师" in user_txt:
                        return {"choices": [{"message": {
                            "reasoning_content": "先压暗天空再提亮主体",
                            "content": json.dumps({
                                "note": "压暗天空并提亮人物",
                                "adjustments": {"contrast": 20, "clarity": 15},
                                "masks": [
                                    {"action": "add", "kind": "ai", "ai_target": "sky",
                                     "name": "AI 天空", "adj": {"exposure": -0.6, "temperature": -20}},
                                    {"action": "add", "kind": "radial", "name": "暖光晕",
                                     "cx": 0.2, "cy": 0.2, "radius": 0.35, "feather": 60,
                                     "adj": {"exposure": 0.5, "temperature": 30}},
                                ],
                            }, ensure_ascii=False),
                        }}]}
                    return {"choices": [{"message": {"reasoning_content": "chat-thought", "content": "chat-ans"}}]}
                if url.endswith("/responses"):
                    return {
                        "output": [
                            {"type": "reasoning", "summary": [{"text": "resp-thought"}]},
                            {"type": "output_text", "text": "resp-ans"},
                        ]
                    }
                if url.endswith("/messages"):
                    return {
                        "content": [
                            {"type": "thinking", "thinking": "claude-thought"},
                            {"type": "text", "text": "claude-ans"},
                        ]
                    }
                if ":generateContent" in url:
                    return {
                        "candidates": [{
                            "content": {"parts": [
                                {"text": "gem-thought", "thought": True},
                                {"text": "gem-ans"},
                            ]}
                        }]
                    }
                raise AssertionError(f"unexpected url: {url}")

            ai_providers._http_json = fake_http
            segment.segment_local = lambda rgb8, target: (
                {"target": target, "model": "mock-seg", "mask_png": "FAKEMASKPNG", "width": 64, "height": 48}
                if target == "sky" else (_ for _ in ()).throw(ValueError("no person"))
            )

            msgs = [{"role": "user", "content": "分析光影"}]

            # 1. OpenAI Chat reasoning_effort + 实时覆盖 + 不支持降级重试
            c1 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "o1", "model": "o3"})
            assert c1.status_code == 200 and c1.json()["thinking"] == "chat-thought"
            assert calls[-1][1]["reasoning_effort"] == "high"

            c1_override = _post_json("/api/ai/chat", {
                "messages": msgs, "provider_id": "o1", "model": "o3", "thinking_effort": "low",
            })
            assert c1_override.status_code == 200 and calls[-1][1]["reasoning_effort"] == "low"

            reject_reasoning_once["flag"] = True
            c1_fallback = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "o1", "model": "o3"})
            assert c1_fallback.status_code == 200 and "reasoning_effort" not in calls[-1][1]

            # 2. OpenAI Responses reasoning.effort
            c2 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "r1", "model": "gpt-5"})
            assert c2.status_code == 200 and c2.json()["text"] == "resp-ans" and c2.json()["thinking"] == "resp-thought"
            assert calls[-1][1]["reasoning"] == {"effort": "medium"}

            # 3. Anthropic extended thinking（自动扩容 max_tokens > budget_tokens 并移除 temperature）
            c3 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "a1", "model": "claude-sonnet-4-5"})
            assert c3.status_code == 200 and c3.json()["text"] == "claude-ans" and c3.json()["thinking"] == "claude-thought"
            assert calls[-1][1]["thinking"] == {"type": "enabled", "budget_tokens": 6000}
            assert calls[-1][1]["max_tokens"] >= 7024 and "temperature" not in calls[-1][1]

            # 4. Gemini thinkingConfig.thinkingBudget + 排除 thought 分块污染正文
            c4 = _post_json("/api/ai/chat", {"messages": msgs, "provider_id": "g1", "model": "gemini-2.5-flash"})
            assert c4.status_code == 200 and c4.json()["text"] == "gem-ans" and c4.json()["thinking"] == "gem-thought"
            assert calls[-1][1]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 2048}

            # 5. /api/auto AI 调色同时返回全局参数 + 像素级/几何蒙版指令（按 strength=0.5 缩放）
            ra = _post_json("/api/auto", {
                "mode": "ai",
                "strength": 0.5,
                "intent": "压暗天空并加暖色光晕",
                "existing_masks": [{"index": 0, "name": "旧蒙版", "kind": "linear"}],
                "allow_masks": True,
            })
            assert ra.status_code == 200, ra.text
            aj = ra.json()
            assert aj["adjustments"]["contrast"] == 10.0 and aj["adjustments"]["clarity"] == 7.5
            assert len(aj["mask_ops"]) == 2
            m_sky, m_rad = aj["mask_ops"]
            assert m_sky["kind"] == "ai" and m_sky["mask_png"] == "FAKEMASKPNG"
            assert m_sky["adj"]["exposure"] == -0.3 and m_sky["adj"]["temperature"] == -10.0
            assert m_rad["kind"] == "radial" and m_rad["adj"]["exposure"] == 0.25

            # 6. /api/ai/masks/resolve：覆盖语义分割失败时优雅退化为几何蒙版，以及 update / delete
            rm = _post_json("/api/ai/masks/resolve", {
                "strength": 1.0,
                "masks": [
                    {"action": "add", "kind": "ai", "ai_target": "person", "name": "人物补光", "adj": {"exposure": 0.4}},
                    {"action": "update", "index": 0, "feather": 40, "adj": {"highlights": -30}},
                    {"action": "delete", "index": 1},
                ],
            })
            assert rm.status_code == 200, rm.text
            ops = rm.json()["mask_ops"]
            assert len(ops) == 3
            assert ops[0]["action"] == "add" and ops[0]["kind"] == "radial" and "fallback_reason" in ops[0]
            assert ops[1]["action"] == "update" and ops[1]["feather"] == 40.0 and ops[1]["adj"]["highlights"] == -30.0
            assert ops[2] == {"action": "delete", "index": 1}
        finally:
            ai_providers.config_path = orig_path_fn
            ai_providers._http_json = orig_http_json
            segment.segment_local = orig_seg_local


def test_security_and_isolation_regressions():
    """回归校验：非 ASCII token 返回 401；WS rid 与 _pending_saves 互不干扰；多标签页 WS 定向路由。"""
    # 1. 非 ASCII token（经由 query 参数传入）必须返回 401 而非 500
    r = client.get("/api/meta", params={"token": "错误密钥é"})
    assert r.status_code == 401, f"expected 401, got {r.status_code}"

    # 2. _pending_saves[1] 不会被同 rid=1 的普通 WS preview/full 帧弹出或错存
    with tempfile.TemporaryDirectory() as tmp:
        img = _make_image(64, 64, seed=91)
        p = os.path.join(tmp, "iso.png")
        out_p = os.path.join(tmp, "saved.jpg")
        cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1].tofile(p)
        _post_json("/api/open", {"path": p})
        with server._state_lock:
            server._pending_saves[1] = out_p
        try:
            server._on_frame(img, rid=1, is_full=True, tab_id="default", save_id=None)
            with server._state_lock:
                assert server._pending_saves.get(1) == out_p, "普通渲染帧不应弹出 _pending_saves"
            assert not os.path.exists(out_p), "普通渲染帧不应误写保存文件"
        finally:
            with server._state_lock:
                server._pending_saves.pop(1, None)

        # 3. 真正带 save_id 的 full 帧才写出并弹出 _pending_saves
        with server._state_lock:
            server._pending_saves[99] = out_p
        server._on_frame(img, rid=99, is_full=True, tab_id="default", save_id=99)
        with server._state_lock:
            assert 99 not in server._pending_saves
        assert os.path.exists(out_p) and os.path.getsize(out_p) > 0


# ======================================================================
CASES = [test_meta_and_auth, test_open_and_meta_width_height, test_open_bad_file,
         test_save_bitwise_parity_with_core, test_save_default_params_short_path,
         test_ws_render_frame, test_ws_bad_token_rejected,
         test_serialization_roundtrip, test_stamp_apply_and_undo,
         test_stamp_brush_and_undo, test_crop_and_rotate, test_histogram,
         test_auto_rule, test_pick, test_defaults,
         test_open_upload_and_render_download, test_ai_endpoints_with_mock,
         test_ai_config_json_and_multiprovider,
         test_ai_presets_kind_settings_and_image_formats,
         test_thinking_depth_and_ai_mask_control,
         test_ai_mask_requires_image, test_ai_mask_save_parity,
         test_library_multi_image, test_ai_mask_local_engine,
         test_depth_relight_real_model, test_color_match,
         test_depth_of_field_real_model, test_polygon_mask,
         test_security_and_isolation_regressions]


def main():
    server._token = _TOKEN
    failures = 0
    for case in CASES:
        try:
            case()
            print(f"  [通过] {case.__name__}")
        except Exception:
            failures += 1
            print(f"  [失败] {case.__name__}")
            traceback.print_exc()
    print(f"\ntests_server: {len(CASES) - failures}/{len(CASES)} 通过")
    return 1 if failures else 0


if __name__ == "__main__":
    with client:            # 触发 startup/shutdown 事件
        sys_exit = main()
    raise SystemExit(sys_exit)
