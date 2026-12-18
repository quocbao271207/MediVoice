# HDMI và loa trên RB3 Gen 2 · v2.1.3

Dùng bộ cài với tài khoản thường và ảnh Ubuntu 24.04 ARM64 của bo. Kiosk cần
Weston, GTK 3, WebKitGTK 4.1, PyGObject, PipeWire, pactl và BlueZ trên bo.
Kiosk dùng cổng HDMI, tài khoản đang chạy Weston và socket Wayland mặc định.
Cổng USB-C không thay thế được HDMI trên cấu hình đã thử.

Sau khi chạy thử ứng dụng thành công, đóng phiên thử. Nếu dịch vụ cũ đang
chạy, kết thúc phiên dịch và lưu công việc trước khi dừng. Ghi lại trạng thái
ban đầu để có thể khôi phục đúng trạng thái tự khởi động.

    systemctl --user is-enabled medivoice-web medivoice-hdmi mv-bt-reconnect
    systemctl --user is-active medivoice-web medivoice-hdmi mv-bt-reconnect
    python3 setup_display.py --apply

Chạy từ thư mục có start.py. Lệnh --apply dùng ~/medivoice, kiểm tra gói,
cài ứng dụng nếu cần và sao lưu tệp sắp thay trong ~/mv-backup-… trước khi
ghi. Các phiên chạy cũ, mô hình và thiết lập loa ưu tiên được giữ nguyên.
Không đổi độ lớn âm thanh hệ thống khi cài. Chưa tự khởi động dịch vụ.

    systemctl --user daemon-reload
    systemctl --user show medivoice-web -p ExecStart
    systemctl --user enable medivoice-web medivoice-hdmi
    systemctl --user restart medivoice-web medivoice-hdmi

Xác nhận ExecStart trỏ tới thư mục medivoice-extra-…-v2.1.3-… vừa cài.
Nếu còn cấu hình riêng của bo làm đổi đường dẫn, dừng trước khi bật dịch vụ
và xem systemctl --user cat medivoice-web. Màn MPI7002 chuyển sang dọc
720 × 1280 khi Weston khởi động lại. Dùng nút logo để mở Cài đặt trên màn nhỏ.

Trong Cài đặt → Bluetooth, ghép loa A2DP không cần mã PIN. Kiểm tra tên thiết bị
tại Cài đặt → Đọc bản dịch → Âm lượng loa. Muốn tự nối lại, lưu địa chỉ
Bluetooth của loa đã ghép vào một dòng trong ~/mv_display/preferred-speaker.
Không chép tệp riêng này vào bộ cài. Nếu đã có địa chỉ đúng, giữ nguyên.

    systemctl --user enable mv-bt-reconnect
    systemctl --user restart mv-bt-reconnect
    systemctl --user status mv-bt-reconnect

Sau khi mất kết nối, dịch vụ chờ 10 giây giữa các lần thử. Tự ngắt hoặc chọn loa
khác tạm dừng tự nối. Sau khi thêm hay đổi địa chỉ, khởi động lại dịch vụ này.

## Khôi phục

Dừng các phiên đang dùng, tắt tự chạy của dịch vụ vừa thêm nếu trước đó chưa bật.
Dùng đường dẫn sao lưu mà --apply đã in và đúng bộ cài này. Thao tác khôi phục
thay các tệp cấu hình liên quan bằng bản cũ, nên giữ lại chỉnh sửa mới nếu có.

    systemctl --user stop medivoice-web medivoice-hdmi mv-bt-reconnect
    python3 setup_display.py --restore "$HOME/mv-backup-THAY_BANG_MA_DA_IN"
    systemctl --user daemon-reload

Bật lại đúng những dịch vụ đã hoạt động trước lần cập nhật. Nếu không dùng
kiosk, đóng phiên mới và dùng lại start.py trong bộ cũ với cùng thư mục nền.
