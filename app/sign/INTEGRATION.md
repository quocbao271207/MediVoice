# Tích hợp Kí hiệu v2.1.1

> Ghi chú 20/12/2026: phần dưới mô tả lần ghép ban đầu, khi bản web còn bộ ASL. Bản web hiện chỉ có VSL (131 nhãn), có video người thật trong Tập kí và chế độ Chữ → Kí. Xem README ở thư mục gốc cho trạng thái hiện tại.

## Phần cần nối ở bước build

- Giữ nguyên `src/sign/engine.ts` và **giữ toàn bộ `src/sign/neural.ts` của release**. Bỏ cả đổi BASE sang `/hands` và đoạn cắt neural thành type. Tôi dùng `NeuralRecognizer.fromSession` với loader riêng trong `app/sign/models.ts`, không overlay neural.ts. Cài `onnxruntime-web` khớp runtime WASM.
- Bỏ thay chuỗi đếm ngón trong App. Trong Settings nên đổi “Chưa có trên máy” thành “Cần chọn tệp mô hình ở mục Kí hiệu” và “Có trên máy” thành “Sẵn sàng tải”.
- Gốc tài nguyên tĩnh cùng origin là `/api/sign/assets/` như bản cài. Cần `hand_landmarker.task`, `pose_landmarker_lite.task`, `wasm/vision_wasm_internal.{js,wasm}` và `ort/` chứa cặp .mjs/.wasm cho `onnxruntime-web/wasm` một luồng. Giữ bản vá ngăn telemetry MediaPipe. Không precache các mô hình.
- Luôn cung cấp hai JSON nhỏ `model/vsl_basic.json`, `model/asl_basic.json` từ release, kể cả khi không phát hành trọng số. **Khi không cấp ONNX, thêm trường `available: false` vào JSON tương ứng**. Nếu cấp trọng số, giữ JSON gốc và đặt `model/vsl_basic.onnx`, `model/asl_basic.onnx` cùng thư mục, chấp nhận query `?v=<sha>`. Loader của tôi kiểm tra SHA-256, số nhãn 131/157 và cho chọn tệp .onnx của bản cài ngay trên máy khi không có weight công khai. Không cần loader thêm.
- Không cần trang hướng dẫn. Tập kí và Chữ → Kí phát video VSL tĩnh trong `/ki-hieu-vsl/` (178 đoạn, công cụ build kiểm tra theo `tools/sign-videos.json`). Danh mục video nằm trong `app/sign/data` và được đóng gói cùng mã. Các API trạng thái, mẫu và micro của Chữ → Kí (`/api/sign/listen`, `/api/sign/listen/stop`) do `signRequest` xử lý trong tab. Giữ `booth-reset` và các hàm translate, speak trong `/engine.js` theo kiểu khai báo hiện tại. Nút Đọc gọi thẳng `speak(text, lang)`: máy có giọng đúng ngôn ngữ thì đọc bằng giọng máy, không có thì `/engine.js` phát đoạn thu sẵn trong `/assets/sign-vi.mp3` hoặc `sign-en.mp3` (bảng câu ở `sign-speech.json`, tạo bằng `tools/build_sign_speech.py`).

Tệp JSON chỉ chứa thông tin nhãn và cấu hình. Camera, mô hình nhận dạng và WASM chỉ khởi động khi khách bấm. Không đưa dữ liệu camera, âm thanh, mẫu cá nhân hay trọng số do khách chọn lên máy chủ.

## Kiểm thử tích hợp

Tập kí dùng trực tiếp `SignPractice.tsx` của release, với hướng dẫn chữ và video mẫu của 131 nhãn VSL. Trang `huong-dan-ki-hieu.html` có khung xương của bản cài không được đưa lên web.

Sau bước ghép, chạy các lệnh sau từ thư mục gốc nhánh web QR với Node 24. Bài kiểm tra chạy mô hình đi kèm trên chuyển động mô phỏng, đối chiếu danh mục Chữ → Kí với tệp video, và không gọi mạng.

```sh
npx --no-install tsc --noEmit -p .stage
node --test .stage/src/sign/booth.test.mjs .stage/src/sign/reverse.test.mjs .stage/src/sign/speech.test.mjs
```

Đã thử bản ghép trên Chrome với camera giả, chính sách CSP của quầy và URL tĩnh. Đã kiểm tra chuyển ASL/VSL, nạp đủ hai mạng, hands + pose, không tải trước trọng số, nạp tệp cá nhân khi `available: false`, từ chối tệp sai bộ, gửi và xóa câu, mở hướng dẫn cục bộ. Chế độ giao tiếp chỉ lấy đầu vào từ camera và cho sửa từng kí hiệu trước khi dịch.

Trên 20 mẫu tọa độ được chọn cho lần ghép này, nhãn đứng đầu khớp 9/10 mẫu VSL và 10/10 mẫu ASL. Mẫu “Năm” được đọc thành số “5”. Các mẫu này chỉ kiểm tra đường chạy, không dùng làm số đo độ chính xác ngoài thực tế.
