# Bộ cài ngoại tuyến MediVoice Edge 2.1.3 cho RB3 Gen 2

Dùng Git và Python 3.11 trở lên trên máy dựng. Mở thư mục gốc của bản sao sạch MediVoice 2.1.3. Công cụ lấy mã và giao diện từ `src`, `configs`, `web/dist`, video bổ sung từ `web/public/ki-hieu-vsl` và dịch vụ từ `board/display`.

Chuẩn bị thư mục `rb3-base` chứa `base1.tar`, `base2.tar` và `extra.tar` từ bộ RB3 đã bàn giao ở v2.1.2 hoặc v2.1.3. Ba tệp này chứa môi trường, mô hình, mã chạy trên bo và 131 video gốc. Chúng được cấp riêng. Công cụ kiểm tra SHA-256 trước khi dựng. Thư mục đầu ra phải mới và ổ đích cần khoảng 7 GB trống.

```sh
python3 research/scripts/release_213/build.py rb3-base --check
python3 research/scripts/release_213/build.py rb3-base --output MediVoice_RB3_Final
python3 MediVoice_RB3_Final/start.py --mode verify
```

Lệnh `--check` dựng và đọc lại gói cập nhật trong RAM. Lệnh `--output` chép các gói nền, thêm 47 video VSL kèm 94 ảnh, tạo `release.tar.gz` và tính `SHA256SUMS`. Bản dựng dùng mã nguồn công khai hiện có, nên mã băm của gói cập nhật có thể khác bản USB đã bàn giao.

Chép cả thư mục đầu ra lên bo. Xem [hướng dẫn chạy](DOC_TRUOC.md) và [thiết lập HDMI, loa](display/README.md). Chạy `start.py` từ bộ cài đã dựng để có đầy đủ các tệp.
