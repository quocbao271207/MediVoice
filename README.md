# MediVoice Edge v2.1.1 tại quầy

Trang tĩnh cho khách tham quan. Thư mục `public` chứa toàn bộ nội dung phục vụ khách. Không chạy dịch vụ Python của bản Windows hoặc kết nối RB3. Đây là bản trải nghiệm, không dùng để khám chữa bệnh.

Trong **Dịch → Hội thoại**, dùng một ô **Cặp dịch** để chọn cả ngôn ngữ và chiều dịch. Sáu lựa chọn nối tiếng Việt với tiếng Anh, Trung hoặc Hàn. Khi micro đang nghe, bấm **Dừng** trước khi đổi. Trong **Kí hiệu**, chỉ có camera VSL/ASL cùng bản dịch. Khung bác sĩ, ô nhập lời đáp và nút thuốc đã được bỏ.

- QR hiện có trỏ tới [trang quầy](https://medivoice-edge.vercel.app/). Khách chọn [phim FINAL v2 dài 2 phút](https://medivoice-edge.vercel.app/#demo) hoặc [dùng thử v2.1.1](https://medivoice-edge.vercel.app/app/). Đường dẫn cũ `/#try` chuyển sang ứng dụng. Trang đầu không tải trước phim hay mô hình.
- Khi mở ứng dụng, trình duyệt tải giao diện gốc v2.1.1 và lưu đệm tài nguyên tĩnh để mở lại khi mất mạng. Kho chọn nhanh có 120 câu Việt–Anh, 234 câu Việt–Trung và 234 câu Việt–Hàn theo cả hai chiều.
- Với câu tự do tối đa 500 ký tự, chọn chiều dịch và bấm **Tải AI** hoặc gõ câu rồi bấm **Dịch**. Web có thể dùng Translator tích hợp nếu máy đã có cặp ngôn ngữ. Khi cần, trình duyệt hỏi tải mô hình [Mozilla Firefox Translations](https://github.com/mozilla/translations) và dịch ngay tại máy bằng Bergamot WebAssembly. Không gọi dịch vụ dịch từ xa. Việt–Anh dịch trực tiếp. Việt–Trung và Việt–Hàn dịch qua tiếng Anh, có thể sai nghĩa. Chỉ mở một worker mỗi lần để hạn chế RAM.
- Nhận giọng ưu tiên chế độ cục bộ của trình duyệt. Khi không có, khách chủ động tải Vosk theo ngôn ngữ, sau đó nhấn Nói để cấp quyền. Bộ nhận dạng và âm thanh chạy trong trình duyệt. Thiết bị yếu, bộ nhớ thiếu hoặc trình duyệt tích hợp có thể không chạy được mô hình. Khi đó hãy mở bằng Chrome hoặc Safari và dùng kho câu.
- Nút Nghe dùng giọng cục bộ hoặc gói câu đã tổng hợp. Tệp MP3 chứa cả ngôn ngữ để máy chủ không biết khách đã chọn câu nào. Không tự phát bản dịch. Video, gói ngôn ngữ và giọng mẫu có thể cần mạng khi dùng lần đầu.
- Trong **Kí hiệu**, chọn VSL hoặc ASL, sau đó bấm **Bật camera**. Web dùng đúng bộ ONNX của bản cài v2.1.1, 131 nhãn VSL và 157 nhãn ASL, gồm tay và tư thế. Lần đầu cần khoảng 48 MB, bộ thứ hai thêm khoảng 4,6 MB. Cả hai bộ hỗ trợ Giao tiếp và Tập kí. Hướng dẫn chữ đi kèm trên web. Hình minh họa chuyển động có thể mở từ tệp hướng dẫn HTML của bản cài. Không đưa mẫu cá nhân, dữ liệu huấn luyện hay video hướng dẫn người thật lên máy chủ.
- Sức khỏe cho thử nhập số, xem ảnh máy đo và thử ước tính mạch bằng camera. Đọc chỉ số tự động từ ảnh và Bluetooth cần bản cài. Học có 39 bài, 240 từ và 12 hội thoại. Cách chấm điểm và ôn tập được rút gọn.
- Bấm **Phiên mới** tại mục Dịch để xóa các lượt, số liệu mẫu và hồ sơ học. Dữ liệu học chỉ ở trong bộ nhớ của thẻ trình duyệt. Mã QR trên phiếu tóm tắt chứa nội dung các câu được chọn, người khác có thể đọc bằng máy quét. Chỉ dùng dữ liệu giả định.
- Không khai báo endpoint dữ liệu người dùng. Máy chủ tĩnh vẫn nhận yêu cầu tải tài nguyên. Không nhập bệnh án hay thông tin nhận dạng cá nhân.

## Cập nhật giao diện Sign

- [QR mở Kí hiệu](../output/pdf/MediVoice-QR-VSL-ASL.png) vào thẳng màn chọn bộ VSL/ASL. Khách chủ động bật camera và cấp quyền. Đổi camera trước hoặc sau trong Giao tiếp và Tập kí. Kết thúc luồng cũ trước khi nhận khung hình từ camera mới. Đổi người hoặc camera sẽ ngắt đoạn kí đang xử lý, bản nháp đã nhận được giữ lại.
- Mục Kí hiệu chỉ dịch từ camera. Sửa nhãn khi cần rồi chọn Dịch. Tra một nhãn Việt–Anh theo bộ hướng dẫn trước khi dùng mô hình dịch câu, giữ tên đánh vần và số. Người dùng tự bấm Đọc sau khi đối chiếu. Các màn dịch thông thường vẫn có mic.
- Trên iPhone, các mục Học được ghim trong khung, nội dung cuộn dọc. Đổi màn không thêm các mục vào lịch sử Safari. Không chặn thao tác Back chủ động trên thanh trình duyệt.
- Xem [quy trình đo Android thật](tools/android/README.md). Kết quả kiểm thử WebKit trên Windows không thay cho số đo của iPhone hay Android.

## Mô hình và giới hạn

| Chiều dịch | Dung lượng lần đầu nếu chưa có tệp nào |
| --- | ---: |
| Việt → Anh | 20 MB |
| Anh → Việt | 32 MB |
| Việt → Trung | 56 MB |
| Trung → Việt | 68 MB |
| Việt → Hàn | 56 MB |
| Hàn → Việt | 67 MB |

Ứng dụng trừ phần đã lưu trên trình duyệt khi báo dung lượng. Bộ nhớ đệm có thể bị trình duyệt thu hồi. Gói dịch dùng bộ nhớ RAM nhiều hơn kích thước tải, nhất là khi dịch qua tiếng Anh. Máy ít RAM có thể không khởi tạo được mô hình. Không tự phát nội dung dịch. Trên web chưa có kiểm tra lâm sàng về thuốc, liều hoặc phủ định.

Bản này dùng cho trải nghiệm nghiên cứu phi thương mại tại quầy. Khách có thể tải trọng số suy luận như các tài nguyên tĩnh khác. Ghi công và nguồn của các bộ dữ liệu nằm trong `public/assets/sign-notices.txt`, giấy phép mã chạy trong `public/third-party.txt`. Cần kiểm tra quyền dùng riêng trước khi triển khai thương mại.

### Đối chiếu kí hiệu ngày 17/12/2026

Mỗi nhãn có dữ liệu kiểm thử lấy một mẫu tọa độ tay và tư thế. Dùng cùng mẫu cho ONNX Runtime trên CPU và ứng dụng web trong Chrome, so nhãn có điểm cao nhất sau khi ghép các lượt cắt của bộ nhận diện v2.1.1.

| Bộ | Số nhãn trên web | Mẫu kiểm thử | Cùng dự đoán với bản cài | Đúng nhãn gốc |
| --- | ---: | ---: | ---: | ---: |
| VSL | 131 | 128 | 128 | 119 |
| ASL | 157 | 157 | 157 | 145 |

Ba nhãn VSL chưa có mẫu kiểm thử là Khó chịu, Sợ hãi và Thoải mái. Có trường hợp nhận “Năm” thành số 5 ở cả hai bản. Phép thử kiểm tra tính nhất quán của bộ nhận diện trên tọa độ có sẵn. Nó chưa đo khả năng tách động tác trong video trực tiếp, tốc độ trên điện thoại hay độ chính xác cho người kí mới. Tệp mẫu được giữ ngoài trang web và xóa khỏi thư mục tạm sau khi kiểm tra.

## Kiểm tra và phát hành

Chạy trong thư mục này bằng Node 24 và npm. Thư mục `base-2.1.1` chứa các tệp nguồn mà bản quầy dùng từ ứng dụng 2.1.1. Trước khi dựng, khôi phục `models/sign`, `models/mediapipe` và `models/ort` tại gốc kho theo hướng dẫn ứng dụng. Python 3.12 tải phim, ảnh bìa, âm thanh tổng hợp và hai gói Vosk từ trang quầy công khai. Script đối chiếu kích thước và SHA-256 trước khi lưu. Có thể dùng `python tools/build_asr.py` để tạo lại hai gói Vosk từ nguồn chính thức khi cần. Công cụ build sao chép mã giao diện vào `.stage`, áp dụng các thay đổi từ `app` rồi xuất tệp tĩnh dưới `public`. Thư mục `public/app` được tạo lại mỗi lần build. Xem [giao tiếp nội bộ giữa các màn hình](contract.md).

```sh
python tools/restore_public.py
npm ci --ignore-scripts
npm run bundle
npx --no-install tsc --noEmit -p .stage
npm test
node --test .stage/src/sign/booth.test.mjs
python -m http.server 8080 --bind 127.0.0.1 --directory public
```

Để chạy thử tại máy, dùng `python -m http.server 8080 --bind 127.0.0.1 --directory public` rồi mở [trang quầy cục bộ](http://127.0.0.1:8080/).

Lần build đầu tải các tệp từ Mozilla theo phiên bản và SHA-256 trong `public/mt/catalog.js`. Các lần sau dùng lại tệp hợp lệ. Nếu thay phiên bản, cập nhật đồng thời manifest, runtime, tên cache trong `public/mt/client.js` và `public/sw.js`. Tệp JavaScript của Bergamot lấy từ [mã nguồn Firefox](https://github.com/mozilla-firefox/firefox/blob/48d55cf7ec80093903e2ef7f58b61a84a22ef716/toolkit/components/translations/bergamot-translator/bergamot-translator.js). Công cụ build kiểm tra lại mã băm của hai mô hình kí hiệu trước khi sao chép.

Thử đủ sáu chiều bằng câu ngoài kho, hủy tải và mở lại khi mất mạng. Bật camera từng bộ, kiểm tra số nhãn trong Tập kí và xác nhận camera dừng khi chuyển mục. Thử hủy mic, xóa phiên, phát và dừng video. Kiểm tra từ chối quyền mic và camera. Đối chiếu danh sách tệp public trước khi phát hành.

Dự án Vercel có tên `medivoice-edge`. Kiểm tra `vercel deploy --prod --dry --json` trước khi phát hành. Ngoài `public/` chỉ có `vercel.json` và `.vercelignore`. Chạy `vercel deploy --prod` tại thư mục này khi có lệnh phát hành. Chỉ dùng tên miền production cho bản in. Kiểm tra QR lại sau khi đổi tên miền.

## Tái tạo tài nguyên

- Khi sửa câu, chạy `tools/build_speech.py` bằng môi trường Python dự án có Piper, PyAV và ONNX Runtime. Chuyển đồng thời hai MP3, speech.json và phrases.js, tăng phiên bản cache của sw.js. Kiểm tra lại giọng ở các câu đã sửa.
- Nguồn và giấy phép nằm trong `public/assets/credits.txt` và `public/asr/NOTICE.txt`. Hai mô hình nhỏ giữ nguyên nội dung từng tệp, nén dạng tar.gz trong thư mục model. Đổi tên gói nếu thay mô hình vì Vosk lưu theo URL.
- Nếu cần tải lại mô hình, chạy `python tools/build_asr.py` từ thư mục này để kiểm tra SHA-256 của hai bản phát hành và đóng lại gói.
- `tools/split_worker.py` nhận đường dẫn dist/vosk.js của gói npm vosk-browser 0.0.8. Tệp worker tách biệt có chính sách thực thi riêng cho Emscripten. Trang chính chỉ chạy mã cùng nguồn.
- `tools/make_qr.py` nhận địa chỉ HTTPS đã xác minh, dùng qrcode, Pillow và ReportLab để xuất PNG cùng bảng A5.
