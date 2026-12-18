# Đo MediVoice bằng Android thật

Đặt MEDIVOICE_ADB nếu adb chưa có trong PATH. Kết quả chỉ ghi vào tmp/android-live-qa.

Chạy từ thư mục `research` bằng Node 24 trong PowerShell. Lệnh đầu chỉ kiểm tra kết nối và câu thử. Lệnh thứ hai chạy phép đo.

~~~powershell
node .\booth-web\tools\android\run.mjs
node .\booth-web\tools\android\run.mjs --run
~~~

Dùng một thiết bị Android thật đã cho phép ADB. Giữ màn hình mở và Chrome ở tiền cảnh khi đo web. Script loại các dấu hiệu giả lập phổ biến. Cần xác nhận đang dùng phần cứng thật trước khi công bố kết quả.

- Web mở https://medivoice-edge.vercel.app/app/?lang=vi bằng Chrome rồi chuyển đến #/ki-hieu. Chỉ xác nhận hộp tải AI Việt–Anh và Anh–Việt của trang. Lần đầu cần mạng, khoảng 45,5 MB cho hai chiều dịch và thêm khoảng 53 MB cho hai bộ kí hiệu. Trình duyệt có thể lưu đệm mô hình và ghi nhớ ngôn ngữ giao diện.
- APK chỉ chạy khi gói vn.medivoice.edge khớp SHA-256 bản 2.1.1 build 2 gốc hoặc bản Sign, có sẵn mô hình và quyền micro để tránh hộp hỏi lúc khởi động. Phần dịch cần phiên Việt–Anh trống. APK giữ 12 lượt thử trong lịch sử RAM và có thể đọc câu thử ra loa theo cài đặt có sẵn. Script không bật micro, không đổi cài đặt phát âm và không xóa lịch sử.
- Camera cần quyền sẵn có. Chỉ bật trong Giao tiếp, không thu âm, không ghi hình, không xuất chữ nhận dạng hoặc tọa độ. Script thử bộ đang chọn trước rồi đổi bộ và khôi phục lựa chọn. Hai bộ có thể dùng chung phần nhận diện tay và tư thế.
- Không cài ứng dụng, đặt lại dữ liệu, đổi quyền hay ghép thiết bị. Chỉ dùng cổng chuyển tiếp tạm đến socket Chrome và WebView qua ADB, gỡ cổng đã tạo khi kết thúc bình thường. Không quét mạng.

## Đọc kết quả

Mã thoát 2 nghĩa là chưa chọn được thiết bị. Mã 3 nghĩa là thiếu ít nhất một phép đo. Kiểm tra từng trường error trong timings-*.json. Chỉ công bố lượt đầy đủ và ghi rõ điều kiện bộ nhớ đệm.

- Mỗi chiều có một câu đầu và năm câu khác nhau để lấy trung vị. Không lặp câu. Trên web, loadingToReadyMs tính từ khi worker báo loading đến khi mô hình Bergamot sẵn sàng, prepareMs gồm cả xác nhận tải. missingMB là dung lượng còn thiếu do ứng dụng ước tính. Thời gian dịch bao gồm lời gọi engine.translate và worker. Kết quả phải có mode device.
- APK dùng outcome.mt_ms của HY-MT, loại thời gian tổng hợp giọng. launchToReadyUpperMs tính từ lệnh mở đến khi quan sát được READY, gồm khởi tạo ứng dụng, ASR, TTS, MT và thời gian kết nối công cụ. Trường này để trống nếu tiến trình đã chạy. Không suy ra riêng thời gian nạp HY-MT từ số này.
- videoMs và clickToReadyMs tính từ lúc bấm bật camera. modelFromSelectMs và selectToReadyMs tính từ lúc vào màn hình hoặc đổi bộ đến khi thấy mô hình tương ứng và khi có lượt xử lý tay, tư thế đầu tiên. APK nạp ONNX trước khi bấm, web nạp sau khi bật. Đây là thời điểm quan sát, không phải thời gian tải mạng riêng.
- observedPreviewFps đếm callback khung hình, observedProcessingFps đếm thay đổi lastTick trong khoảng sáu giây. Có thể bỏ sót khung khi luồng giao diện bận. Việc đọc bộ đếm phụ thuộc phiên bản giao diện React. Kiểm tra trackEnded sau từng lần tắt. Bài này không chấm đúng sai động tác hoặc chất lượng dịch.
