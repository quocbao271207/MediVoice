#!/bin/bash
# Offline preparation for iPhone/iPad. The three native XCFrameworks ship with this kit.
set -euo pipefail
cd "$(dirname "$0")"

fail() { printf '%s\n' "$*" >&2; exit 1; }
require_file() { [[ -s "$1" ]] || fail "Thiếu tệp hoặc tệp trống — $1"; }

case "${1:-}" in
  ""|--check|--build) ;;
  *) fail "Cách dùng — bash setup_mac.sh [--check|--build]" ;;
esac

project=MediVoiceEdge.xcodeproj
for path in App/Info.plist App/MediVoice.entitlements App/Sources/MediVoiceApp.swift \
            App/Bridging/MediVoice-Bridging-Header.h App/Vendor/SherpaOnnx.swift \
            App/Resources/web/index.html App/Resources/web/huong-dan-ki-hieu.html \
            App/Resources/sign/{hand_landmarker,pose_landmarker_lite}.task \
            App/Resources/sign/model/{asl_basic,vsl_basic}.{json,onnx} \
            App/Resources/sign/ort/ort-wasm-simd-threaded.{mjs,wasm} \
            App/Resources/sign/wasm/vision_wasm_internal.{js,wasm} \
            Frameworks/{sherpa-onnx,onnxruntime,llama}.xcframework/Info.plist \
            Frameworks/sherpa-onnx.xcframework/ios-arm64/SherpaOnnxC.framework/{SherpaOnnxC,Headers/sherpa-onnx/c-api/c-api.h} \
            Frameworks/onnxruntime.xcframework/ios-arm64/onnxruntime.framework/onnxruntime \
            Frameworks/llama.xcframework/ios-arm64/llama.framework/{llama,Modules/module.modulemap} \
            models/vad/silero_vad.onnx models/mt/HY-MT1.5-1.8B-Q4_K_M.gguf \
            models/asr/gipformer-65m-rnnt-int8/{decoder.onnx,encoder.int8.onnx,joiner.int8.onnx,tokens.txt} \
            models/asr/parakeet-tdt-0.6b-v2-int8/{decoder.int8.onnx,encoder.int8.onnx,joiner.int8.onnx,tokens.txt} \
            models/asr/sense-voice-int8/{model.int8.onnx,tokens.txt} \
            models/lid/whisper-tiny/tiny-{decoder.int8.onnx,encoder.int8.onnx,tokens.txt} \
            models/tts/supertonic-3/{duration_predictor.int8.onnx,text_encoder.int8.onnx,vector_estimator.int8.onnx,vocoder.int8.onnx,tts.json,unicode_indexer.bin,voice.bin} \
            models/tts/vits-melo-tts-zh_en/{model.onnx,tokens.txt,lexicon.txt,phone.fst,date.fst,number.fst,new_heteronym.fst}
do
  require_file "$path"
done

if [[ -d App/Resources/web/ki-hieu-vsl ]]; then
  require_file "App/Resources/web/ki-hieu-vsl/index.json"
  clips=(App/Resources/web/ki-hieu-vsl/[0-9][0-9][0-9].mp4)
  [[ ${#clips[@]} -eq 131 ]] || fail "Cần đủ 131 video VSL."
  for clip in "${clips[@]}"; do
    require_file "$clip"
    require_file "${clip%.mp4}-1.jpg"
    require_file "${clip%.mp4}-2.jpg"
  done
  echo "Đã kiểm tra các tệp cần thiết, 131 video VSL và 262 ảnh."

else
  echo "Không có gói video VSL. Chiều chữ sang kí hiệu cần bổ sung video riêng."
fi

if [[ "${1:-}" == --check ]]; then
  require_file "$project/project.pbxproj"
  exit 0
fi

[[ $(uname -s) == Darwin ]] || fail "Cần máy Mac có Xcode và SDK iOS để dựng ứng dụng."
command -v xcodebuild >/dev/null || fail "Không tìm thấy Xcode."
xcrun --sdk iphoneos --show-sdk-path >/dev/null || fail "Hãy chọn Xcode có SDK iOS."
if [[ ! -s "$project/project.pbxproj" ]]; then
  require_file project.yml
  command -v xcodegen >/dev/null || fail "Thiếu dự án. Hãy chép lại thư mục $project từ bộ cài."
  xcodegen generate --spec project.yml
fi
require_file "$project/project.pbxproj"
if [[ "${1:-}" == --build ]]; then
  xcodebuild -project "$project" -scheme MediVoiceEdge -configuration Release \
    -destination 'generic/platform=iOS' -derivedDataPath "$PWD/build/DerivedData" \
    -disableAutomaticPackageResolution CODE_SIGNING_ALLOWED=NO build
  echo "Đã dựng bản kiểm tra chưa ký. Hãy ký bằng Xcode để cài lên thiết bị."
fi
echo "Mở $project bằng Xcode. Chọn Team và thiết bị trong Xcode rồi chạy MediVoiceEdge."
echo "Dự án đã đóng gói thư mục models cùng ứng dụng."
