@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1

set "PY=.venv\Scripts\python.exe"
rem 用于创建虚拟环境的 Python（需 3.12+）。本机 py -3 指向失效目录，故固定用 3.12。
set "BOOTSTRAP_PY=py -3.12"
if exist "%PY%" goto :py_ready
echo 正在创建 Python 虚拟环境…
%BOOTSTRAP_PY% -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1 || set "BOOTSTRAP_PY=python"
echo 使用：%BOOTSTRAP_PY%
%BOOTSTRAP_PY% -c "import sys; sys.exit(sys.version_info < (3, 12))" || goto :no_python
%BOOTSTRAP_PY% -m venv .venv || goto :fail

:py_ready
"%PY%" -c "import sys; sys.exit(sys.version_info < (3, 12))" || goto :no_python

node -e "const [major, minor] = process.versions.node.split('.').map(Number); process.exit(major > 22 || major === 22 && minor >= 12 ? 0 : 1)" || goto :no_node
node --input-type=module -e "await import('vite'); await import('three'); await import('three-mesh-bvh'); await import('pdfmake')" >nul 2>&1
if errorlevel 1 (
  echo 正在安装前端依赖…
  call npm ci --no-audit --no-fund
  if errorlevel 1 (
    echo 当前 npm 源安装失败，改用 npm 官方源重试…
    call npm ci --no-audit --no-fund --registry=https://registry.npmjs.org/ || goto :fail
  )
)

"%PY%" -c "import backend.capabilities" >nul 2>&1
if errorlevel 1 (
  call :install_python || goto :fail
)

if not exist "public\data\city.json" goto :prepare_data
if not exist "public\data\terrain.json" goto :prepare_data
goto :launch

:prepare_data
if not exist "创意二文件\创意二数据集\区域数据\building\zheng_apart.shp" (
  echo [错误] 缺少基础场景数据，请补齐 public\data\city.json 和 terrain.json，或恢复原始数据集。
  goto :fail
)
echo 正在生成基础场景数据…
"%PY%" -c "import shapefile, rasterio" >nul 2>&1
if errorlevel 1 (
  call :install_python || goto :fail
)
"%PY%" scripts\prepare_data.py || goto :fail

:launch
"%PY%" -u scripts\start_integrated.py %* || goto :fail
popd
exit /b 0

:no_python
echo [错误] 请安装 Python 3.12 或更新版本。如果 .venv 已失效，请重建该虚拟环境。
goto :fail

:no_node
echo [错误] 请安装 Node.js 22.12 或更新版本，推荐 Node.js 24。

:fail
echo 启动失败，请查看上方信息。
popd
pause
exit /b 1

:install_python
echo 正在安装 Python 依赖…
set "PIP_FLAGS=--disable-pip-version-check --timeout 60 --retries 3"
"%PY%" -m pip install %PIP_FLAGS% -r requirements-integration.txt
if errorlevel 1 (
  echo 当前 pip 源安装失败，改用清华镜像重试…
  "%PY%" -m pip install %PIP_FLAGS% -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements-integration.txt
)
exit /b %errorlevel%
