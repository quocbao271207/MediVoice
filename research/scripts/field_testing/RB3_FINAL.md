# MediVoice Edge | Chạy thử trên RB3 Gen 2

**Chép nguyên thư mục MediVoice_RB3_Final lên USB.** Có 6 tệp gồm `start.py`, `SHA256SUMS`, `DOC_TRUOC.md`, `base1.tar`, `base2.tar` và `extra.tar`. Giữ nguyên cả ba tệp tar. Bộ cài nội bộ của nhóm dùng cho nghiên cứu và diễn tập.

## Lần đầu trên bo

Dùng tài khoản thường trên Ubuntu 24.04 ARM64, có Python 3, Bash, ít nhất 12 GiB trống trong ổ Linux và không mở ứng dụng MediVoice khác. Mở terminal tại thư mục này trên USB và chạy

```bash
python3 start.py --piper
```

Chương trình kiểm SHA-256 trước khi giải nén. Nếu chưa có `~/medivoice`, chương trình tạo thư mục mới ở đó và cài Python 3.12 cùng các thư viện ngoại tuyến. Nếu đã có bản cài với `.venv/bin/python`, chương trình dùng lại mô hình và môi trường cũ. Để tạo bản riêng bên cạnh một thư mục khác hoặc một lần cài bị gián đoạn, thêm `--base "$HOME/medivoice-final"` vào **tất cả** lệnh. Chọn tên mới nếu đã có thư mục này.

Chế độ mặc định thử CPU, NPU và GPU trên hai tác vụ độc lập, rồi chạy 4 WAV Việt ↔ Anh qua nhận dạng, dịch, kiểm tra và tạo giọng. `--piper` ưu tiên giọng Việt nhẹ trong phiên này. Không bật micro hay phát loa trong phần đo. Chờ dòng in vị trí `report.md`. Nếu dùng cáp USB để mở giao diện, thiết lập kết nối SSH của bo trước.

## Mở giao diện

Trên bo, đứng tại thư mục bộ cài và chạy

```bash
python3 start.py --mode web --piper
```

Trên laptop dùng bí danh SSH đã cài cho bo. Nếu chưa đặt bí danh `rb3`, thay bằng tài khoản và địa chỉ thực của bo.

```powershell
ssh -N -L 8770:127.0.0.1:8765 rb3
```

Mở [MediVoice](http://127.0.0.1:8770) hoặc [màn hình ký hiệu](http://127.0.0.1:8770/#/ki-hieu). Mic và loa dịch giọng nói dùng thiết bị của bo. Màn hình ký hiệu dùng camera, MediaPipe và ONNX Runtime Web trong **trình duyệt đang mở trang**. Nếu mở trên laptop, laptop xử lý phần hình ảnh. Hai bộ từ VSL và ASL phục vụ nhận dạng ký hiệu rời. Để người ký xem, sửa và xác nhận trước khi đọc. Không dùng bản thử để ra quyết định điều trị.

Tắt phiên web bằng Ctrl+C trước khi chạy lượt đo khác. Mỗi lượt có thư mục riêng. Khi cần kiểm tra trực tiếp mic và loa, đứng ở thư mục nền và chạy `.venv/bin/python board/shims/sounddevice.py --selftest`. Thao tác này thu và phát lại âm thanh.

## Đo theo mục tiêu

| Lệnh tại thư mục bộ cài | Kết quả |
|---|---|
| `python3 start.py --mode all --runs 100` | Chạy lần lượt bộ thử tải, 4 WAV Việt ↔ Anh, 8 WAV Việt ↔ Trung và Việt ↔ Hàn, rồi so giọng Việt. |
| `python3 start.py --mode all --runs 100 --samples 100` | Phiên dài với 100 WAV mỗi chiều, tổng 600 WAV. Tổng hợp p50 và p95 tới khối âm đầu. Chạy sau phiên ngắn. |
| `python3 start.py --mode probe --runs 100` | So tuần tự và đồng thời cho CPU/CPU, HTP/CPU, CPU/GPU, HTP/GPU với cùng đầu vào. |
| `python3 start.py --mode smoke` | Chỉ 4 WAV Việt ↔ Anh với VieNeu nếu có. Thêm `--piper` để so sánh cùng mẫu. |
| `python3 start.py --mode pairs` | Thử tiếng Trung rồi tiếng Hàn, lần lượt để tiết kiệm RAM. |
| `python3 start.py --mode voices` | 12 câu × 2 lần mỗi giọng. So thời gian ra âm đầu và tổng hợp cả câu. |
| `python3 start.py --mode verify` | Kiểm tra tệp và mã băm ngay trên laptop hoặc bo. |
| `python3 start.py --mode web --piper --en-high` | Giọng Anh nữ mặc định là cori-medium (chọn ngày 14/12 sau khi nghe so, cùng người đọc; trên bo âm đầu mất 296 ms thay vì 1.777 ms). Thêm `--en-high` để dùng lại cori-high. Bản cài thiếu `models/tts/en_GB-cori-medium.onnx` sẽ tự giữ cori-high. |

## Đọc kết quả

- Mỗi lần chạy tạo `rb3-<ngày>-<giờ>-<mã>/` cạnh thư mục nền. Xem `report.md` và `report.json`, sau đó xem `probe.json`, `smoke/smoke/*/summary.md`, `pairs/pairs/vi-*/summary.json` hoặc `voices/voices.json`. Chỉ chép báo cáo cần dùng. Thư mục phiên có liên kết tới mô hình và có thể chứa nội dung thử nghiệm.
- Mã 0 nghĩa là các bước yêu cầu hoàn thành. Mã 2 báo có bước không hoàn thành hoặc chỉ chạy được một phần. Xem mã riêng trong báo cáo. Mã 1 báo lỗi cài đặt hoặc thực thi. Nếu thiếu dung lượng hoặc sai SHA-256, sửa nguyên nhân trước khi chạy lại.
- QNN chạy trong môi trường riêng. Khi gặp lỗi, xem `setup_qnn.log`, `probe.log` và `qnn_failures`. Đối chiếu glibc ≥ 2.34, FastRPC, firmware hỗ trợ HTP V68 và trình điều khiển Adreno/OpenCL. Bản dịch giọng nói vẫn có thể chạy bằng `--mode web --piper` trên CPU.
- Bảng thử tải dùng encoder Marian W8A8 với đầu vào cố định và bốn mẫu đặc trưng VSL. Không lấy thời gian này làm độ trễ phiên dịch. Đánh giá cả p95 riêng VSL và p95 chung. Dùng dấu thời gian thiết bị để xác minh hoạt động song song. Giữ VinAI trong ứng dụng Việt ↔ Anh cho tới khi kiểm tra chất lượng bản thay thế.
