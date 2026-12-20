@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title VK Video Downloader - build

echo ============================================
echo  VK Video Downloader build
echo  Project dir: %CD%
echo ============================================
echo.

rem ---- Python: venv > python > py launcher ----
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
    echo [ERROR] Python not found. Install Python 3.11+ from python.org.
    goto :fail
)
echo Using Python: %PY%
%PY% --version
echo.

rem ---- sanity checks ----
if not exist "run.py" (
    echo [ERROR] run.py not found next to this .bat.
    goto :fail
)
if not exist "vkvideo_dl\gui.py" (
    echo [ERROR] vkvideo_dl\gui.py not found.
    goto :fail
)
if not exist "bin\ffmpeg.exe" (
    echo [ERROR] bin\ffmpeg.exe is missing.
    echo         Download ffmpeg-release-essentials ^(gyan.dev^),
    echo         put ffmpeg.exe and ffprobe.exe into the bin\ folder.
    goto :fail
)
if not exist "bin\ffprobe.exe" (
    echo [ERROR] bin\ffprobe.exe is missing.
    goto :fail
)

echo [1/3] Installing dependencies...
%PY% -m pip install -U "yt-dlp[default]" pyinstaller
if errorlevel 1 goto :fail
echo.

echo [2/3] Building exe (2-5 min, output goes to build_log.txt)...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name VKVideoDownloader ^
    --collect-all yt_dlp ^
    --add-binary "bin\ffmpeg.exe;bin" ^
    --add-binary "bin\ffprobe.exe;bin" ^
    run.py > build_log.txt 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller failed. Last 25 lines of build_log.txt:
    echo --------------------------------------------
    powershell -NoProfile -Command "Get-Content -LiteralPath 'build_log.txt' -Tail 25"
    echo --------------------------------------------
    goto :fail
)

echo [3/3] Checking result...
if not exist "dist\VKVideoDownloader.exe" (
    echo [ERROR] Build reported success but exe is missing.
    echo         Check antivirus quarantine ^(Windows Security - Protection history^).
    goto :fail
)

echo.
echo SUCCESS: %CD%\dist\VKVideoDownloader.exe
start "" explorer "%CD%\dist"
echo.
pause
exit /b 0

:fail
echo.
echo BUILD FAILED. See messages above / build_log.txt
pause
exit /b 1