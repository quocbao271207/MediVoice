# MediVoice Edge v2.1.3 · RB3 Gen 2 · Nhận tiếng Việt R3.1

Chép cả thư mục MediVoice_RB3_Final. Giữ base1.tar, base2.tar, extra.tar,
release.tar.gz và tất cả các tệp nhỏ đi kèm. Dùng Python 3 và Bash trên Ubuntu
24.04 ARM64, bằng tài khoản thường. Cài mới cần 12 GiB trống, dùng lại
~/medivoice đã có môi trường Python cần 2 GiB. Không cần tải mô hình qua mạng.

## Cài mới hoặc nâng cấp

Đóng phiên dịch trước khi chạy thử. Nếu bo đang tự mở MediVoice, ghi lại
trạng thái theo display/README.md rồi dừng máy chủ cũ bằng
systemctl --user stop medivoice-web khi đã lưu công việc. Chạy tại thư mục này.

    python3 start.py --mode verify
    python3 start.py --mode install
    python3 start.py --mode web --piper

Bộ cài vẫn dùng được từ USB chỉ đọc. Nếu cần một bản nền khác, thêm
--base "$HOME/medivoice-final" khi cài và chạy. Bản mặc định giữ nguyên
mô hình đã có, tạo riêng thư mục mã ứng dụng v2.1.3 và phiên chạy mới.
Dùng Ctrl+C để dừng. Để quay lại phiên bản trước, mở lại bộ cũ.
Để cấu hình khởi động tự động trên bo có Weston, xem [hướng dẫn HDMI, loa
và cách khôi phục](display/README.md). Trình cài dịch vụ dùng ~/medivoice.


## Kí hiệu

Mở Kí hiệu → Chữ → Kí để nhập tiếng Việt và xem 178 video người thật. ASL chờ bổ sung video. Camera vẫn nhận diện 131 VSL hoặc 157 ASL. Chọn tốc độ và lật hình trong Cài đặt. Quay bổ sung bằng bản Windows riêng.
