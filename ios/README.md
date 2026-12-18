**MediVoice Edge v2.1.3 · dự án iOS**

Mở Kí hiệu → Chữ → Kí. Chọn VSL để gõ hoặc nói tiếng Việt.
Kiểm tra nội dung và thứ tự phát. Thử phát lại, chỉnh tốc độ, bật Gương hoặc Lặp.
Kho quay và danh sách nhận diện tách riêng. Camera giữ 131 kí hiệu VSL và 157 kí hiệu ASL.
Chiều chữ → kí hiệu có 178 video VSL người thật và 356 ảnh, gồm 47 mục mới. Mỗi mục phát một video, không có nhãn biến thể theo lượt quay. ASL chưa có video. Bộ quay bổ sung chạy riêng trên Windows.

Cần Mac và Xcode để dựng, ký và thử trên thiết bị. Quyền micro, camera, tốc độ và đường nghe tiếng Việt cục bộ chưa được xác minh trên iPhone.

# MediVoice cho iPhone và iPad · Bộ dựng ngoại tuyến

Bộ này dành cho iPhone và iPad dùng chip ARM64 và iOS hoặc iPadOS 17 trở lên. Dự án có sẵn mã nguồn, ba thư viện cho thiết bị thật, giao diện, nhận diện ký hiệu, video mẫu và mô hình giọng nói, dịch. Thư mục models được đóng gói cùng ứng dụng khi Xcode dựng bản cài. Không cần chép mô hình riêng qua Finder.

## Trước khi chuyển sang Mac

Máy Mac phải có Xcode cùng SDK iOS phù hợp. Để cài lên máy thật khi ngắt mạng, cần chuẩn bị sẵn chứng chỉ ký cùng khóa riêng và hồ sơ cấp phép phù hợp với ứng dụng và thiết bị. Nếu cần đăng ký thiết bị hoặc xin hồ sơ mới, hãy làm khi còn có mạng. USB không chứa khóa ký cá nhân hay tệp IPA đã ký.

## Cách dựng và cài

1. Tại gốc kho, chạy `python3 scripts/restore.py ios` để khôi phục mô hình và thư viện video. Chạy `python3 scripts/restore.py ios --check` để kiểm tra SHA-256. Sau đó chép cả thư mục `ios` vào ổ trong của máy Mac và mở Terminal tại thư mục vừa chép.
2. Chạy `bash setup_mac.sh --check` để kiểm tra dữ liệu. Chạy `bash setup_mac.sh --build` nếu muốn thử biên dịch trước khi ký.
3. Mở `MediVoiceEdge.xcodeproj`. Chọn target MediVoiceEdge, mục Signing & Capabilities. Chọn Team, mã ứng dụng và hồ sơ cấp phép đã chuẩn bị. Dùng cấu hình ký thủ công nếu làm việc ngoại tuyến. Hồ sơ cần hỗ trợ các quyền của ứng dụng, trong đó có Increased Memory Limit.
4. Cắm iPhone hoặc iPad đã chuẩn bị cho phát triển, chọn thiết bị và chạy scheme MediVoiceEdge. Cho phép camera và micro khi sử dụng. Vào Kí hiệu → Tập kí để kiểm tra hình mẫu.
5. Muốn xuất IPA cho thiết bị đã đăng ký, dùng Product → Archive và chọn phương thức phân phối tương ứng với hồ sơ của bạn.

Bản này dành cho thiết bị thật. Môi trường đóng gói chạy Windows nên chưa thể biên dịch và ký bằng Xcode. Dự án không cần tải Swift Package, XcodeGen hay CMake trong quá trình dựng thông thường.

## Phiên bản thư viện

- [sherpa-onnx v2.0.1](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.1/Package.swift) cùng Swift wrapper tương ứng.
- [ONNX Runtime cho iOS v1.28.2](https://github.com/csukuangfj/onnxruntime-libs/releases/tag/v1.28.2).
- [llama.cpp b13171](https://github.com/ggml-org/llama.cpp/releases/tag/b13171).
- [Hướng dẫn Apple về phân phối cho thiết bị phát triển](https://developer.apple.com/documentation/xcode/distributing-apps-to-your-development-devices).
