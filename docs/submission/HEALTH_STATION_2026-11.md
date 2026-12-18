# Trạm Xa — module trạm sức khỏe offline (11/2026)

MediVoice Edge vẫn lấy **phiên dịch y khoa** làm tính năng chính. Module `src/health/` thêm một
"trạm sức khỏe nhỏ" cho người ở xa cơ sở y tế (ý tưởng TrạmXa từ AstroVitals + phần đo huyết áp
của VieGrand): đọc số từ ảnh máy đo huyết áp, nhận số đo qua Bluetooth (tùy chọn), phân loại huyết
áp theo hướng dẫn, và theo dõi xu hướng so với mức thường ngày của chính người đó.

Tất cả chạy **offline trên CPU** (Ryzen 5 5500U, Windows 11). Không gọi cloud, không tải model lúc chạy.

> **Không phải thiết bị y tế, không chẩn đoán.** Kết quả là hỗ trợ tự theo dõi; giao diện luôn
> hiển thị số đọc được để người dùng xác nhận / sửa trước khi lưu.

## 1. Các phần và API

| API (`from src.health import ...`) | Làm gì |
|---|---|
| `read_bp_monitor(image_bytes) -> dict` | Đọc SYS / DIA / PULSE từ ảnh chụp màn hình máy đo huyết áp (LCD 7 đoạn, LCD có đèn nền, LED đỏ). |
| `classify_bp(sys, dia, pulse=None) -> dict` | Phân loại huyết áp theo ESH 2023 + cờ nhịp tim + lời khuyên tiếng Việt. |
| `HealthStore(path=None)` | SQLite cục bộ: `add_reading`, `list_readings`, `trend`, `delete_reading`. |
| `BleVitals()` | Bluetooth LE chuẩn SIG: nhịp tim 0x180D/0x2A37, huyết áp 0x1810/0x2A35, SpO2 0x1822/0x2A5F (+0x2A5E). |

Hợp đồng API giữ đúng tên mà web UI dùng. Các khóa **thêm** (không đổi khóa cũ):

* `read_bp_monitor`: thêm `reason_code` (`implausible`, `blur`, `glare`, `ambiguous`, `no_pulse`,
  `incomplete`, `no_screen`, `too_small`, `decode`, `too_big`), `digit_conf` (0–1), `method`,
  `second_reader` (số bộ đọc thứ hai đọc được cho từng trường, hoặc `null`), `cpu_ms`. `ok = not needs_retake`.
  Khi độ tin cậy `low` vẫn trả số đọc được (nếu có) để điền sẵn, kèm `needs_retake: true`.
  `boxes` theo pixel của ảnh gốc (kể cả ảnh lớn được giải mã ở 1/2 hoặc 1/4).
* `classify_bp`: thêm `guideline_vi`, `disclaimer_vi`, `pulse_flag {code,label_vi,severity,advice_vi}`,
  `systolic_category`, `diastolic_category`, `trigger`, `grade`, `severity_with_pulse`. Số không hợp lệ
  (ngoài 50–300 / 20–200 hoặc tâm thu ≤ tâm trương) trả `code: "invalid"` thay vì ném lỗi.
* `HealthStore.add_reading(kind, values, source, ts=None)` trả `{id, ts, kind, source, values, assessment}`;
  ném `ValueError` khi số ngoài khoảng hợp lý hoặc `kind`/`source` sai. Khóa giá trị:
  `bp: systolic, diastolic, pulse?` · `hr: bpm, rr_ms?` · `spo2: spo2, pulse?`; giữ thêm `device`,
  `confidence`, `note`, `simulated` nếu có. Tham số thêm `person` (mặc định `"default"`) cho trạm dùng chung.
  Đường dẫn mặc định `data/health/health_station.sqlite3` (đổi bằng `MEDIVOICE_HEALTH_DB`), đã git-ignore.
* `BleVitals`: thêm `status()` (có `message_vi` khi không có Bluetooth), `latest(kind)`, `unsubscribe`,
  `close()`. `connect` ném `BleError` (kế thừa `RuntimeError`) có `.message_vi`. Callback chạy trên luồng BLE
  riêng; reading dạng `{kind, ts, source:"ble", device, ...giá trị}` đưa thẳng được vào `add_reading`.
  BLE **không tự lưu**. Demo không cần phần cứng: `MEDIVOICE_BLE_SIMULATE=1` → một thiết bị ghi rõ
  "mô phỏng", reading có `simulated: true`, đi qua đúng bộ giải mã byte GATT.

