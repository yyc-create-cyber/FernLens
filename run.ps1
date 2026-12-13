<#
.SYNOPSIS
    FernLens 本地运行（Web UI，开发即用）
.DESCRIPTION
    在仓库根目录执行 .\run.ps1，支持透传参数给 server.py，例如：
        .\run.ps1 --port 8000
        .\run.ps1 --token mysecret --port 8642

    首次运行自动创建 .venv、安装依赖、构建前端，然后启动服务端；
    就绪后控制台会打印：FERNLENS_SERVER_READY http://127.0.0.1:<port>
    默认启用 --no-auth（除非显式传入 --token），浏览器打开打印地址即可。
#>
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$PyMirror = 'https://mirrors.aliyun.com/pypi/simple',
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ServerArgs = @()
)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

Set-Location $PSScriptRoot

$venvPy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$coreImports = 'fastapi, uvicorn, cv2, numpy, pydantic, multipart'
$corePackages = @('numpy', 'opencv-python', 'fastapi', 'uvicorn[standard]', 'pydantic', 'python-multipart')

function Test-PyImport {
    param([string]$Modules)
    & $venvPy -c "import $Modules" 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Install-OptionalPackage {
    param([string]$Name)
    if (Test-PyImport $Name) { return }
    Write-Host "[可选] 安装 $Name ..."
    & $venvPy -m pip install --disable-pip-version-check -q -i $PyMirror $Name 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[可选] $Name 安装失败，已跳过（不影响基本功能）"
    }
}

# ---- 0. 虚拟环境 ----
if (-not (Test-Path $venvPy)) {
    Write-Host '[初始化] 未找到 .venv，正在创建虚拟环境...'
    $basePy = $null
    $baseArgs = @()

    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -c 'import sys' 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $basePy = 'py'
            $baseArgs = @('-3')
        }
    }
    if (-not $basePy -and (Get-Command python -ErrorAction SilentlyContinue)) {
        $basePy = 'python'
    }
    if (-not $basePy) {
        Write-Host '[错误] 未找到 Python 3，请先安装 Python 3.11+ 并加入 PATH' -ForegroundColor Red
        exit 1
    }

    & $basePy @baseArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[错误] 创建虚拟环境失败：请确认 Python 版本 >= 3.9 且自带 venv' -ForegroundColor Red
        exit 1
    }
}

# ---- 1. 核心依赖 ----
if (-not (Test-PyImport $coreImports)) {
    Write-Host '[初始化] 安装后端依赖...'
    & $venvPy -m pip install --disable-pip-version-check -q -i $PyMirror -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[提示] requirements.txt 安装失败，改用核心依赖列表重试...' -ForegroundColor Yellow
        & $venvPy -m pip install --disable-pip-version-check -q -i $PyMirror @corePackages
        if ($LASTEXITCODE -ne 0) {
            Write-Host '[错误] 后端依赖安装失败，请检查网络后重试' -ForegroundColor Red
            exit 1
        }
    }
    if (-not (Test-PyImport $coreImports)) {
        Write-Host '[错误] 依赖安装完成但仍无法导入，请手动检查 .venv' -ForegroundColor Red
        exit 1
    }
}

# ---- 2. 可选依赖：rawpy / pyopencl / onnxruntime ----
foreach ($pkg in @('rawpy', 'pyopencl', 'onnxruntime')) {
    Install-OptionalPackage $pkg
}

# ---- 3. 前端：dist 缺失才构建 ----
$distIndex = Join-Path $PSScriptRoot 'frontend\dist\index.html'
if (-not (Test-Path $distIndex)) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Host '[警告] 未找到 npm 且前端未构建，将仅启动 API（无 Web UI）' -ForegroundColor Yellow
    } else {
        Write-Host '[初始化] 构建前端（Vue3 + Vite）...'
        Push-Location (Join-Path $PSScriptRoot 'frontend')
        try {
            $buildOk = $true
            if (-not (Test-Path 'node_modules')) {
                & npm install --no-audit --no-fund
                if ($LASTEXITCODE -ne 0) {
                    Write-Host '[警告] npm install 失败，将仅启动 API' -ForegroundColor Yellow
                    $buildOk = $false
                }
            }
            if ($buildOk) {
                & npm run build
                if ($LASTEXITCODE -ne 0) {
                    Write-Host '[警告] 前端构建失败，将仅启动 API' -ForegroundColor Yellow
                }
            }
        } finally {
            Pop-Location
        }
    }
}

# ---- 4. 启动服务端 ----
Write-Host ''
Write-Host '=========================================================='
Write-Host '  FernLens 服务端启动中... 浏览器打开下面打印的地址'
Write-Host '=========================================================='

$launchArgs = @('server.py')
if (($ServerArgs -notcontains '--no-auth') -and ($ServerArgs -notcontains '--token')) {
    $launchArgs += '--no-auth'
}
$launchArgs += $ServerArgs

& $venvPy @launchArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host ''
    Write-Host '[错误] 服务端异常退出，请查看上方报错' -ForegroundColor Red
    exit $LASTEXITCODE
}
