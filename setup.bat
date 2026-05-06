@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================================
echo          DocTranslator v2.5 — 环境配置脚本
echo ============================================================
echo.

:: ─── 1. Python 版本检测 ──────────────────────────────────────
echo [1/6] 检测 Python 环境...

where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未检测到 Python，请先安装 Python 3.10 或更高版本。
    echo         下载地址：https://www.python.org/downloads/
    pause
    exit /b 1
)

for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo        Python 版本: %PYVER%

for /f "tokens=1,2 delims=." %%a in ("%PYVER%") do (
    set PY_MAJOR=%%a
    set PY_MINOR=%%b
)

if %PY_MAJOR% lss 3 (
    echo [错误] 需要 Python 3.10 或更高版本，当前为 %PYVER%
    pause
    exit /b 1
)
if %PY_MAJOR% equ 3 if %PY_MINOR% lss 10 (
    echo [错误] 需要 Python 3.10 或更高版本，当前为 %PYVER%
    pause
    exit /b 1
)

echo        Python 版本满足要求 (3.10+)

:: 额外检测：Python 3.14+ 部分包可能不兼容
if %PY_MINOR% geq 14 (
    echo [警告] Python 3.14+ 部分包（PaddlePaddle、llama-cpp-python）可能尚无预编译 wheel
    echo        OCR 和本地模型功能可能受限，云端 API 不受影响
)
:: Python 3.13+ PaddlePaddle 无官方 wheel，标记跳过
set SKIP_PADDLE=0
if %PY_MINOR% geq 13 set SKIP_PADDLE=1
echo.

:: ─── 2. 升级 pip ─────────────────────────────────────────────
echo [2/6] 升级 pip...
python -m pip install --upgrade pip --quiet
if %errorlevel% neq 0 (
    echo [警告] pip 升级失败，继续使用当前版本
) else (
    echo        pip 已升级到最新版本
)
echo.

:: ─── 3. 安装基础依赖 ─────────────────────────────────────────
echo [3/6] 安装基础依赖...

echo        - PyQt6...
python -m pip install PyQt6>=6.6.0 --quiet
if %errorlevel% neq 0 (
    echo [错误] PyQt6 安装失败
    pause
    exit /b 1
)

echo        - PyMuPDF...
python -m pip install PyMuPDF>=1.24.0 --quiet

echo        - python-docx...
python -m pip install python-docx>=1.1.0 --quiet

echo        - openpyxl...
python -m pip install openpyxl>=3.1.0 --quiet

echo        - Pillow...
python -m pip install Pillow>=10.0.0 --quiet

echo        - requests...
python -m pip install requests>=2.31.0 --quiet

echo        - cryptography...
python -m pip install cryptography>=42.0.0 --quiet

echo        - rapidfuzz...
python -m pip install rapidfuzz>=3.6.0 --quiet

echo        - portalocker...
python -m pip install portalocker>=2.7.0 --quiet

echo        - python-bidi...
python -m pip install python-bidi>=0.4.2 --quiet

echo        - deep-translator (DeepL)...
python -m pip install deepl>=1.17.0 --quiet

echo        - PyInstaller...
python -m pip install pyinstaller>=6.5.0 --quiet

echo        基础依赖安装完成
echo.

:: ─── 4. PaddlePaddle / PaddleOCR ─────────────────────────────
echo [4/6] 安装 PaddlePaddle 和 PaddleOCR...

if %SKIP_PADDLE% equ 1 (
    echo [跳过] Python %PYVER% 不支持 PaddlePaddle
    echo        PaddlePaddle 目前仅提供 Python 3.8-3.12 的预编译 wheel
    echo        PaddleOCR 本地 OCR 功能不可用
    echo        可安装 Python 3.11/3.12 并行使用，或使用云端 OCR 引擎：
    echo          - 百度 OCR API
    echo          - 腾讯 OCR API
    echo          - GLM OCR API（智谱云端）
    echo        云端 OCR 引擎不受影响，翻译功能正常
    goto :skip_paddle
)

:: 检测 CUDA
set PADDLE_PKG=paddlepaddle
where nvidia-smi >nul 2>&1
if %errorlevel% equ 0 (
    echo        检测到 NVIDIA GPU，将安装 GPU 版 PaddlePaddle...
    set PADDLE_PKG=paddlepaddle-gpu
) else (
    echo        未检测到 GPU，将安装 CPU 版 PaddlePaddle...
)

echo        安装 %PADDLE_PKG%...
python -m pip install %PADDLE_PKG%>=2.6.0 --quiet
if %errorlevel% neq 0 (
    echo [警告] PaddlePaddle 安装失败，将尝试 CPU 版...
    python -m pip install paddlepaddle>=2.6.0 --quiet
)

