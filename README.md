# FernLens

**全能 AI 本地照片与视频调色工作站 · AI-Powered Local Photo & Video Color Grading Studio**

[简体中文](#-简体中文) · [English](#-english)

---

<a id="-简体中文"></a>

## 简体中文

> 拍了一堆好照片或视频素材，想修出胶片感、电影感或大光圈虚化，却不想每次都对着几十个滑块从零折腾？  
> **FernLens** 是一套运行在本地的跨平台调色工作站——不仅提供 Lightroom 风格的非破坏性调色、裁切旋转、复合蒙版、GPU 降噪、仿制图章与视频 LUT 工作流，还深度融合了**本地 ONNX 视觉模型与多协议 AI 大模型**：所有 AI 调整最终都落回原生滑块、RGB 曲线、三路色轮与局部蒙版，随时微调、随时撤销（`Ctrl+Z`），完整保留原片质感。

### 核心功能

#### 1. 专业非破坏性照片调色
- **光线与影调**：曝光、对比度、高光、阴影、白色/黑色色阶，以及四通道（RGB / 红 / 绿 / 蓝）可编辑曲线与实时直方图；支持在 **视图 → 显示直方图** 中开启图片上方常驻直方图浮层。
- **颜色与分级**：色温、色调、饱和度、自然饱和度、黑白模式；**HSL 画布取色器**（内置纯黑/纯白无效区域防护）；阴影 / 中间调 / 高光 / 全局四色轮颜色分级。
- **裁切、拉直、旋转与翻转**：支持 **左转 90° / 右转 90° / 旋转 180° / 水平翻转 / 垂直翻转**、**-45° ~ +45° 自由拉直** 实时预览、9 种常用画幅比例锁定（自由 / 原图 / 1:1 / 3:2 / 4:3 / 16:9 / 2:3 / 3:4 / 9:16），实时显示裁切像素尺寸并自动同步所有蒙版几何坐标。
- **GPU 加速降噪与质感**：支持 OpenCL GPU 加速（无 GPU 时自动回退 CPU）的明度降噪、杂色降噪、胶片颗粒，以及清晰度、锐度与去朦胧。
- **仿制图章**：Photoshop 风格柔边画笔仿制（大小、羽化、不透明度、对齐取样、实时涂抹预览、逐笔撤销）。
- **滤镜预设与完整历史**：内置及自定义滤镜预设（支持 JSON 导入/导出）、多步历史快照一键跳转、按住 `\` 随时对比原图。

#### 2. 本地 AI 蒙版与复合蒙版
- **AI 一键蒙版（完全本地运行）**：一键识别 **主体 / 人物 / 背景 / 天空 / 近景深度 / 远景深度**，由本地 HuggingFace ONNX 模型（`SAM 2.1` / `U²-Net` / `SkySeg` / `YOLOv8n` / `Depth Anything V2`）推理完成，**图像不出本机**，无需云端 API Key。
- **手动与复合蒙版**：支持线性渐变、径向渐变、画笔与自定义多边形，并支持在同一蒙版内对任意 AI / 手动区域进行 **添加 / 减去** 复合运算（按 `O` 开关红色蒙版叠加）。

#### 3. AI 调色全家桶
- **AI 精修 & AI 调色助手**：看图分析光影与色彩，既可对话聊思路，也可一键生成可微调的全局参数与局部蒙版；支持自定义精修需求、调整强度与思考深度控制。
- **多协议接口管理（`api.json`）**：支持 **OpenAI Chat / OpenAI Responses / Anthropic / Gemini / OpenAI Image / 火山引擎 / 通义千问** 等多协议与预设模板，自动保存至程序目录 `api.json`，支持无限接口与多模型随时切换。
- **AI 景深虚化、景深立体调色与参考仿色（本地模型）**：
  - **AI 调节景深**：基于 `Depth Anything V2` 估算三维深度，点击画面即可重新对焦并调节光圈虚化与高光散景。
  - **AI 景深立体调色**：自动分离近景/远景并套用立体光影预设（主体聚光、空气透视、冷暖景深、电影暗调）。
  - **AI 参考仿色**：从参考剧照或样片提取 CIELAB 色彩、影调与三路分级氛围，一键迁移到当前照片（支持保护主体肤色/明度）。

#### 4. 视频调色、3D LUT 与统一顶栏多标签页
- **统一单行顶栏与多标签页（`Ctrl+T`）**：顶栏菜单选项与简洁扁平矩形标签页（`标签页 1`、`标签页 2`…）同栏排布，每个标签页完全隔离照片与视频素材及各自调色状态，互不干扰。
- **视频剪辑与 LUT 烧入**：支持视频导入、时间轴预览与播放、片段截切、多段合并、`.cube` 3D LUT 导入/强度调节/导出，以及将调色与 LUT 烧入导出为视频。

#### 5. 简洁扁平界面、五套主题与双语切换
- 全面去除毛玻璃与类拟物装饰，采用低饱和度、高对比度与 1px 细边框的现代桌面扁平视觉；可在 **顶栏 → 应用 → 主题风格** 或顶栏右侧外观按钮实时切换 5 套主题与中/英文界面：
  - **薰衣草（Lavender）**：低饱和淡紫浅色界面，清晰柔和、层次克制
  - **碧海（Ocean）**：低饱和淡蓝浅色界面，清爽沉静、久看不累
  - **薄荷（Mint）**：低饱和浅绿浅色界面，清新舒目、通透克制
  - **沙滩（Sand）**：柔和浅黄背景搭配深绿主按钮，自然温润、高对比可读
  - **经典（Classic）**：仿Lightroom 风格中性灰专业暗色工作室

### 常用快捷键

| 快捷键 | 功能 |
| --- | --- |
| `Ctrl+O` / `Ctrl+S` | 导入照片 / 保存当前图片 |
| `Ctrl+T` | 新建标签页 |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做 |
| `Ctrl+R` | 重置全部调色参数 |
| `C` | 进入 / 退出 裁切与旋转模式 |
| `\`（按住） | 对比原图 |
| `0` / `1` / `+` / `-` | 适应窗口 / 100% 实际大小 / 放大 / 缩小 |
| `O` | 开关蒙版红色选区叠加 |
| `Q` / `E`（`Shift` 加倍） | 旋转当前线性渐变蒙版 |
| `[` / `]` | 缩小 / 放大仿制图章笔刷 |
| `Enter` / `Esc` | 确认（裁剪/多边形）/ 取消当前工具模式 |

### 编译与启动

> 环境要求：**Python 3.11+**、**Node.js 18+**（Windows / macOS / Linux 通用）

#### 方式一：Windows 一键启动（PowerShell）

```pwsh
.\run.ps1
```

脚本会自动创建 `.venv`、安装依赖、构建 `frontend/` 并输出本地访问地址；也可以运行 `.\start-web.ps1` 自动打开浏览器。

#### 方式二：手动编译与启动（全平台）

```bash
# 1. 创建虚拟环境并安装后端依赖
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt
pip install rawpy onnxruntime   # 可选：RAW 格式解码 & 本地 AI 蒙版/景深引擎
pip install pyopencl            # 可选：OpenCL GPU 硬件加速（未安装自动回退 CPU）

# 2. 构建 Vue 3 前端
cd frontend
npm install
npm run build
cd ..

# 3. 启动本地服务端（浏览器访问 http://127.0.0.1:8642）
python server.py --no-auth --port 8642
```

如需运行带原生窗口与文件对话框的 Electron 桌面开发模式：

```bash
cd desktop && npm install && npm start
```

### 打包桌面安装包

#### Windows
- 一键打包全部目标（安装版 + 便携版）：运行 `package.bat`
- 仅构建 NSIS 安装版（不生成便携版）：
  ```pwsh
  npm --prefix frontend run build
  .\.venv\Scripts\pyinstaller.exe build\fernlens-server.spec --noconfirm --distpath backend-dist
  cd desktop
  node node_modules\electron-builder\out\cli\cli.js --win nsis --x64
  ```
  产物位于 `desktop/release/FernLens-Setup-<version>.exe`。

#### macOS
确保已安装 **Node.js 18+**、**Python 3** 与 **Xcode 命令行工具**（`xcode-select --install`），在项目根目录执行：

```bash
chmod +x package.command
./package.command
```

产物 `FernLens-Setup-<version>-<arch>.dmg` 位于 `desktop/release/`。如遇未签名提示“无法验证开发者”，可执行：

```bash
xattr -dr com.apple.quarantine /Applications/FernLens.app
```

---

<a id="-english"></a>

## English

> **FernLens** is a local-first, cross-platform photo & video color grading studio built with **Vue 3 + TypeScript + FastAPI + OpenCL + Local ONNX + Electron**.  
> It combines Lightroom-style non-destructive grading, lossless crop/rotate/flip, composite masking, GPU-accelerated denoising, clone stamping, and video 3D LUT workflows with **local HuggingFace vision models** and **multi-protocol AI assistants**. Every AI suggestion maps cleanly back to native sliders, RGB curves, 3-way color wheels, and local masks—fully editable and undoable (`Ctrl+Z`).

### Key Features

#### 1. Non-Destructive Photo Grading
- **Light & Tone**: Exposure, Contrast, Highlights, Shadows, Whites, Blacks, plus 4-channel RGB tone curves (Master / R / G / B) and live histogram; toggle **View → Show Histogram** to keep a persistent histogram overlay floating over the image canvas.
- **Color & Grading**: Temperature, Tint, Saturation, Vibrance, Black & White mode, **HSL Color Picker** (with pure black/white guard), and 3-way **Color Grading** wheels (Shadows / Midtones / Highlights / Global + Balance).
- **Crop, Straighten, Rotate & Flip**: Lossless **90° Left / 90° Right / 180° rotation**, **Horizontal & Vertical Flip**, smooth **-45° to +45° Straighten** preview, 9 aspect ratio presets (`Free`, `Original`, `1:1`, `3:2`, `4:3`, `16:9`, `2:3`, `3:4`, `9:16`), live cropped pixel readout, and automatic mask geometry remapping.
- **GPU Denoise & Detail**: OpenCL GPU-accelerated Luminance Denoise, Color Denoise, and Film Grain (with automatic CPU fallback), plus Clarity, Sharpness, and Dehaze.
- **Clone Stamp**: Photoshop-style feathered clone brush with Size, Feather, Opacity, Aligned sampling, real-time stroke preview, and stroke undo/clear.
- **Presets & History**: Built-in & custom filter presets (JSON import/export), full snapshot history jumping (`Ctrl+Z` / `Ctrl+Y`), and hold-`\` Before/After comparison.

#### 2. Local AI Masks & Composite Masking
- **100% Local AI Smart Masks**: One-click **Subject / Person / Background / Sky / Foreground Depth / Far Depth** masks powered locally by HuggingFace ONNX models (`SAM 2.1`, `U²-Net`, `SkySeg`, `YOLOv8n`, `Depth Anything V2`)—no cloud API key required and photos never leave your machine.
- **Manual & Composite Masks**: Linear Gradient, Radial Gradient, Brush, and Custom Polygon masks with **Add / Subtract** composite sub-regions (`O` to toggle red mask overlay).

#### 3. AI Grading Suite
- **AI Grade & AI Chat Assistant**: Ask for visual critique or natural-language grading edits; AI directly outputs editable global adjustments and mask operations with configurable grading strength and thinking depth.
- **Multi-Protocol Provider Manager (`api.json`)**: Supports **OpenAI Chat**, **OpenAI Responses**, **Anthropic**, **Gemini**, **OpenAI Image**, **Volcengine**, and **DashScope** with built-in provider presets, unlimited endpoints, and per-session model switching stored in `api.json`.
- **Local AI Studio**:
  - **AI Depth of Field**: Optical bokeh simulation via `Depth Anything V2`—click directly on the photo to rack focus and adjust aperture blur & highlight bokeh.
  - **AI Depth Relight**: Splits foreground/background via depth map with built-in relighting looks (*Studio Pop*, *Atmospheric Haze*, *Warm-Cool Split*, *Cinematic Depth*).
  - **AI Reference Color Match**: Transfers CIELAB palette, tonal dynamics, and 3-way color balance from any reference image with optional subject protection.

#### 4. Video Grading, 3D LUTs & Unified Single-Row Multi-Tab Bar
- **Unified Top Bar & Isolated Tabs (`Ctrl+T`)**: Top-bar menus and clean flat rectangular tabs (`Tab 1`, `Tab 2`…) live on a single streamlined row, keeping independent photo and video projects completely isolated side-by-side.
- **Video Workflow & LUT Burn-In**: Import video clips, scrub/play, trim clips, merge multiple clips, load/adjust/export `.cube` 3D LUTs, and export graded videos with LUTs burned in.

#### 5. Clean Flat Desktop UI, 5 Curated Themes & Bilingual Support
- Built with a calm, spacious, border-based flat aesthetic (no frosted glass or skeuomorphic bloat). Switch anytime between 5 curated themes and Chinese / English via **Top Bar → App → Theme** or the top-right palette button:
  - **Lavender** (`薰衣草`): restrained soft lavender light palette with crisp contrast
  - **Ocean** (`碧海`): low-saturation pale blue light palette, calm and effortless to read
  - **Mint** (`薄荷`): fresh pale green light palette, clean and easy on the eyes
  - **Sand** (`沙滩`): soft pale yellow canvas paired with deep forest green primary buttons
  - **Classic** (`经典`): Lightroom-inspired matte neutral dark studio workspace

### Keyboard Shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` / `Ctrl+S` | Import Photos / Save Image |
| `Ctrl+T` | New Tab |
| `Ctrl+Z` / `Ctrl+Y` | Undo / Redo |
| `Ctrl+R` | Reset All Adjustments |
| `C` | Toggle Crop & Rotate Mode |
| `\` (hold) | Compare with Original |
| `0` / `1` / `+` / `-` | Fit / 100% / Zoom In / Zoom Out |
| `O` | Toggle Red Mask Overlay |
| `Q` / `E` (`+Shift` ×15) | Rotate Selected Linear Gradient Mask |
| `[` / `]` | Decrease / Increase Clone Stamp Brush Size |
| `Enter` / `Esc` | Apply (Crop / Polygon) / Cancel Active Tool |

### Quick Start & Development

> Requirements: **Python 3.11+**, **Node.js 18+** (Windows / macOS / Linux)

#### Windows Quick Launch (PowerShell)

```pwsh
.\run.ps1
```

Creates `.venv`, installs dependencies, builds `frontend/`, and starts the local server (or run `.\start-web.ps1` to auto-open the browser).

#### Manual Build & Run (All Platforms)

```bash
# 1. Create virtualenv & install Python dependencies
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt
pip install rawpy onnxruntime   # Optional: RAW decode & local AI masks/depth
pip install pyopencl            # Optional: OpenCL GPU acceleration (auto CPU fallback)

# 2. Build Vue 3 frontend
cd frontend
npm install
npm run build
cd ..

# 3. Start local server and open http://127.0.0.1:8642
python server.py --no-auth --port 8642
```

To launch the Electron desktop wrapper in development mode:

```bash
cd desktop && npm install && npm start
```

### Packaging Desktop Installers

#### Windows
- Build installer + portable via one-click script: run `package.bat`
- Build **NSIS Installer only** (without portable):
  ```pwsh
  npm --prefix frontend run build
  .\.venv\Scripts\pyinstaller.exe build\fernlens-server.spec --noconfirm --distpath backend-dist
  cd desktop
  node node_modules\electron-builder\out\cli\cli.js --win nsis --x64
  ```
  Output: `desktop/release/FernLens-Setup-<version>.exe`.

#### macOS
With **Node.js 18+**, **Python 3**, and **Xcode Command Line Tools** (`xcode-select --install`) installed:

```bash
chmod +x package.command
./package.command
```

Output: `desktop/release/FernLens-Setup-<version>-<arch>.dmg`. For unsigned builds on first launch, remove the quarantine flag:

```bash
xattr -dr com.apple.quarantine /Applications/FernLens.app
```

### License

See [LICENSE](./LICENSE).
