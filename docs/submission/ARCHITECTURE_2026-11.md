# Kiến trúc MediVoice Edge (11/2026)

Một laptop Windows, chỉ CPU, không mạng. Ba tiến trình Python + một cửa sổ Edge, tất cả trên `127.0.0.1`.

## 1. Tiến trình

| Tiến trình | Khởi động bởi | Môi trường | Việc |
|---|---|---|---|
| **Edge (chế độ app)** | `python -m src.web --open` (`msedge --app=http://127.0.0.1:8765/`, hồ sơ riêng trong `%LOCALAPPDATA%\MediVoiceEdge`) | — | Hiển thị giao diện React dựng sẵn (`web/dist`). Chỉ dùng camera (Trạm Xa); micro và loa do Python giữ. |
| **Máy chủ web** | `Run_MediVoice.bat` → `python -m src.web` | `.venv` | FastAPI + uvicorn (`src/web/server.py`), REST + Server-Sent Events. `DesktopController`: ghi âm, Silero VAD, half-duplex, hàng đợi lượt, phát âm thanh. TTS Piper / MeloTTS / Supertonic chạy ở đây. Nạp file WAV (`src/web/batch.py`), Trạm Xa (`src/health` qua `health_adapter.py`), Học câu (`learn_adapter.py`). Ghi log từng lượt `logs/benchmark/turns_*.jsonl`. |
| **Worker mô hình** | máy chủ web, `medivoice_desktop_app.py --worker` | `.venv` | Nạp và giữ mô hình nặng: whisper-tiny LID, ASR theo ngôn ngữ (sherpa-onnx), VinAI CT2, HY-MT (llama.cpp), flash cache, cổng an toàn. Giao tiếp JSON qua stdin/stdout; bị treo/chết thì app khởi động lại nó mà không mất giao diện. |
| **Server VieNeu-TTS** | client VieNeu khi cần giọng Việt | `.venv-tts` | `scripts/vieneu_tts_server.py`. Môi trường riêng vì `vieneu` ghim `huggingface_hub`/`tokenizers` xung đột với Transformers 4.46 của `.venv`. Thiếu thì giọng Việt dùng Piper vais1000 / Supertonic 3. |

## 2. Luồng dữ liệu

**Từng câu (nói)**: giữ nút / `F1` / `Space` → ghi 16 kHz mono, tự dừng khi VAD thấy hết tiếng (tối đa
15 s) → worker: chuẩn hóa âm lượng, cắt lặng → ASR của ngôn ngữ nguồn đã chọn → hậu xử lý (dấu hỏi,
dấu chấm, viết hoa cho tiếng Việt) → `correct_asr_terms` (tên thuốc) → MT → cổng an toàn → trả kết quả →
máy chủ web kiểm lại cổng an toàn → TTS phát theo từng mệnh đề (chunk đầu phát ngay).

**Từng câu (Nạp file WAV)**: tải một/nhiều WAV hoặc cả thư mục → `BatchJob` đọc, đổi về 16 kHz →
đưa từng file qua **đúng worker và cổng an toàn** như trên (tuần tự) → mỗi dòng lưu `asr_ms`, `mt_ms`,
`tts_first_ms`, `total_ms` (ASR + MT + tới mẫu âm thanh đầu) → bảng trên màn hình → `GET /api/batch/<id>/csv`.

**Hội thoại liên tục (30 phút)**: một luồng micro mở suốt phiên; Silero VAD (bắt đầu 0,5 / im lặng
0,35, pre-roll ~0,5 s) → khi im lặng 250 ms, chép tạm câu nếu worker rảnh → hết câu sau 900 ms im lặng
(kéo tới 1 600 ms nếu bản chép tạm rõ ràng còn dở; câu > 12 s cắt ở quãng ngừng kế tiếp, cứng ở
14,5 s) → **LID trong cặp** (whisper-tiny, chỉ so hai ngôn ngữ của cặp; câu ngắn hoặc không chắc thì
giải mã bằng cả hai ASR và chọn theo điểm kết hợp) → dùng lại bản chép tạm nếu không có tiếng nói thêm →
MT → cổng an toàn → TTS sang ngôn ngữ còn lại. **Half-duplex**: khi app đang đọc (và 0,4 s sau) micro
không bắt đầu câu mới. Bộ nhớ cố định: trước khi có tiếng nói chỉ giữ pre-roll; giữ 20 thẻ câu gần nhất.

**Cặp ngôn ngữ**: VI⇄EN dùng ASR gipformer/Parakeet + VinAI; VI⇄ZH, VI⇄KO dùng `src/pipeline/pairs`
(`PairEngines`, `configs/pairs.yaml`): SenseVoice → HY-MT1.5 (glossary thuốc + 2 câu mẫu BTC tương tự làm
ví dụ văn phong, không bao giờ làm đáp án; câu trùng nguyên văn câu mẫu không được nhận chính câu mẫu đó) → MeloTTS (zh) / Supertonic 3 (ko). Cặp chỉ
hiện "sẵn sàng" khi backend báo đủ mô hình.