## 2. Đọc ảnh máy đo huyết áp (offline)

Hai bộ đọc, cả hai chạy trên máy (`src/health/bp_ocr.py`, `src/health/digit_ocr.py`):

**A. Thị giác máy tính + giải mã 7 đoạn (OpenCV + NumPy)** — tìm và đọc số:

1. Vùng màn hình: tứ giác từ biên Canny (LCD, viền LCD, thân máy) + cả ảnh; mỗi vùng được nắn phối cảnh.
2. Mặt nạ nét chữ: black-hat (nét tối trên LCD sáng, đọc trên độ sáng) hoặc top-hat trên kênh màu
   sáng nhất (LCD đèn nền, LED đỏ); quyết định "nét tối hay nét sáng" dựa trên kênh màu sáng nhất nên
   đèn nền đỏ/cam không bị hiểu nhầm. Otsu có ngưỡng sàn để các đoạn "bóng mờ" không bật; bỏ các nét
   dài sát mép khung (viền LCD).
3. Gộp thành phần liên thông thành chữ số (khe < 0.6× độ dày nét); hai thanh ngang chồng nhau không
   bao giờ được gộp (đó là đáy hàng trên chạm đỉnh hàng dưới); blob cao gấp ~2 chữ số bị cắt đôi theo
   hàng (DIA dính PULSE); blob quá rộng được tách tại "thung lũng" hình chiếu cột.
4. Độ nghiêng chữ đo trên 6 blob lớn nhất, lấy trung vị, khử nghiêng.
5. Giải mã 7 đoạn bằng hai cách (cửa sổ lấy mẫu và đường quét cắt) phải khớp; khối đặc (không có
   "lỗ" bên trong) không bao giờ được đọc là "8".
6. **Đọc theo ô chữ số** (mới): nhóm blob thành hàng, rồi đọc mỗi hàng như các ô cách đều, căn phải;
   mọi nét trong một ô là một chữ số dù các đoạn dính nhau hay rời nhau. Biên ô phải rơi vào cột
   trống (không cắt ngang nét — tránh đọc thanh phải của số "3" thành "1"), ưu tiên khe rộng nhất.
   Bộ đọc ô chỉ được dùng khi bộ đọc blob thiếu hoặc không chắc.
7. Chọn bộ (SYS, DIA, PULSE) theo bố cục: SYS trên DIA; PULSE nhỏ hơn, **căn phải với DIA** khi ở
   dưới, hoặc nằm bên phải (số bộ nhớ / đồng hồ ở góc trái không được nhận là PULSE).
8. PULSE thường mờ hơn SYS/DIA: nếu thiếu, tìm lại trong vùng dưới/phải DIA với ngưỡng tính riêng
   cho vùng đó; giá trị tìm theo cách này tối đa `medium`.

**B. Bộ đọc thứ hai: PaddleOCR PP-OCRv4 (ONNX, Apache-2.0)** — chỉ đọc khung số do A tìm ra
(giải mã giới hạn trong 10 chữ số). Dùng để:

* **xác minh**: `high` chỉ khi A và B đọc ra cùng số cho mọi trường; khác nhau → `medium`
  ("Một vài chữ số chưa rõ…");
* **thay thế khi A không chắc**: chữ số của A yếu (< 0,6) mà B chắc (≥ 0,9) → hiện số của B, mức `medium`;
* **cứu**: A tìm thấy hàng nhưng không giải mã được, hoặc thiếu PULSE → B đọc khung đó, mức `medium`.

Model 10,9 MB ở `models/health/ppocrv4_rec.onnx` (git-ignore như mọi model; cần đóng gói cùng bản
offline: `python -m src.health.digit_ocr --install <thư mục models của rapidocr>`). Không có file này
(hoặc `MEDIVOICE_HEALTH_OCR=0`) thì chạy chế độ chỉ-A. Không thêm thư viện pip mới (dùng onnxruntime sẵn có).

