# MediVoice Edge 2.1.2 · Tài nguyên chạy ứng dụng

Từ thư mục gốc, chạy `01_CAI_MEDIVOICE.bat` để cài Windows. Trên máy có Python 3.11 trở lên, `python scripts/restore.py models` chỉ khôi phục mô hình. Xem [hướng dẫn theo nền tảng](../README.md) trước khi tải.

| Thư mục | Chức năng |
| --- | --- |
| `asr` | Nhận diện tiếng nói, ngôn ngữ và đoạn có tiếng nói |
| `mt` | Dịch Việt ↔ Anh, Trung và Hàn |
| `tts` | Tổng hợp tiếng nói |
| `health` | Đọc chữ từ ảnh thiết bị |
| `sign` | Trọng số và nhãn của 131 kí hiệu VSL, 157 kí hiệu ASL |
| `mediapipe`, `ort` | Xác định điểm mốc và chạy suy luận trên trình duyệt |

Các thư mục `sign`, `mediapipe`, `ort` có sẵn trong Git. Trọng số R4 nằm ở [research/models/speaker_r4](../research/models/speaker_r4). Video người thật và ảnh VSL đã được duyệt nằm ở [web/public/ki-hieu-vsl](../web/public/ki-hieu-vsl).

[Danh mục khôi phục](../release/manifest.json) liệt kê từng đường dẫn, kích thước và mã SHA-256. Tệp đưa vào gói phát hành được ghép theo thứ tự ghi trong danh mục. Các tệp dùng chung giữa nhiều nền tảng dùng cùng một mã băm để tránh tải trùng.

Xem [thông báo bên thứ ba](../THIRD_PARTY_NOTICES.md), giấy phép đi kèm từng thư mục và [mô hình nghiên cứu](../research/README_MODELS.md).
