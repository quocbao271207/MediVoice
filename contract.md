# Giao diện MediVoice v2.1.1 tại /app/

> Ghi chú 20/12/2026: tài liệu này mô tả lần ghép ban đầu. Bản web hiện chỉ có cặp Việt ⇄ Anh (không còn `vi-zh`, `vi-ko`), kho chọn nhanh 120 câu Việt–Anh, mô hình dịch tự tải khi mở mục Dịch, và gói nhận giọng Vosk tải ở lần bấm micro đầu tiên mà không có bước xác nhận riêng. Có bộ so chữ số, liều, phủ định (`app/safetyGuard.ts`), đây không phải kiểm tra lâm sàng. Xem README cho trạng thái hiện tại.

Khi build, chép `app/` đè lên bản staging của `web/src/` và để Vite chuyển import `./engine.js` trong `runtime.ts` sang `/engine.js`. Cần khai báo kiểu cho engine, gồm `getPairs(lang)` và `translate(text, from, to)`, và cung cấp `extras.ts` bên cạnh `api.ts`. Không cần backend.

Runtime xử lý `/api/system`, `/api/system/reverify`, `/api/settings`. Extras xử lý `/api/summary` và `/api/summary/qr`. Import `readSession` từ `./runtime`, gọi `const { snap, history } = readSession()` bên trong hàm xử lý. Đăng ký `window.addEventListener("booth-reset", ...)` để xóa dữ liệu phụ cùng phiên chính.

## Phân luồng

Ba hàm `get`, `post`, `postBytes` giữ chữ ký gốc. Chúng chạy trong tab hiện tại. Các đường dẫn ngoài bảng dưới chuyển nguyên chuỗi (kể cả query) và body gốc (có thể là `undefined`, `Blob` hoặc `ArrayBuffer`) vào `await extraRequest(path, body)`. Trả `undefined` khi không hỗ trợ để nhận `ApiError(404)`. Không gọi ngược cùng đường dẫn qua `api.ts`.

| Đường dẫn do runtime xử lý | Dữ liệu |
| --- | --- |
| /api/state, /api/history | Snapshot, hoặc `{ items: Turn[] }` theo thứ tự cũ đến mới |
| /api/translate/text | `{ text: string }`, tối đa 500 ký tự |
| /api/translate/pair, /api/translate/direction | `{ pair: "vi-en" }`, `"vi-zh"`, `"vi-ko"`. Chiều theo dạng `{ direction: "vi_to_en" }` hoặc `{}` để đảo chiều |
| /api/translate/record | `{ action: "start" }`, `"toggle"` hoặc `"stop"`. Dừng thủ công hủy phần đang thu |
| /api/translate/confirm, /api/translate/replay, /api/translate/stop_audio, /api/translate/cancel | Phát thủ công, phát lại lượt hiện tại hoặc `{ request_id }`, dừng, hủy |
| /api/conversation/start, /api/conversation/stop | Nghe từng câu liên tiếp theo ngôn ngữ nguồn đang chọn. Dừng trước khi đổi chiều |
| /api/session/reset | Dừng âm thanh, xóa nội dung dịch, lịch sử và phiên hội thoại trong RAM |
| /api/settings, /api/system, /api/system/reverify | Cài đặt chung, thông tin trình duyệt và kiểm tra lại hỗ trợ micro |

`runtime.ts` xuất `getSnapshot(): Snapshot`, `getHistory(): Turn[]`, `subscribeRuntime(fn: () => void): () => void`. Dùng các hàm đọc khi xử lý phiếu tóm tắt, lưu câu và các tiện ích khác, không thay đổi đối tượng trả về. `request_id` tăng liên tục qua các lần xóa phiên. Thời điểm phiên tính bằng giây Unix. Trường `engine` của lượt là `phrase` hoặc `device` khi dịch được. Không phát tự động bản dịch chưa kiểm tra. Không có kiểm tra lâm sàng trên web.

## Giới hạn và cách kiểm tra

- `bootstrap.ts` gọi `registerPhrasebook` trước khi React dựng giao diện. Việt–Anh có 120 câu gợi ý, Việt–Trung và Việt–Hàn mỗi cặp có 234 câu. Lọc theo một trong hai ngôn ngữ, kể cả từ khóa tiếng Việt không dấu. Chọn một câu để dịch bằng `translate(text, from, to)`. Khi engine trả `null`, giao diện báo lỗi và không cho phát.
- Micro chỉ dùng khi `canListen` cho phép. Tiếng Việt và tiếng Anh có tùy chọn tải gói với kích thước lấy từ `micPackSize`. Phải xác nhận mới tải. Bấm lần nữa mới thu âm. Tiếng Trung và tiếng Hàn cần thiết bị đã có nhận giọng ngoại tuyến. Hội thoại nghe câu kế tiếp sau khi dịch xong và dừng khi không nhận được tiếng, khi khách hủy hoặc khi ẩn trang.
- `/api/settings` nhận `alert_sound`. Bản thử không cho bật tự phát hoặc chọn giọng không có trong engine. Không có dữ liệu mức âm, độ tin cậy hay thời gian đến âm thanh đầu tiên từ engine. Các ô không có số đo giữ giá trị trống. Thời gian nhận giọng tính cả khoảng chờ người nói.
- Tải lại hoặc rời trang kết thúc phiên. Các tính năng có lời gọi trực tiếp ngoài `api.ts` như Đoạn dài và camera dùng lớp tích hợp riêng. Kết quả và âm thanh không được gửi qua các API này.
