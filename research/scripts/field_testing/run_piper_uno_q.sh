#!/usr/bin/env bash
# Run from the root of the standalone ARM64 Piper kit.
set -euo pipefail
cd "$(dirname "$0")"

if [[ $(uname -m) != aarch64 ]]; then
    echo "Gói này cần Linux ARM64." >&2
    exit 1
fi

if [[ ! -x runtime/python/bin/python3 ]]; then
    archives=(runtime/cpython-3.12*-aarch64-unknown-linux-gnu-install_only*.tar.gz)
    if [[ ${#archives[@]} != 1 || ! -f ${archives[0]} ]]; then
        echo "Cần đúng một file Python portable trong runtime/." >&2
        exit 1
    fi
    tar -xzf "${archives[0]}" -C runtime
fi

export PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
if [[ ! -x .venv-piper/bin/python ]]; then
    runtime/python/bin/python3 -m venv .venv-piper
fi
.venv-piper/bin/python -m pip install --no-index --find-links wheels \
    'piper-tts==1.3.0' 'onnxruntime==1.30.0' 'numpy==2.5.3'
exec .venv-piper/bin/python piper_compare.py --runs 12 --output "${1:-logs/piper_cpu_01}"
