# OneVoice · Nghiên cứu và các công cụ bổ sung

Xem [hướng dẫn ứng dụng](../README.md) để cài MediVoice và khôi phục mô hình. Thư mục này chứa mã phân đoạn người nói thử nghiệm R4, mã nghiên cứu nhận giọng, dịch và tổng hợp tiếng, công cụ đánh giá, giao diện nghiên cứu và [trang quầy](https://github.com/quocbao271207/MediVoice/tree/codex/web-qr). Cấu hình và chương trình huấn luyện có thể cần thêm dữ liệu riêng. Không có kho WAV, nhãn gốc, bản ghi của người dùng hoặc dữ liệu huấn luyện trong thư mục này.

## Chạy thử R4 2B trên Windows

Mở PowerShell trong `research`. Sau khi khôi phục mô hình, kiểm tra bốn tệp trong `models/speaker_r4` gồm `segmentation-3.0.onnx`, `turns.npz`, `short_overlap.npz` và `overlap_scan.npz`. Xem [nguồn gốc và giấy phép](models/speaker_r4/README.md).

```powershell
py -3.12 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-r4.txt
$tests = (Get-ChildItem tests\test_r4*.py).FullName
& $py -m pytest -q @tests tests\test_score_speaker_r4.py
& $py -c "from src.speaker_r4.candidate import CandidateDetector; import numpy as np; print(CandidateDetector().detect(np.zeros(16000,dtype='f'),16000))"
```

Ví dụ cuối gửi một giây im lặng vào bộ phát hiện. Danh sách rỗng nghĩa là không phát hiện biến cố. Chạy ví dụ sau với một tệp WAV mono 16 kHz của bạn để xem các mốc thời gian.

```python
import soundfile as sf
from src.speaker_r4.candidate import CandidateDetector

samples, rate = sf.read("sample.wav", dtype="float32")
print(CandidateDetector().detect(samples, rate))
```

[Báo cáo vòng 2](docs/research/SPEAKER_R4_V2.md) tổng hợp kết quả trên âm thanh mô phỏng. R4 mặc định tắt. Việc các kiểm thử phần mềm chạy thành công không xác nhận các mục tiêu về độ chính xác, độ trễ RB3 hoặc an toàn khi phát âm. Các lệnh trong báo cáo dùng kho kiểm định riêng, không bắt buộc để thử ví dụ trên.

## Các công cụ khác

- [Dựng web quầy](https://github.com/quocbao271207/MediVoice/tree/codex/web-qr) trên nhánh `codex/web-qr` bằng Node.js 24. Bản dựng sẵn có thể mở bằng máy chủ tĩnh.
- `scripts/record_usb` dành cho người dựng bộ quay trên Windows khi đã có môi trường đóng gói.
- [Đóng gói RB3 v2.1.3](scripts/release_213/README.md) cần ba tệp nền của bộ cài ngoại tuyến.
- `scripts/release_211` ghi lại cách dựng gói cập nhật cũ cho USB. Bản này cần bộ nền riêng và xác minh thiết bị. Không dùng để cài ứng dụng hiện tại.
- `scripts/field_testing` chứa chương trình kiểm thử trên bo mạch. Chỉ chạy với thiết bị và phiên thử được phép sử dụng.
- `requirements-local.txt` cùng các danh sách phụ thuộc GPU và AI Hub dành cho từng môi trường thí nghiệm. Xem [sổ nguồn dữ liệu](DATA_LICENSES.md) trước khi dùng bộ dữ liệu bên ngoài.
