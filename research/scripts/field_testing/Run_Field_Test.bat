@echo off
setlocal
if not defined MEDIVOICE_BOARD set "MEDIVOICE_BOARD=rb3"
if not defined MEDIVOICE_BOARD_DIR set "MEDIVOICE_BOARD_DIR=~/medivoice"
echo Open http://127.0.0.1:8770 for MediVoice and http://127.0.0.1:8771 for board logs.
echo Wait until Field Testing prints its log location. Keep this window open.
ssh -t -o BatchMode=yes -o ConnectTimeout=6 -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -L 127.0.0.1:8770:127.0.0.1:8765 -L 127.0.0.1:8771:127.0.0.1:8766 %MEDIVOICE_BOARD% "cd %MEDIVOICE_BOARD_DIR% && bash scripts/field_testing/run_field_test.sh %*"
exit /b %ERRORLEVEL%