**Trạm Xa**: ảnh (webcam hoặc tải lên) → `read_bp_monitor` (OpenCV, không mô hình) → người dùng xác nhận
/ sửa → `HealthStore` (SQLite `data/health/health_station.sqlite3`, không vào git) → `classify_bp`
(ESH 2023) + xu hướng so với mức thường ngày. Mạch bằng camera (rPPG, POS) tính ngay trong trình duyệt;
khung hình không rời máy. BLE (`bleak`) chỉ đọc profile chuẩn SIG; số đo BLE không tự lưu.

**Học câu**: nội dung trong `data/phrasebook/*.json` (234 câu × vi/en/zh/ko, 39 bài trong 9 chương, 240 từ
theo 11 chủ đề, 12 hội thoại, phần phát âm cho 4 ngôn ngữ; bản nháp chờ người bản ngữ duyệt). Máy chủ soạn
và chấm bài (`src/web/learn_*.py`, `/api/learn/*`): thẻ câu, chọn nghĩa, xếp câu, điền từ, nghe chép, ghép
cặp, nói theo (TTS offline đọc mẫu; ASR của ngôn ngữ đó → điểm khớp văn bản, không phải chấm phát âm), lặp
lại ngắt quãng 5 hộp, nhiều hồ sơ người học trong `data/learn_progress/`. Giao diện ở `web/src/learn/`,
mỗi phần là một chunk tải khi mở. Chi tiết và phần chưa kiểm chứng: `LEARN_2026-11.md`.

## 3. Cam kết offline

- Máy chủ chỉ bind `127.0.0.1`; không có lời gọi mạng nào trong đường chạy. `Run_MediVoice.bat` đặt
  `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`; mọi mô hình nạp từ `models/` (VieNeu từ cache HF cục bộ
  `models/tts/vieneu_hf`).
- Giao diện là file tĩnh trong `web/dist`; font Be Vietnam Pro tự host; không CDN, không analytics.
- Cài đặt từ gói: `setup_windows.ps1 -Offline` dùng `--no-index --find-links wheelhouse`.
- Dữ liệu sức khỏe và log nằm trên máy; `MEDIVOICE_LOG_TEXT=0` bỏ văn bản lâm sàng khỏi log.
- Chưa có kiểm thử tự động chặn mạng ở mức hệ điều hành; bằng chứng là video quay với mạng tắt.

## 4. Kiểm tra an toàn nằm ở đâu

| Chỗ | Kiểm tra | Mã |
|---|---|---|
| Ghi âm | độ dài 0,2–15 s, mức âm, từ chối thay vì cắt khi quá dài | `src/desktop/audio_capture.py` |
| Sau ASR | sửa tên thuốc theo âm (không sửa từ Latin lạ đứng một mình, không sửa chữ số) | `src/pipeline/medical_terms/asr_correction.py` |
| Trước MT | viết tên thuốc nguồn theo INN (VI→EN); giới hạn 500 ký tự / 96 token mỗi mệnh đề, không cắt câu lâm sàng | `medical_terms/mt_terms.py`, `model_manifest.py` |
| Sau MT | sửa tên thuốc trên mọi n-best, xếp lại n-best giữ thuốc/dạng bào chế | `mt_terms.py`, `ct2_translator.py` |
| **Cổng an toàn (worker)** | so số, liều, đơn vị, quan hệ thời gian, phủ định, tên thuốc (thiếu / bị tráo) giữa nguồn và bản dịch; câu flash cache cũng qua cổng | `src/pipeline/safety_guard.py`, `evaluate_clinical_safety` trong `src/desktop/pipeline_client.py` |
| Sửa khi bị chặn | chỉ bản dịch không qua cổng mới được giải mã lại n-best và chọn bản qua cổng | `gate_repair_n_best` (`configs/pipeline_config.yaml`) |
| **Cổng an toàn (máy chủ web)** | kiểm lại trước khi phát; chặn = ẩn bản dịch, dấu "ĐÃ CHẶN · KHÔNG PHÁT", không TTS; cảnh báo nhẹ = màu hổ phách, vẫn phát | `pipeline_client.py`, `controller.py` |
| TTS | giới hạn độ dài văn bản/âm thanh, kiểm tra âm thanh hợp lệ trước khi phát | `src/pipeline/tts_engine.py` |
| Trạm Xa | khoảng hợp lý (SYS 60–260, DIA 30–160, mạch 30–220, SYS > DIA + 10), độ tin cậy thấp → yêu cầu chụp lại, luôn cho sửa trước khi lưu; số ngoài khoảng bị từ chối khi lưu | `src/health/bp_ocr.py`, `store.py` |

Các cặp VI⇄ZH/VI⇄KO đi qua cùng cổng (`_translate_pair` trong worker; có bộ đọc số Hán/Hàn); chưa có số đo riêng về tỷ lệ chặn đúng/sai
cho hai cặp này.