Cổng tin cậy (port từ VieGrand `meter-scan.ts`): SYS 60–260, DIA 30–160, PULSE 30–220, SYS > DIA + 10;
thêm `too_small` khi màn hình quá nhỏ trong ảnh ("Đưa máy lại gần camera…"). Giới hạn 0,8 s CPU cho
việc thử thêm vùng ứng viên.

### Dữ liệu đánh giá

* **Ảnh thật** (`python -m src.health.fetch_real --out <thư mục>`; nguồn ở `data/health/SOURCES.md`):
  - Wikimedia Commons: 91 ảnh máy đo có giấy phép mở, 25 ảnh có màn hình đọc được, gán nhãn bằng mắt
    (ảnh không chắc nhãn thì loại, không đoán). Chia **dev 9** (dùng để chỉnh) / **held-out 16**.
  - Hugging Face `chakibmed/bp-monitor-seven-segment` (MIT): 55 ảnh thật của một máy đo LCD đèn nền
    (đèn xanh/vàng/đỏ, PULSE rất mờ, có lóa). Giữ nguyên split của bộ dữ liệu: dev 29 → dev, test 26 → held-out.
  - Tổng: **dev 38**, **held-out 42**. Chỉ xem lỗi chi tiết trên dev; trên held-out chỉ xem số tổng
    (đã xem 3 lần: trước, giữa chừng, cuối đợt).
* **Tổng hợp** (`src/health/synth_lcd.py`): dev seed 99 (n=200), held-out seed 20261112 (n=300).

### Kết quả (trước → sau đợt cải tiến cho ảnh thật)

| Tập | n | Đúng cả 3 số | SYS+DIA đúng | Không cần chụp lại | Sai nhưng "high" | Ca "high" |
|---|---|---|---|---|---|---|
| **Ảnh thật held-out**, trước | 42 | 40,5% | 69,0% | 69,0% | **1** | — |
| **Ảnh thật held-out**, sau (A+B) | 42 | **69,0%** | **83,3%** | 81,0% | **0** | 12 (đúng 12) |
| — Commons (nhiều loại máy, ảnh cả máy) | 16 | 31,3% → 43,8% | 50,0% → 68,8% | | 0 | 2 |
| — HF test (một máy, PULSE mờ) | 26 | 46,2% → 84,6% | 80,8% → 92,3% | | 0 | 10 |
| Ảnh thật held-out, sau, chỉ bộ đọc A | 42 | 59,5% | 73,8% | 71,4% | 0 | 12 |
| Ảnh thật dev (đã chỉnh trên tập này) | 38 | 26,3% → 78,9% | 65,8% → 86,8% | | 1 → 0 | 14 |
| Tổng hợp held-out | 300 | 83,7% → **86,3%** | 88,3% → 91,0% | 91,3% | 1 → **0** | 148 (đúng 148) |

Baseline RapidOCR toàn ảnh (det + rec, lấy 3 số lớn nhất theo thứ tự dọc) trên ảnh thật dev: **7,9%**
đúng cả 3 số, 10,5% SYS+DIA, ~930 ms — OCR văn bản tự tìm số trên ảnh máy đo rất kém. Nhưng khi A đã
cắt đúng khung số, bộ nhận dạng của nó đọc đúng 97,8% khung (92 khung, dev) — vì vậy dùng kiểu lai:
A tìm, B kiểm. CNN nhỏ tự huấn luyện (hướng b) không làm: lỗi còn lại nằm ở khâu tìm/tách số, không
phải ở khâu nhận một chữ số đã tách đúng.

Độ tin cậy trên ảnh thật held-out: `high` 12/12 đúng; `medium` 22 ảnh → 72,7% đúng (người dùng phải
xem lại — UI luôn cho sửa); `low` 8 ảnh (kèm yêu cầu chụp lại).

**Độ trễ** (Ryzen 5 5500U; trong lúc đo, một dự án khác chiếm gần hết CPU nên báo cả thời gian CPU của
luồng đọc): ảnh thật held-out CPU p50 **227 ms**, p95 827 ms (đồng hồ thật p50 287 ms, p95 1,1 s);
tổng hợp CPU p50 172 ms, p95 532 ms; chỉ-A CPU p50 156 ms. Bộ đọc B tốn ~30–90 ms/ảnh. Ảnh khó (phải
thử hết vùng ứng viên) vượt mục tiêu 300 ms.

