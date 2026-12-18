# Phân đoạn người nói R4

Lớp `SpeakerDetector` giữ nguyên bản thử 1. [Bản thử 2B](../../docs/research/SPEAKER_R4_V2.md) dùng `CandidateDetector` và ba tệp trọng số bổ sung `turns.npz`, `short_overlap.npz`, `overlap_scan.npz`. Khôi phục các trọng số theo [hướng dẫn của kho](../../../README.md). Hướng dẫn tải dưới đây chỉ áp dụng cho mô hình phân đoạn chung.

[Trọng số ONNX FP32](https://huggingface.co/onnx-community/pyannote-segmentation-3.0/tree/733a93b6473d019a773298e08cefa686894b1854) chuyển từ [pyannote/segmentation-3.0](https://huggingface.co/pyannote/segmentation-3.0). Giấy phép [MIT, CNRS 2023](LICENSE), tệp giấy phép có cùng mã Git blob `57096acc294a0ddb9282612549056ede76cb8213` với nguồn gốc. Quá trình nhận diện không tải tệp hoặc gửi âm thanh.

## Khôi phục trên máy mới

Chạy tại thư mục `research` với môi trường Python có các gói trong `requirements-r4.txt`. Đọc giấy phép trước khi sử dụng và giữ kèm giấy phép khi phân phối.

```powershell
$target = 'models/speaker_r4/segmentation-3.0.onnx'
if (Test-Path -LiteralPath $target) { throw 'Đã có tệp mô hình.' }
$source = 'https://huggingface.co/onnx-community/pyannote-segmentation-3.0/resolve/733a93b6473d019a773298e08cefa686894b1854/onnx/model.onnx'
Invoke-WebRequest -Uri $source -OutFile $target
if ((Get-FileHash -LiteralPath $target).Hash -ne '057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25') { throw 'Sai SHA-256.' }
& .venv\Scripts\python.exe -B -m pytest -q tests/test_r4_detector.py
```

## Đầu vào và đầu ra

```python
import soundfile as sf
from src.speaker_r4.detector import SpeakerDetector

detector = SpeakerDetector()
pcm, rate = sf.read("sample.wav", dtype="float32")
events = detector.detect(pcm, rate)
```

- Dùng một phiên ONNX Runtime CPU một luồng cho mỗi tiến trình. Dữ liệu mono dạng số thực trong khoảng từ −1 đến 1, ưu tiên 16 kHz. Tần số khác được đổi bằng SciPy. Tệp đa kênh phải được chọn kênh trước khi đo.
- Mỗi cửa sổ nhận 160.831 mẫu, trả 593 khung với bước 270 mẫu tương đương 16,875 ms. [Cấu hình bộ xử lý](https://huggingface.co/onnx-community/pyannote-segmentation-3.0/blob/733a93b6473d019a773298e08cefa686894b1854/preprocessor_config.json) ghi độ lệch 990 mẫu. Câu ngắn được đệm hai đầu, chỉ lấy kết quả trong thời gian thực của câu. Với câu dài, bước cửa sổ tối đa 6,98625 giây.
- [Bảy lớp](https://huggingface.co/onnx-community/pyannote-segmentation-3.0/blob/733a93b6473d019a773298e08cefa686894b1854/config.json) gồm im lặng, ba giọng cục bộ và ba cặp chồng. Khi ghép cửa sổ chỉ cộng xác suất đã chuẩn hoá của các cặp nói chồng và hoạt động tiếng nói. Đổi người được xác định bên trong từng cửa sổ vì chỉ số người có thể hoán đổi.
- `overlap` là khoảng nửa mở [start_ms, end_ms). Mỗi đoạn gồm ít nhất ba khung vượt 0,30, đỉnh đạt 0,50, cho phép lỗ hổng dài tối đa hai khung. `change` là điểm start_ms bằng end_ms tại lúc người mới bắt đầu. Cần hai đoạn nói đơn khác nhau, mỗi đoạn có ít nhất năm khung liên tiếp và xác suất trung bình đạt 0,60. Nếu có chồng trước lúc bàn giao lượt, lùi mốc đến đầu cặp chứa giọng mới. Hai loại biến cố có thể cùng xuất hiện. Điểm `score` biểu thị mức bằng chứng của mô hình, chưa hiệu chuẩn độ chính xác.
- Không có dự đoán chỉ có nghĩa bộ phát hiện chưa thấy biến cố đủ mạnh. Khi dùng với quy tắc chặn tự phát, khởi tạo `SpeakerDetector(require_speech=True)`. Nếu không có biến cố và không có tối thiểu năm khung tiếng nói liên tục đạt 0,70, bộ phát hiện ném `UncertainAudioError`. Lỗi đầu vào, mô hình, thời hạn hoặc kết quả thiếu phải được xử lý riêng trước khi cho phép dịch hoặc phát.

Bản này đo định vị nói đè và đổi người trên WAV. Chưa có nhận dạng danh tính qua nhiều cửa sổ, tách từng nguồn, hoặc phân vai. Các kiểm thử phần mềm không xác nhận tỉ lệ đạt ngưỡng ngoài thực tế hay độ trễ trên RB3.
