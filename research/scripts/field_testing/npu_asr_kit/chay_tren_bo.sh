#!/usr/bin/env bash
# Thử encoder nhận giọng tiếng Việt (gipformer) trên NPU Hexagon của RB3, so với bản CPU của ứng dụng.
# Chạy tại thư mục này trên bo:   bash chay_tren_bo.sh
# Cần: bộ cài ~/medivoice (start.py đã chạy) và ~/medivoice-extra-*/.venv-qnn (ORT 1.31.1 + onnxruntime-qnn 2.7.0).
set -euo pipefail
cd "$(dirname "$0")"
EXTRA=$(ls -d "$HOME"/medivoice-extra-* 2>/dev/null | head -n 1)
[ -n "$EXTRA" ] && [ -x "$EXTRA/.venv-qnn/bin/python" ] || { echo "Chưa có môi trường QNN (~/medivoice-extra-*/.venv-qnn). Chạy start.py trước."; exit 1; }
MODEL_DIR="$HOME/medivoice/models/asr/onnx/gipformer-65m-rnnt-int8"
[ -f "$MODEL_DIR/decoder.onnx" ] || { echo "Không thấy $MODEL_DIR"; exit 1; }
# shellcheck disable=SC1091
source "$EXTRA/.venv-qnn/qnn-env.sh"
OUT="ket_qua_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$OUT"
# Cùng 40 câu tiếng Việt (tập vi_to_en của BTC, không dùng để hiệu chuẩn). Bản int8 của ứng dụng chạy CPU làm chuẩn.
for c in encoder_f1000.a16w8_mm8.qdq.onnx encoder_f1000.a8w8.qdq.onnx; do
  [ -f "$c" ] || continue
  echo "== $c trên NPU (HTP, cấm chạy dự phòng CPU)"
  "$EXTRA/.venv-qnn/bin/python" -B asr_encoder_htp.py parity --model-dir "$MODEL_DIR" --feats eval_vi.npz \
    --candidates "$c" --n 40 --threads 4 --qnn --output "$OUT/${c%.onnx}.json" 2>&1 \
    | grep -v -E 'rpcmem_android|W:onnxruntime' | tee "$OUT/${c%.onnx}.log" || echo "(lỗi, xem $OUT/${c%.onnx}.log)"
done
echo "Kết quả: $PWD/$OUT"
