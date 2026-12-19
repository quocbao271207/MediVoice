# MediVoice Edge · Web QR (Bản gọn Việt ⇄ Anh & VSL)

[Trang quầy](https://medivoice-edge.vercel.app/) · [Màn Kí hiệu VSL](https://medivoice-edge.vercel.app/app/?lang=vi#/ki-hieu) · [QR trang quầy](qr/MediVoice-QR.png) · [Bảng A5](qr/MediVoice-QR-A5.pdf)

Nhánh `codex/web-qr` (bản nâng cấp gọn nhẹ Việt ⇄ Anh & VSL — đã bàn giao) tối ưu web tĩnh 0 đồng trên Vercel Hobby:
- **1 cặp dịch hai chiều duy nhất `Việt ⇄ Anh`** (đã gỡ toàn bộ trọng số Trung/Hàn, giảm hơn 145 MB dung lượng).
- **Kí hiệu khóa về `VSL` (131 nhãn)**, đầu ra chỉ **`Việt | Anh`** (đã gỡ `asl_basic.onnx`/`.json`). Tự động dịch ngay khi dừng tay / hạ tay (không cần bấm nút `Dịch`), và camera có fallback tự mở video không ràng buộc trên webcam máy tính.
- **Kí hiệu có ba chế độ:** `Giao tiếp` (kí trước camera, hiện chữ), `Chữ → Kí` (gõ hoặc nói tiếng Việt, xem video kí hiệu phát nối tiếp) và `Tập kí` (xem video mẫu rồi kí thử trước camera). Video người thật nằm trong `public/ki-hieu-vsl/`: 178 đoạn, gồm 131 kí hiệu của bộ nhận diện và 47 từ bổ sung.
- **3 tab gọn nhẹ:** `Dịch` · `Kí hiệu` · `Học` (đã bỏ `Sức khỏe · Trạm Xa` và `Cài đặt`), chuyển ngôn ngữ giao diện `VI | EN` ngay trên header.
- **Học câu cơ bản:** chỉ **English & Vietnamese**, ẩn bộ chọn ngôn ngữ nghĩa 3 thứ tiếng.
- **Safety Guard client-side** (`app/safetyGuard.ts` + `app/drugLexicon.ts`): chuẩn hóa tên thuốc ASR và kiểm tra số, đơn vị, phủ định, thời điểm uống thuốc (trước/sau ăn, sáng/tối), và tên thuốc.
- **Popup góp ý song ngữ** (`public/feedback.js` + `public/feedback.css` + `public/feedback-config.js`):
  - Trang đầu `/`: mở khi bấm nút **Góp ý** (không tự bật).
  - Trang xem demo `/#demo`: **không** tự bật trong lúc xem; chỉ tự mở sau khi `<video>` chạy xong (`ended`).
  - Trong ứng dụng `/app/`: tự bật sau **60 giây** (hoãn 10 s nếu tab ẩn, đang mở dialog khác hoặc đang ghi âm/dịch/bật camera). Có **Bỏ qua** và **Hiện lại sau 5 phút**.
  - 3 câu hỏi: thanh kéo sao nửa sao có phản ứng vui, ô cải thiện có chip nhanh + **nút mic đọc thành chữ**, ô nhắn nhủ đội thi, nút gửi gradient kèm hiệu ứng confetti.

## Xuất dữ liệu góp ý (`?feedback=export`)

Mặc định góp ý lưu trong `localStorage` (`mv.feedback.items`). Mở **`/?feedback=export`** hoặc **`/app/?feedback=export`** để xem, tải **CSV (UTF-8 BOM cho Excel)**, **JSON**, hoặc xoá toàn bộ.

Để thu thập góp ý tập trung về Google Sheets, tạo Google Apps Script Web App (`doPost`) và dán URL vào `public/feedback-config.js`:

```js
// public/feedback-config.js
window.MEDIVOICE_FEEDBACK_CONFIG = {
  webhookUrl: 'https://script.google.com/macros/s/YOUR_SCRIPT_ID/exec',
  autoDelayMs: 60_000,
  snoozeMs: 5 * 60_000,
};
```

```js
// Mẫu Google Apps Script (Extensions → Apps Script → Deploy → Web app, Execute as: Me, Access: Anyone)
function doPost(e) {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  const d = JSON.parse(e.postData.contents);
  sheet.appendRow([d.timestamp, d.source, d.reason, d.lang, d.rating, (d.tags || []).join('; '), d.improvements, d.note, d.route]);
  return ContentService.createTextOutput(JSON.stringify({ ok: true })).setMimeType(ContentService.MimeType.JSON);
}
```

*(Lưu ý: `vercel.json` đã mở `connect-src` cho `https://script.google.com` và `https://script.googleusercontent.com`. Nếu dùng Formspree thay cho Google Apps Script, hãy thêm `https://formspree.io` vào `connect-src` trong `vercel.json`.)*

---

## Chạy trên máy

```sh
git clone --single-branch --branch codex/web-qr https://github.com/quocbao271207/MediVoice.git MediVoice-web-QR
cd MediVoice-web-QR
python -m http.server 8080 --bind 127.0.0.1 --directory public
```

Mở [trang đầu](http://127.0.0.1:8080/) hoặc [màn Kí hiệu](http://127.0.0.1:8080/app/?lang=vi#/ki-hieu). Bản đã dựng có sẵn trong `public/`. Có thể thay lệnh `python` bằng `python3` trên macOS hoặc Linux. Khi thử bằng điện thoại, dùng HTTPS để trình duyệt cho phép mở camera và mic.

## Sửa và bàn giao

1. Chạy `npm ci --ignore-scripts` với Node.js 24 ở thư mục gốc của nhánh này.
2. Sửa trang chào và trình chiếu ở `public/index.html`, `public/style.css`, `public/app.js`. Sửa ứng dụng thử ở `app/`. Mã trong `app/` có ưu tiên cao hơn tệp cùng tên ở `base-2.1.1/src/`.
3. Chạy `npm run check` để dựng giao diện, kiểm tra TypeScript và chạy các bộ kiểm thử. Xem lại trên máy, gồm camera, ba chế độ Kí hiệu, phim và dịch câu. Khi cập nhật tài nguyên đã lưu đệm, kiểm tra phiên bản trong `public/sw.js`.
4. Kiểm tra `git status` và `git diff`, đưa cả mã đã sửa cùng bản dựng mới vào commit rồi chạy `git push origin HEAD:codex/web-qr`. Nếu cần người khác duyệt, tạo nhánh từ `codex/web-qr` và chọn chính nhánh này làm đích của pull request.
5. Sau khi đẩy, xem trạng thái Vercel tại commit trên GitHub. Mở [trang quầy](https://medivoice-edge.vercel.app/) khi triển khai thành công và thử lại hai lựa chọn trên màn hình đầu.

## Phát hành tự động

**Mỗi lần đẩy lên `codex/web-qr` sẽ kích hoạt phát hành lên trang QR đang dùng.** Người có quyền ghi GitHub có thể triển khai bằng chính tài khoản của mình. Hãy nhận lời mời GitHub trước. Khi cần thử nghiệm riêng, làm việc trên một nhánh khác rồi gửi pull request về `codex/web-qr` sau khi kiểm tra.

Dự án Vercel `medivoice-edge` theo dõi nhánh `codex/web-qr`. Vercel cài phụ thuộc theo tệp khóa, chạy `npm run check` trên Node.js 24 rồi phục vụ thư mục `public/`. Nếu quá trình dựng hoặc kiểm thử thất bại, bản đã phát hành trước đó vẫn phục vụ khách. Xem lỗi trong trạng thái kiểm tra của commit. Để hoàn tác một thay đổi đã phát hành, tạo commit hoàn tác bằng `git revert`, kiểm tra và đẩy lại lên nhánh web.

Giữ nguyên tên miền để mã QR đã in tiếp tục hoạt động. Quyền vào bảng điều khiển Vercel do chủ dự án quản lý riêng. Không đưa `.vercel`, tệp môi trường, dữ liệu người dùng, khóa truy cập hoặc bản ghi camera vào Git.

## Trải nghiệm tại quầy

Trang tĩnh cho khách tham quan. Thư mục `public` chứa toàn bộ nội dung phục vụ khách. Không chạy dịch vụ Python của bản Windows hoặc kết nối RB3. Đây là bản trải nghiệm, không dùng để khám chữa bệnh.

Trong **Dịch**, bản web chỉ có cặp Việt ⇄ Anh và nút đổi chiều dịch. Khi micro đang nghe, bấm **Dừng** trước khi đổi. Trong **Kí hiệu** có ba chế độ: **Giao tiếp** (kí VSL trước camera, bản dịch hiện thành chữ), **Chữ → Kí** (gõ hoặc nói tiếng Việt để xem video kí hiệu) và **Tập kí**. Khung bác sĩ, ô nhập lời đáp và nút thuốc đã được bỏ.

- QR hiện có trỏ tới [trang quầy](https://medivoice-edge.vercel.app/). Khách chọn [phim MediVoice FINAL (Tung Dang · 02:00)](https://medivoice-edge.vercel.app/#demo) hoặc [dùng thử v2.1.1](https://medivoice-edge.vercel.app/app/). Đường dẫn cũ `/#try` chuyển sang ứng dụng. Trang đầu không tải trước phim hay mô hình.
- Khi mở ứng dụng, trình duyệt tải giao diện gốc v2.1.1 và lưu đệm tài nguyên tĩnh để mở lại khi mất mạng. Kho chọn nhanh có 120 câu Việt–Anh theo cả hai chiều.
- Với câu tự do tối đa 500 ký tự, chọn chiều dịch rồi gõ câu và bấm **Dịch**. Web có thể dùng Translator tích hợp nếu máy đã có cặp ngôn ngữ. Nếu không, web dùng mô hình [Mozilla Firefox Translations](https://github.com/mozilla/translations) và dịch ngay tại máy bằng Bergamot WebAssembly. Mô hình của chiều đang chọn (20 đến 32 MB) được tải tự động khi mở mục Dịch, trừ khi máy bật tiết kiệm dữ liệu hoặc mạng 2G. Khi mô hình chưa có trên máy, nút **Tải AI** cho tải bằng tay. Không gọi dịch vụ dịch từ xa. Việt–Anh dịch trực tiếp. Chỉ mở một worker mỗi lần để hạn chế RAM.
- Nhận giọng dùng bộ nhận giọng có sẵn của trình duyệt (Chrome, Safari). Bộ này do trình duyệt cung cấp và có thể gửi âm thanh tới dịch vụ của hãng trình duyệt để nhận dạng, web không quyết định được việc đó. Khi trình duyệt không có bộ nhận giọng, web tải gói Vosk (33 đến 41 MB) ở lần bấm micro đầu tiên và nhận giọng ngay trong trình duyệt. Thiết bị yếu, bộ nhớ thiếu hoặc trình duyệt tích hợp có thể không chạy được mô hình. Khi đó hãy mở bằng Chrome hoặc Safari và dùng kho câu.
- Nút Nghe dùng giọng cục bộ hoặc gói câu đã tổng hợp. Tệp MP3 chứa cả ngôn ngữ để máy chủ không biết khách đã chọn câu nào. Không tự phát bản dịch. Video, gói ngôn ngữ và giọng mẫu có thể cần mạng khi dùng lần đầu.
- Nút **Đọc** trong Kí hiệu dùng giọng của máy khi máy có giọng đúng ngôn ngữ. Khi máy không có giọng đó hoặc giọng máy lỗi, web phát đoạn thu sẵn trong `sign-vi.mp3` (185 câu, 1,3 MB) hoặc `sign-en.mp3` (184 câu, 2,1 MB), tải ở lần bấm đầu tiên. Gói này có câu của từng kí hiệu trong 131 nhãn, câu mẫu có từ chỉ thời gian đứng trước (Hôm nay, Hôm qua, Buổi sáng) và ba câu triệu chứng kèm số ngày từ 1 đến 10. Câu ghép tự do từ nhiều kí hiệu, tên đánh vần và các câu khác có số ngày không có đoạn thu: máy không có giọng thì web báo để khách đọc chữ trên màn hình.
- Trong **Kí hiệu**, bấm **Bật camera** để kí VSL. Web dùng bộ ONNX VSL 131 nhãn, gồm tay và tư thế. Lần đầu cần tải khoảng 48 MB. Bản web không có bộ ASL.
- **Tập kí** phát video người thật của đúng 131 kí hiệu mà bộ nhận diện đọc được. **Chữ → Kí** ghép câu tiếng Việt thành chuỗi video theo từng từ và cụm từ, có thể nói vào micro thay cho gõ. Từ chưa có video được đánh vần bằng chữ cái. Cách ghép này tra theo từng từ, chưa theo ngữ pháp VSL đầy đủ. Khi vào Chữ → Kí, camera được tắt.
- Thư viện video có 178 đoạn (mỗi đoạn kèm ảnh đầu và ảnh cuối), do nhóm MediVoice quay cho ứng dụng này và đã công khai ở nhánh `main` của kho mã: 131 kí hiệu của bộ nhận diện và 47 từ bổ sung. 47 từ bổ sung là video minh họa từng từ, chưa được chuyên gia ngôn ngữ kí hiệu Việt Nam thẩm định, và chưa có nghĩa tiếng Anh. Không đưa mẫu cá nhân của khách, dữ liệu huấn luyện, video gốc chưa cắt hay tọa độ khung xương lên máy chủ. Trang hướng dẫn có khung xương của bản cài không nằm trong bản web.
- Học có 39 bài, 240 từ và 12 hội thoại, chỉ tiếng Anh và tiếng Việt. Cách chấm điểm và ôn tập được rút gọn. Bản web không có mục Sức khỏe và Cài đặt.
- Bấm **Phiên mới** tại mục Dịch để xóa các lượt, số liệu mẫu và hồ sơ học. Dữ liệu học chỉ ở trong bộ nhớ của thẻ trình duyệt. Mã QR trên phiếu tóm tắt chứa nội dung các câu được chọn, người khác có thể đọc bằng máy quét. Chỉ dùng dữ liệu giả định.
- Không khai báo endpoint dữ liệu người dùng. Máy chủ tĩnh vẫn nhận yêu cầu tải tài nguyên. Không nhập bệnh án hay thông tin nhận dạng cá nhân.

## Cập nhật giao diện Sign

- [QR mở Kí hiệu](qr/MediVoice-QR-VSL-ASL.png) vào thẳng màn Kí hiệu VSL (tên tệp QR có từ khi còn bộ ASL). Khách chủ động bật camera và cấp quyền. Đổi camera trước hoặc sau trong Giao tiếp và Tập kí. Kết thúc luồng cũ trước khi nhận khung hình từ camera mới. Đổi người hoặc camera sẽ ngắt đoạn kí đang xử lý, bản nháp đã nhận được giữ lại.
- Chế độ Giao tiếp chỉ dịch từ camera và tự dịch khi dừng tay. Tra một nhãn Việt–Anh theo bộ hướng dẫn trước khi dùng mô hình dịch câu, giữ tên đánh vần và số. Người dùng tự bấm Đọc sau khi đối chiếu. Chế độ Chữ → Kí có ô nhập và micro tiếng Việt. Các màn dịch thông thường vẫn có mic.
- Trên iPhone, các mục Học được ghim trong khung, nội dung cuộn dọc. Đổi màn không thêm các mục vào lịch sử Safari. Không chặn thao tác Back chủ động trên thanh trình duyệt.
- Xem [quy trình đo Android thật](tools/android/README.md). Kết quả kiểm thử WebKit trên Windows không thay cho số đo của iPhone hay Android.

## Mô hình và giới hạn

| Chiều dịch | Dung lượng lần đầu nếu chưa có tệp nào |
| --- | ---: |
| Việt → Anh | 20 MB |
| Anh → Việt | 32 MB |

Ứng dụng trừ phần đã lưu trên trình duyệt khi báo dung lượng. Bộ nhớ đệm có thể bị trình duyệt thu hồi. Gói dịch dùng bộ nhớ RAM nhiều hơn kích thước tải. Máy ít RAM có thể không khởi tạo được mô hình. Không tự phát nội dung dịch. Phần kiểm tra trên web (`app/safetyGuard.ts`) chỉ so chữ giữa câu gốc và bản dịch về số, đơn vị liều, phủ định, thời điểm uống và tên thuốc. Đây không phải thẩm định lâm sàng và không thay người phiên dịch.

Bản này dùng cho trải nghiệm nghiên cứu phi thương mại tại quầy. Khách có thể tải trọng số suy luận như các tài nguyên tĩnh khác. Ghi công và nguồn của các bộ dữ liệu nằm trong `public/assets/sign-notices.txt`, giấy phép mã chạy trong `public/third-party.txt`. Cần kiểm tra quyền dùng riêng trước khi triển khai thương mại.

### Đối chiếu kí hiệu ngày 17/12/2026

Mỗi nhãn có dữ liệu kiểm thử lấy một mẫu tọa độ tay và tư thế. Dùng cùng mẫu cho ONNX Runtime trên CPU và ứng dụng web trong Chrome, so nhãn có điểm cao nhất sau khi ghép các lượt cắt của bộ nhận diện v2.1.1.

| Bộ | Số nhãn trên web | Mẫu kiểm thử | Cùng dự đoán với bản cài | Đúng nhãn gốc |
| --- | ---: | ---: | ---: | ---: |
| VSL | 131 | 128 | 128 | 119 |
| ASL | 157 | 157 | 157 | 145 |

Ba nhãn VSL chưa có mẫu kiểm thử là Khó chịu, Sợ hãi và Thoải mái. Có trường hợp nhận “Năm” thành số 5 ở cả hai bản. Phép thử kiểm tra tính nhất quán của bộ nhận diện trên tọa độ có sẵn. Nó chưa đo khả năng tách động tác trong video trực tiếp, tốc độ trên điện thoại hay độ chính xác cho người kí mới. Tệp mẫu được giữ ngoài trang web và xóa khỏi thư mục tạm sau khi kiểm tra. Bộ ASL đã được gỡ khỏi bản web sau lần đối chiếu này, dòng ASL chỉ còn là số liệu của ngày đo.

## Kiểm tra và phát hành

Công cụ dựng chép giao diện nền từ `base-2.1.1` vào `.stage`, ghép các thay đổi từ `app` và tạo lại `public/app`. Mọi thứ cần cho lần dựng nằm trong nhánh này sau khi cài các gói npm. Sửa các tệp nguồn vì lần dựng sau sẽ ghi đè `.stage` và `public/app`. Xem [giao tiếp nội bộ giữa các màn hình](contract.md).

```sh
npm ci --ignore-scripts
npm run check
```

Kiểm tra riêng chín tệp phim, ảnh, âm thanh và nhận giọng bằng `python tools/restore_public.py` với Python 3.11 trở lên. Công cụ lấy lại tệp còn thiếu từ trang quầy và xác minh theo `tools/media.json`. Khi thay tài nguyên, cập nhật mã băm và kích thước tương ứng.

Mô hình dịch của Mozilla đã nằm trong `public/mt/weights`. Công cụ dựng chỉ tải lại tệp thiếu hoặc sai mã SHA-256 theo `public/mt/catalog.js`. Nếu thay phiên bản, cập nhật đồng thời manifest, runtime, tên cache trong `public/mt/client.js` và `public/sw.js`. Tệp JavaScript của Bergamot lấy từ [mã nguồn Firefox](https://github.com/mozilla-firefox/firefox/blob/48d55cf7ec80093903e2ef7f58b61a84a22ef716/toolkit/components/translations/bergamot-translator/bergamot-translator.js). Công cụ build kiểm tra mã băm của mô hình kí hiệu VSL và sáu tệp chạy MediaPipe, ONNX Runtime trong `public/api/sign/assets`.

Công cụ build cũng kiểm tra 534 tệp video và ảnh kí hiệu trong `public/ki-hieu-vsl` theo `tools/sign-videos.json` (kích thước và SHA-256), dừng lại khi có tệp lạ, và đối chiếu danh mục trong `app/sign/data` với các tệp này. Danh mục nằm sẵn trong mã ứng dụng nên trình duyệt không phải tải tệp JSON riêng. Khi thêm hoặc thay video, cập nhật thư mục video, `tools/sign-videos.json` và danh mục trong cùng một commit. Đặt tên tệp mới thay vì ghi đè tệp cũ, vì `/ki-hieu-vsl/` được trình duyệt lưu đệm 7 ngày. Service worker không lưu đệm video.

Thử cả hai chiều Việt ⇄ Anh bằng câu ngoài kho, hủy tải và mở lại khi mất mạng. Bật camera, kiểm tra 131 kí hiệu trong Tập kí, phát thử một câu trong Chữ → Kí và xác nhận camera dừng khi chuyển chế độ hoặc chuyển mục. Thử hủy mic, xóa phiên, phát và dừng video. Kiểm tra từ chối quyền mic và camera. Đối chiếu danh sách tệp public trước khi phát hành.

## Tái tạo tài nguyên

- Khi sửa câu, đặt biến `MEDIVOICE_TTS_MODELS` trỏ tới thư mục `models/tts` của bộ giọng Piper rồi chạy `tools/build_speech.py` bằng môi trường Python dự án có Piper, PyAV và ONNX Runtime. Chuyển đồng thời hai MP3, speech.json và phrases.js, tăng phiên bản cache của sw.js. Kiểm tra lại giọng ở các câu đã sửa.
- Gói đọc của màn Kí hiệu: chạy `npm run bundle`, đặt `MEDIVOICE_TTS_MODELS` như trên rồi chạy `python tools/build_sign_speech.py`. Công cụ lấy danh sách câu từ `tools/sign-sentences.mjs`, tệp này chạy đúng mã ghép câu của màn Kí hiệu trong `.stage`. Kết quả là `sign-vi.mp3`, `sign-en.mp3`, `sign-speech.json` trong `public/assets` và ba dòng tương ứng trong `tools/media.json`. Thêm `--plan` để xem danh sách câu mà không nạp giọng. Tạo lại khi đổi bộ nhãn VSL, câu mẫu trong `lexicon.ts` hoặc nghĩa tiếng Anh trong `guides.ts`, sau đó tăng phiên bản cache của sw.js và chạy `npm run check`. Câu đã đổi chữ mà chưa tạo lại chỉ mất đoạn thu của chính nó, bài kiểm thử `speech.test.mjs` in ra các câu còn thiếu. Giọng Việt đọc từ một âm tiết rất nhanh (0,13 đến 0,3 giây), nên nghe lại các chữ cái và số sau mỗi lần tạo.
- Nguồn và giấy phép nằm trong `public/assets/credits.txt` và `public/asr/NOTICE.txt`. Hai mô hình nhỏ giữ nguyên nội dung từng tệp, nén dạng tar.gz trong thư mục model. Đổi tên gói nếu thay mô hình vì Vosk lưu theo URL.
- Nếu cần tải lại mô hình, chạy `python tools/build_asr.py` từ thư mục này để kiểm tra SHA-256 của hai bản phát hành và đóng lại gói.
- `tools/split_worker.py` nhận đường dẫn dist/vosk.js của gói npm vosk-browser 0.0.8. Tệp worker tách biệt có chính sách thực thi riêng cho Emscripten. Trang chính chỉ chạy mã cùng nguồn.
- `tools/make_qr.py` nhận địa chỉ HTTPS đã xác minh, dùng qrcode, Pillow và ReportLab để xuất hai PNG cùng bảng A5 vào `qr/`.

## Giấy phép

Mã nguồn dùng [AGPL-3.0](LICENSE). Mô hình, thư viện và nội dung nghe nhìn có điều khoản riêng. Xem [thông báo thư viện](public/third-party.txt), [nguồn mô hình và video kí hiệu](public/assets/sign-notices.txt) và [ghi công nội dung](public/assets/credits.txt).