echo        安装 PaddleOCR...
python -m pip install paddleocr>=2.7.0 --quiet
if %errorlevel% neq 0 (
    echo [警告] PaddleOCR 安装失败，OCR 功能将受限
) else (
    echo        PaddleOCR 安装成功
)

:skip_paddle
echo.

:: ─── 5. llama-cpp-python ─────────────────────────────────────
echo [5/6] llama-cpp-python 安装

:: 检测 C++ 编译工具链
set HAS_COMPILER=0
where cl 2>nul >nul && set HAS_COMPILER=1
where gcc 2>nul >nul && set HAS_COMPILER=1
where clang 2>nul >nul && set HAS_COMPILER=1

echo        请选择 llama-cpp-python 安装方式：
echo          [1] CPU 版（自动选择 wheel 或源码编译）
echo          [2] 跳过安装（仅使用云端 API）
echo.
set /p LLAMA_CHOICE="        请输入选项 [1/2] (默认 1): "

if "%LLAMA_CHOICE%"=="" set LLAMA_CHOICE=1

if "%LLAMA_CHOICE%"=="1" (
    echo        尝试安装 CPU 版 llama-cpp-python...

    :: 优先尝试预编译 wheel（无需编译器）
    echo        [1/2] 尝试预编译 wheel...
    python -m pip install llama-cpp-python>=0.2.56 ^
        --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --quiet 2>nul
    if %errorlevel% equ 0 (
        echo        llama-cpp-python（预编译 wheel）安装成功
        goto :llama_done
    )

    :: 预编译 wheel 失败，检查编译器
    echo        [2/2] 预编译 wheel 失败，尝试源码编译...
    if %HAS_COMPILER% equ 0 (
        echo [警告] 未检测到 C++ 编译器（MSVC/MinGW/Clang）
        echo        llama-cpp-python 源码编译需要 C++ 编译器
        echo        修复方法：
        echo          1. 安装 Visual Studio Build Tools：
        echo             https://visualstudio.microsoft.com/visual-cpp-build-tools/
        echo          2. 安装后重新运行本脚本
        echo        当前环境：本地模型功能不可用，仅可使用云端 API 引擎
        goto :skip_llama
    )

    :: 有编译器，源码编译
    set CMAKE_ARGS=-DLLAMA_BLAS=ON -DLLAMA_BLAS_VENDOR=OpenBLAS
    python -m pip install llama-cpp-python>=0.2.56 --quiet
    if %errorlevel% neq 0 (
        echo [警告] llama-cpp-python 源码编译失败
        echo        本地模型功能不可用
        echo        修复方法：安装 VS Build Tools 后重试
        echo          https://visualstudio.microsoft.com/visual-cpp-build-tools/
    ) else (
        echo        llama-cpp-python（源码编译）安装成功
    )
)

if "%LLAMA_CHOICE%"=="2" (
    echo        已跳过 llama-cpp-python 安装
    echo        本地 llama.cpp 模型功能将不可用，云端 API 不受影响
)

:llama_done
echo.

:skip_llama

:: ─── 6. 验证安装 ─────────────────────────────────────────────
echo [6/6] 验证安装...

python -c "import app" 2>nul
if %errorlevel% neq 0 (
    echo [警告] 基础导入验证失败，可能存在缺少的依赖
    echo        运行以下命令查看详细错误：
    echo        python -c "import app"
) else (
    echo        ✓ 基础导入验证通过
)

:: 逐模块验证
python -c "import PyQt6" 2>nul && echo        ✓ PyQt6 可用 || echo        ✗ PyQt6 不可用
python -c "import fitz" 2>nul && echo        ✓ PyMuPDF 可用 || echo        ✗ PyMuPDF 不可用
python -c "import docx" 2>nul && echo        ✓ python-docx 可用 || echo        ✗ python-docx 不可用
python -c "import openpyxl" 2>nul && echo        ✓ openpyxl 可用 || echo        ✗ openpyxl 不可用
python -c "import PIL" 2>nul && echo        ✓ Pillow 可用 || echo        ✗ Pillow 不可用
python -c "import cryptography" 2>nul && echo        ✓ cryptography 可用 || echo        ✗ cryptography 不可用
python -c "import requests" 2>nul && echo        ✓ requests 可用 || echo        ✗ requests 不可用
python -c "import paddleocr" 2>nul && echo        ✓ PaddleOCR 可用 || echo        ✗ PaddleOCR 不可用（OCR 功能受限）
python -c "import llama_cpp" 2>nul && echo        ✓ llama-cpp-python 可用 || echo        ✗ llama-cpp-python 不可用（本地模型功能受限）

echo.
echo ============================================================
echo         环境配置完成！
echo ============================================================
echo.
echo  启动程序：   python main.py
echo  打包精简版： pyinstaller build.spec -- --mode lite
echo  打包完整版： pyinstaller build.spec -- --mode full
echo.
echo  如有问题，请检查上方的失败项。
echo ============================================================

pause
endlocal
