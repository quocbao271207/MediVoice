# MediVoice · Giao diện quay kí hiệu trên USB

Đây là mã dựng giao diện riêng cho máy chủ cục bộ đi kèm. Bản đã dựng chỉ có màn Quay, không cần chạy Vite trên máy người quay.

## Dựng lại

Giữ cùng thư mục bốn tệp nguồn `build.mjs`, `entry-head.tsx`, `index.html` và `portable.css`. Dùng Node.js 24 và các gói đã cài theo khóa pnpm của dự án web MediVoice. Phải có sẵn tệp `web/dist-quay/huong-dan-quay.json` và video mẫu `web/dist-quay/ki-hieu-vsl`.

Trong thư mục này, chạy `node build.mjs`. Trình dựng tự tìm thư mục web trong dự án hoặc dự án kế bên. Nếu bố trí khác, truyền đường dẫn tới thư mục web tương đối với nơi chạy lệnh, ví dụ `node build.mjs ../../web`.

Tệp `entry.tsx`, `camera.ts` và `ui.tsx` được sinh lại từ mã nguồn hiện tại. Trình dựng thay nội dung thư mục `dist` bên cạnh script. Chỉ chép thư mục `dist` này làm trang tĩnh của máy chủ quay. Không đặt bản ghi người dùng vào `dist`.

## Kiểm tra

Truy cập bằng HTTP ở địa chỉ loopback của máy chủ. Khi chưa có lần quay, bộ lọc Cần quay có 909 mục VSL và 392 mục ASL. Kiểm tra đủ 178 video mẫu VSL, hai ảnh mỗi mục, hướng dẫn từng bước, quyền camera, xác nhận đồng ý, phím Space, xem lại và khả năng đọc lại tiến độ sau khi tải lại trang. Kết quả quay ra video, JSON và CSV trên máy chủ cục bộ.

Trang dùng các đường dẫn `/api/sign/recordings` cho bản ghi và `/api/sign/assets` cho mô hình. Ứng dụng không gọi máy chủ dịch, không dùng tài khoản trực tuyến.