Lệnh đo lại:

```powershell
.venv\Scripts\python.exe -m src.health.fetch_real --out ".\_tmp\health_real_eval"
.venv\Scripts\python.exe -m src.health.eval_ocr --real ".\_tmp\health_real_eval\heldout"
$env:MEDIVOICE_HEALTH_OCR = "0"   # chỉ bộ đọc A, rồi chạy lại lệnh trên
.venv\Scripts\python.exe -m src.health.eval_ocr --n 300 --cache ".\_tmp\health_eval"
```

Lỗi còn lại (dev): ảnh chụp cả máy với màn hình nhỏ/viền dày (Commons), máy kiosk LED đỏ, lóa che số.
Khi chụp bằng webcam: để màn hình chiếm khoảng nửa khung hình, chụp thẳng, tránh đèn phản chiếu.
**Chưa thử bằng webcam/điện thoại với máy đo thật** — chưa kiểm chứng.

## 3. Phân loại huyết áp — hướng dẫn áp dụng

**ESH 2023** (Mancia G. và cs., *2023 ESH Guidelines for the management of arterial hypertension*,
J Hypertens 2023;41:1874–2071), phân loại huyết áp đo tại phòng khám; lấy mức cao hơn giữa tâm thu và
tâm trương. Khuyến cáo của Hội Tim mạch học Việt Nam / Phân hội THA Việt Nam (2022) dùng cùng các
ngưỡng phân độ này (nên đối chiếu câu chữ với bản gốc trước khi nộp).

| Mã | Nhãn | Tâm thu (mmHg) | | Tâm trương (mmHg) | Mức (0–3) |
|---|---|---|---|---|---|
| `optimal` | Huyết áp tối ưu | < 120 | và | < 80 | 0 |
| `normal` | Huyết áp bình thường | 120–129 | và/hoặc | 80–84 | 0 |
| `high_normal` | Bình thường cao | 130–139 | và/hoặc | 85–89 | 1 |
| `grade1` | Tăng huyết áp độ 1 | 140–159 | và/hoặc | 90–99 | 2 |
| `grade2` | Tăng huyết áp độ 2 | 160–179 | và/hoặc | 100–109 | 2 |
| `grade3` | Tăng huyết áp độ 3 | ≥ 180 | và/hoặc | ≥ 110 | 3 |
| `isolated_systolic` | THA tâm thu đơn độc (độ theo tâm thu) | ≥ 140 | và | < 90 | 2–3 |
| `low` | Huyết áp thấp (sàng lọc, không thuộc ESH; từ VieGrand) | < 90 | hoặc | < 60 | 1 (2 nếu < 80/50) |

Nhịp tim (người lớn, lúc nghỉ): < 40 rất chậm (2) · 40–49 chậm (1) · 50–59 hơi chậm (0) · 60–100
bình thường (0) · 101–120 nhanh (1) · > 120 rất nhanh (2). Lời khuyên luôn nhắc: một lần đo chưa đủ để
chẩn đoán; độ 3 hoặc có triệu chứng cảnh báo (đau ngực, khó thở, yếu liệt, nói khó…) → gọi 115.
Ngưỡng THA khi tự đo tại nhà theo ESH là 135/85 mmHg — module dùng ngưỡng phòng khám vì trạm đo
một lần mỗi lượt; điều này được ghi trong docstring.

## 4. Xu hướng cá nhân (port từ AstroVitals)

`src/health/trend.py` port engine của AstroVitals (`src/engine/engine.ts`, các quyết định trong
`docs/DECISIONS.md`): làm sạch theo khoảng hợp lệ; baseline cá nhân bền vững (trung vị, 1,4826×MAD,
độ lệch tối thiểu theo chỉ số); khởi động lạnh co về trung bình dân số; EWMA trên z có dấu + hai CUSUM
một phía (reset sau khi báo); "kéo dài" chỉ đếm lần lệch thật; baseline có bảo vệ (chỉ loại |z| ≥ 3 hoặc
vượt ngưỡng cảnh báo); hợp nhất tín hiệu (mức "chú ý" theo ngưỡng tuyệt đối cần được xác nhận, mức
"cảnh báo" luôn nâng); chống báo lặp (cạnh lên + 3 ngày nghỉ); giải thích bằng tiếng Việt, ví dụ:
"Huyết áp tâm thu 141 mmHg: cao hơn ngưỡng 140 mmHg; cao hơn mức thường ngày của bạn (thường quanh
122, khoảng thường ngày 107–138)."

