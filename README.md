# MediVoice Edge · v2.1.3

Ứng dụng phiên dịch giọng nói Việt ↔ Anh, Trung, Hàn và hỗ trợ ngôn ngữ kí hiệu VSL, ASL. Sau lần cài đặt đầu tiên, ứng dụng Windows chạy cục bộ. Đây là bản nghiên cứu. Người sử dụng cần kiểm tra nội dung trước khi dùng, đặc biệt là tên thuốc, liều lượng và phủ định.

[Trọng số và môi trường chạy v2.1.2](https://github.com/quocbao271207/MediVoice/releases/tag/v2.1.2) · [Mã băm](release/SHA256SUMS.txt) · [Điều kiện sử dụng mô hình](THIRD_PARTY_NOTICES.md) · [Hướng dẫn phát triển](README_DEVELOPMENT.md)

## Web QR tại quầy

Mã nguồn, mô hình trình duyệt, video demo và bản in QR nằm trên [nhánh `codex/web-qr`](https://github.com/quocbao271207/MediVoice/tree/codex/web-qr). Nhánh này có thể chạy độc lập. Để làm việc với web, lấy riêng nhánh đó vào một thư mục mới.

```sh
git clone --single-branch --branch codex/web-qr https://github.com/quocbao271207/MediVoice.git MediVoice-web-QR
cd MediVoice-web-QR
python -m http.server 8080 --bind 127.0.0.1 --directory public
```

Mở [web cục bộ](http://127.0.0.1:8080/) và đọc [hướng dẫn chỉnh sửa](https://github.com/quocbao271207/MediVoice/tree/codex/web-qr#sửa-và-bàn-giao). Chọn `codex/web-qr` làm đích của các thay đổi web. Nhánh `main` dành cho ứng dụng cài đặt.

## Kí hiệu trong v2.1.3

* **Chữ → kí hiệu** có 178 video VSL người thật và 356 ảnh minh họa. Bản này bổ sung 47 từ và cụm từ. Mỗi mục có một video chính thức. Xem [hướng dẫn nhập chữ và quay thêm video](docs/THEM_VIDEO_CHIEU_NGUOC.md). ASL chưa có video phát lại.
* **Kí hiệu → chữ** qua camera vẫn nhận diện 131 nhãn VSL và 157 nhãn ASL. Ứng dụng tra từ và cụm từ, chưa xử lý trọn ngữ pháp kí hiệu.

## Cài trên Windows 10/11 x64

Dùng Git và Internet cho lần đầu. Lấy nhánh `main` để có thư viện video mới. Bản v2.1.3 dùng lại các gói trọng số và `python-01.zip` của v2.1.2. Chọn một đường dẫn ngắn, chẳng hạn `D:\MediVoice`. Nên có 20 GB trống để giải nén và cài thư viện. Đọc [điều kiện của từng mô hình](THIRD_PARTY_NOTICES.md) trước khi tải. Chỉ dùng các thành phần phù hợp với quyền và khu vực của bạn.

```powershell
git clone --depth 1 https://github.com/quocbao271207/MediVoice.git
cd MediVoice
.\01_CAI_MEDIVOICE.bat
.\Run_MediVoice.bat
```

Cũng có thể nhấp đúp từng tệp BAT. Trình cài tải Python 3.12, các thư viện Windows, trọng số và tài nguyên đúng phiên bản. Không cần cài Python, Node.js hay Git LFS trước. Giữ cửa sổ cài đặt mở cho đến khi tự kiểm tra hoàn tất. Nếu mất mạng, chạy lại cùng lệnh. Tệp đã tải được kiểm tra SHA-256 và dùng lại. Khi bộ nhớ trống thấp, đóng các phiên MediVoice khác trước khi mở bản mới. Trình mở Windows mặc định dùng một luồng OpenBLAS nếu bạn chưa đặt `OPENBLAS_NUM_THREADS`. Nếu một tệp đã có khác bản quy định, hãy sao lưu tệp đó ra ngoài trước khi chạy lại.

* Mở `Run_MediVoice.bat` để dùng ứng dụng. Trình duyệt truy cập máy chủ cục bộ tại `http://127.0.0.1:8765/`.
* Mở `Run_MediVoice_Quay_Ki_Hieu.bat` để bổ sung video. Người kí cần đồng ý trước khi ghi hình. Bản ghi mới nằm ngoài thư mục mã nguồn. [Hướng dẫn quay](docs/THEM_VIDEO_CHIEU_NGUOC.md).
* Khi bộ cài đã tải xong, có thể chạy lại `CAI_DAT.bat` để cài thư viện từ ổ đĩa. Kiểm tra tài nguyên mà không tải thêm bằng `.\01_CAI_MEDIVOICE.bat -Check`.

## Chọn nền tảng hoặc tải riêng trọng số

Trên Windows, dùng `.\01_CAI_MEDIVOICE.bat -ProfileName android -OnlyDownload` và thay `android` bằng mục cần lấy. Trên máy có Python 3.11 trở lên, chạy `python3 scripts/restore.py ios`. Thêm `--check` để chỉ kiểm tra, hoặc `--source /path/to/previous/install` để dùng lại tệp cùng đường dẫn và SHA-256. Tránh chạy đồng thời nhiều trình tải trong cùng thư mục.

| Lựa chọn | Nội dung | Bước tiếp |
| --- | --- | --- |
| `windows` | Mặc định, đủ thư viện x64, giao diện và các mô hình chạy ứng dụng | `01_CAI_MEDIVOICE.bat` tự cài đặt |
| `sign` | Hai bộ nhận diện, MediaPipe, ONNX Runtime, bản sao video cho giao diện web | Cần Python và thư viện nếu chạy máy chủ |
| `android` | 62 tệp đúng bố cục `android/models` | [Dựng APK, cài lên điện thoại, chép trọng số bằng ADB](android/README.md) |
| `ios` | Gói mô hình và tài nguyên cho dự án Xcode | Trên Mac chạy `bash ios/setup_mac.sh --check` rồi [dựng và kí ứng dụng](ios/README.md) |
| `rb3` | Bộ cho RB3, bỏ Rosetta-4B | [Hướng dẫn bo mạch](board/README.md) · [Đóng gói ngoại tuyến v2.1.3 với ba tệp nền](research/scripts/release_213/README.md) |
| `models` | Mô hình chạy ứng dụng và thư viện kí hiệu | Phát triển đa nền tảng |
| `r4` | Bốn tệp phân đoạn người nói R4 2B có sẵn trong Git | [Mã và phép thử R4](research/README_MODELS.md) |
| `research` | Trọng số nghiên cứu, adapter, các bản xuất QCS6490, VSL và R4 | [Môi trường nghiên cứu riêng](research/README.md) |
| `experiments` | Mô hình ASR và TTS thử nghiệm ngoài bản chạy mặc định | So sánh các biến thể |
| `all` | Tất cả các mục, gồm các bản sao theo nền tảng | Nên có 35 GB trống |

Ví dụ tải toàn bộ trọng số để lưu trữ trên Windows.

```powershell
.\01_CAI_MEDIVOICE.bat -ProfileName all -OnlyDownload
.\01_CAI_MEDIVOICE.bat -ProfileName all -Check
```

## Tệp công khai và giấy phép

Mã nguồn ứng dụng theo [AGPL-3.0](LICENSE). Trọng số, thư viện, video và các tài nguyên của bên thứ ba có điều khoản riêng. Xem [thông báo](THIRD_PARTY_NOTICES.md) và [nguồn mô hình nghiên cứu](research/README_MODELS.md). NLLB và một số giọng đọc giới hạn ở mục đích phi thương mại. Xem [điều khoản Gemma](https://ai.google.dev/gemma/terms) và [giấy phép HY-MT](https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF/tree/265b2e615a7dc9b06c435dc878829ad99a512ba2) trước khi sử dụng. Các biến thể thử nghiệm giữ nguyên điều khoản của mô hình gốc.

Git chứa mã, giao diện, các mô hình kí hiệu, R4 và thư viện VSL đã cho phép công khai. Kho lưu kết quả huấn luyện và thành phần chạy ứng dụng. Dữ liệu huấn luyện, bản ghi cá nhân, thông tin đăng nhập và khóa kí thiết bị được loại khỏi bản phát hành. Các adapter nghiên cứu có thể cần mô hình nền riêng theo [danh mục nghiên cứu](research/README_MODELS.md).

[Danh mục 2.1.3](release/manifest.json) ánh xạ đường dẫn sang SHA-256 và nguồn. Các gói lớn ở GitHub Releases. Trình cài lấy hai mô hình dịch HY-MT và Rosetta trực tiếp từ phiên bản cố định trên Hugging Face. Các giọng thử nghiệm Lessac và 25hours_single cũng lấy từ nguồn gốc. Cần kết nối tới GitHub và Hugging Face trong lần cài đầu. Hãy dùng trình khôi phục để ghép các phần, kiểm tra tệp và đặt vào đúng thư mục. Kiểm tra trình tải trên máy phát triển bằng `python tests/test_release_restore.py`. Các tài liệu phát triển có thể mô tả cách cài từ kho nội bộ cũ. Ưu tiên quy trình ở trang này khi dùng bản GitHub công khai.
