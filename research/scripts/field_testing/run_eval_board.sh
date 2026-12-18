#!/usr/bin/env bash
# Use the board microphone and models from the installed MediVoice ARM64 kit.
set -euo pipefail
cd "$(dirname "$0")/../.."

if [[ ${1:-} == --export ]]; then
    shift
    exec .venv/bin/python -m src.eval.export_audio "$@"
fi
if [[ $# != 2 && !( $# == 3 && $1 == --mic ) ]]; then
    echo 'Micro: bash scripts/field_testing/run_eval_board.sh --mic logs/eval vi2en'
    echo 'WAV:   bash scripts/field_testing/run_eval_board.sh INPUT OUTPUT'
    echo 'ZIP:   bash scripts/field_testing/run_eval_board.sh --export SESSION [OUTPUT.zip]'
    exit 2
fi

source board/_env.sh
umask 077
mkdir -p logs/field_testing
exec 9>logs/field_testing/run.lock
flock -n 9 || { echo 'Dừng phiên Field Testing đang chạy trước khi mở Eval.'; exit 1; }
if [[ $1 == --mic && ${MEDIVOICE_MUTE_AUDIO:-0} == 1 ]]; then
    echo 'Bo đang tắt phát tiếng. Kiểm tra loa, thiết bị mặc định và MEDIVOICE_MUTE_AUDIO.' >&2
    exit 1
fi

# _env.sh supplies an optional CPU-affinity command and its arguments in PIN.
read -r -a pin_args <<< "$PIN"
exec "${pin_args[@]}" .venv/bin/python -m src.eval.ovac_eval "$@"