Điều chỉnh cho trạm: đơn vị thời gian là **ngày có đo** (nhiều lần đo trong một ngày được lấy trung
bình), cửa sổ baseline = 14 ngày đo gần nhất trong 90 ngày (AstroVitals: 14 ngày liên tục), bỏ mô hình
trôi sinh lý trong không gian, ngưỡng tuyệt đối theo ESH 2023. Chỉ số: tâm thu, tâm trương, nhịp tim
(từ máy đo huyết áp và BLE), SpO2. **Kết quả đánh giá của AstroVitals (trên phi hành đoàn mô phỏng)
không chuyển sang bối cảnh này; engine chưa được kiểm chứng trên người thật.**

## 5. Bluetooth

`bleak` (MIT) qua WinRT trên Windows, BlueZ trên Linux. Chỉ các profile chuẩn SIG; đa số đồng hồ giá rẻ
dùng giao thức riêng nên sẽ không hiện là `heart_rate`. Bộ giải mã byte (`src/health/gatt.py`) xử lý
IEEE-11073 SFLOAT (NaN/NRes/±INF), kPa→mmHg, timestamp, pulse, user id, cờ trạng thái (cử động, băng
quấn lỏng, nhịp không đều); có unit test bằng byte mẫu. Trên máy dev hiện tại Bluetooth đang **tắt**
→ `available()` trả `False`, `scan()` trả `[]`, `status().message_vi` gợi ý chụp ảnh / nhập tay.
**Chưa thử với thiết bị BLE thật.**

## 6. Lệnh

```powershell
# test (toàn bộ repo)
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m pytest -q tests\test_health.py

# đánh giá OCR: tập tổng hợp held-out (sinh ~3 phút; --cache để lưu lại ảnh)
.venv\Scripts\python.exe -m src.health.eval_ocr --n 300 --cache ".\_tmp\health_eval"

# ảnh thật: tải thumbnail từ Wikimedia Commons (chỉ lúc phát triển), rồi đánh giá
.venv\Scripts\python.exe -m src.health.fetch_real --out ".\_tmp\health_real"
.venv\Scripts\python.exe -m src.health.eval_ocr --real ".\_tmp\health_real"

# demo BLE không cần phần cứng
$env:MEDIVOICE_BLE_SIMULATE = "1"
```

Phụ thuộc mới (`requirements-runtime.txt`): `opencv-python-headless==5.0.0.93` (Apache-2.0),
`bleak==3.1.0` (MIT; kéo theo `winrt-*` MIT trên Windows). Model bộ đọc thứ hai:
`models/health/ppocrv4_rec.onnx` (PaddleOCR PP-OCRv4, Apache-2.0; chạy bằng onnxruntime sẵn có).

## 7. Giới hạn

* Tập ảnh thật vẫn nhỏ (held-out 42, trong đó 26 ảnh của cùng một máy). Ảnh cả máy chụp xa (Commons)
  mới đúng 44% cả 3 số. Cần chụp thêm ảnh máy đo thật (nhiều loại LCD/LED, ánh sáng trạm, webcam)
  trước khi dùng thật.
* Chưa xử lý: màn hình chụp ngược/xoay 90° (ngoài EXIF), máy đo đường huyết, máy hiển thị MAP thay vì
  DIA, máy có dải ngày giờ to bằng số đo.
* Độ trễ: CPU p50 ~170–230 ms; ảnh khó 0,5–1,1 s — vượt mục tiêu 300 ms.
* Phân loại theo một lần đo; không phải chẩn đoán THA. Xu hướng cá nhân chưa được kiểm chứng lâm sàng.
* BLE chưa thử với thiết bị thật; đồng hồ dùng giao thức riêng không được hỗ trợ.
