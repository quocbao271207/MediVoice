@echo off
chcp 65001 >nul
rem MediVoice Edge - BAN QUAY KI HIEU (ban rieng, khong phai ban demo).
rem Giao dien rieng web\dist-quay (tao bang: cd web ^&^& pnpm build:quay). Mo thang man Quay,
rem co nut Quay / Ket thuc. Moi lan quay luu thanh 2 file, dat ten theo ki hieu va so lan quay:
rem   <thu muc>\VSL\<ki hieu>\<ki hieu> - lan N.webm   video camera
rem   <thu muc>\VSL\<ki hieu>\<ki hieu> - lan N.json   khung xuong ban tay + than nguoi tung khung hinh
rem   <thu muc>\danh-sach-lan-quay.csv                 moi lan quay mot dong
rem Thu muc: MEDIVOICE_SIGN_RECORDINGS, mac dinh MediVoice_Quay_Ki_Hieu canh thu muc du an.
rem Chay o cong rieng 8766, nen ban demo (Run_MediVoice.bat, cong 8765) van mo duoc cung luc.
cd /d "%~dp0"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
rem Limit NumPy scratch buffers on PCs also running the translation engines.
if not defined OPENBLAS_NUM_THREADS set "OPENBLAS_NUM_THREADS=1"
set "MEDIVOICE_WEB_LAN=0"
if "%MEDIVOICE_SIGN_RECORDINGS%"=="" set "MEDIVOICE_SIGN_RECORDINGS=%~dp0..\MediVoice_Quay_Ki_Hieu"
for %%I in ("%MEDIVOICE_SIGN_RECORDINGS%") do set "MEDIVOICE_SIGN_RECORDINGS=%%~fI"
if "%MEDIVOICE_WEB_PORT%"=="" set "MEDIVOICE_WEB_PORT=8766"
set "MEDIVOICE_WEB_DIST=%~dp0web\dist-quay"

if not exist ".venv\Scripts\python.exe" (
  echo [CHUA CAI DAT] Chua tim thay moi truong Python ^(.venv^).
  echo Hay bam dup CAI_DAT.bat ^(chay 1 lan duy nhat^) truoc.
  pause
  exit /b 1
)
if not exist "web\dist-quay\index.html" (
  echo [THIEU BAN QUAY] Khong tim thay web\dist-quay\index.html.
  echo Tao ban quay: cd web ^&^& pnpm build:quay
  pause
  exit /b 1
)
if not exist "web\dist-quay\huong-dan-quay.json" (
  echo [THIEU DANH MUC] Thieu huong-dan-quay.json trong web\dist-quay.
  pause
  exit /b 1
)
if not exist "%MEDIVOICE_SIGN_RECORDINGS%" mkdir "%MEDIVOICE_SIGN_RECORDINGS%"
if not exist "%MEDIVOICE_SIGN_RECORDINGS%\" (
  echo [LOI] Khong tao duoc thu muc luu video.
  pause
  exit /b 1
)

echo ========================================================================
echo   MEDIVOICE EDGE - BAN QUAY KI HIEU  (http://127.0.0.1:%MEDIVOICE_WEB_PORT%/)
echo ========================================================================
echo   Chon VSL hoac ASL. Mo Danh muc, loc Can quay va xem huong dan.
echo   Bat camera, danh dau dong y cua nguoi ki, nhan Space de quay va dung.
echo   Bam Xem lai de kiem tra, roi chon Muc chua quay de tiep tuc.
echo   Video va khung xuong duoc luu tai "%MEDIVOICE_SIGN_RECORDINGS%"
echo.
rem Keep bundled Python/MSVC runtime DLLs ahead of any host PATH entries, and repair
rem pyvenv.cfg automatically if the extracted folder was moved/renamed after CAI_DAT.bat.
if exist "runtime\python\python.exe" (
  "runtime\python\python.exe" -c "import pathlib; r=pathlib.Path('.').resolve(); h=f'home = {r / \"runtime\" / \"python\"}'; [p.write_text('\n'.join(h if l.startswith('home =') else l for l in p.read_text('utf-8').splitlines())+'\n','utf-8') for p in (r/'.venv'/'pyvenv.cfg', r/'.venv-tts'/'pyvenv.cfg') if p.is_file()]" 2>nul
  set "PATH=%~dp0.venv\Scripts;%~dp0runtime\python;%PATH%"
) else (
  set "PATH=%~dp0.venv\Scripts;%PATH%"
)
title MediVoice - Quay ki hieu (dong cua so nay de tat)
".venv\Scripts\python.exe" -m src.web --open %*
set "ERR=%ERRORLEVEL%"
if not "%ERR%"=="0" (
  echo.
  echo [LOI] Ung dung dung voi ma loi %ERR%.
  pause
)
exit /b %ERR%
