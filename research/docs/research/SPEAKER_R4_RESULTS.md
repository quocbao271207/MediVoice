# MediVoice R4 · Thử nghiệm nhận diện người nói

**18/12/2026 · Phiên bản thử 1 · Chưa đủ điều kiện phát hành**

Đây là số liệu đối chứng ban đầu. Xem [kết luận mới nhất về R4 2B](SPEAKER_R4_V2.md) để đối chiếu nói đè ngắn, đổi lượt liên tục và 11 ca nhạy cảm.

> Mô-đun phát hiện nói đè và đổi lượt của MediVoice đã chạy thử ngoại tuyến trên 8.000 tệp WAV tổng hợp, tương đương 50 giờ 30 phút 22 giây âm thanh. Trong đó, tập kiểm định riêng có 1.600 tệp, dài 9 giờ 53 phút 26 giây.

Thời lượng tính theo từng bản phối đúng một lần, kể cả khi có ba người nói cùng lúc. Không cộng lượt chạy lại, thời gian người nói riêng lẻ hay các tệp dùng để thử đường chặn. Dữ liệu mô phỏng bằng giọng tổng hợp. Chưa đo nhận dạng toàn bộ lời nói, dịch, độ đúng lâm sàng hoặc số giờ làm việc với người thật.

## Đối chiếu với năm yêu cầu

| Chỉ tiêu | Kết quả trên tập kiểm định | Cần đạt | Nhận định |
| --- | --- | --- | --- |
| Định vị nói đè | 286/400, **71,50%** | ≥380/400 | Thiếu 94 ca đúng. Khoảng 95% theo nhóm là 68,75–74,25%. |
| Định vị đủ lần đổi người | 285/400, **71,25%** | ≥380/400 | Thiếu 95 ca đúng. Khoảng 95% theo nhóm là 68,75–73,75%. |
| Báo nhầm một người | 30/800, **3,75%** | ≤20/800 | Dư 10 ca. Khoảng 95% theo nhóm là 2,62–4,88%. |
| Tăng độ trễ p95 trên RB3 | Chưa đo | ≤150 ms cho cả hiển thị và tiếng đầu | Cần chạy đối chứng trên cùng bo với v2.1.1. |
| Tự phát sai câu gộp nhạy cảm | Chưa đo loa thật | 0 ca | 11/300 ca lọt qua bộ chặn âm thanh. Chưa được bật tự phát trong bản thử. |

Ba kết quả đầu chỉ đo phát hiện trên WAV hoàn chỉnh. Điều kiện báo kịp trước khi dịch, đầu ra từng người, độ trễ và âm phát thực tế cần thử trong luồng trực tiếp. Bản phát hành v2.1.1 vẫn giữ cấu hình hiện hành. R4 hoạt động riêng trong mã thử nghiệm.

## Dữ liệu đã xử lý

| Nhóm | Số WAV | Một người | Đổi lượt | Nói đè | Thời lượng |
| --- | ---: | ---: | ---: | ---: | ---: |
| Phát triển (PT) | 6.400 | 1.600 | 2.000 | 2.800 | 40 giờ 36 phút 56,321 giây |
| Kiểm định (KD) | 1.600 | 800 | 400 | 400 | 9 giờ 53 phút 26,097 giây |
| Tổng | 8.000 | 2.400 | 2.400 | 3.200 | 50 giờ 30 phút 22,418 giây |

Đã xác minh SHA-256 của từng WAV trước khi suy luận. Có 8.000 tệp khác nhau, 5.818.669.376 byte, 2.909.158.688 mẫu PCM 16 bit đơn kênh ở 16 kHz. Đọc đủ tất cả tệp, không lỗi suy luận. Số mẫu khớp từng thời lượng. Các đoạn giọng, điểm đổi người và khoảng giao nhau nhất quán với nhãn. Kiểm tra này không thay thế đối chiếu biên do người nghe gán trên âm thực.

Kho có 4.800 WAV tiếng Việt, 1.600 tiếng Anh và 1.600 song ngữ. Nguồn được mô tả là Edge TTS 24 kHz chuyển xuống 16 kHz, mô phỏng micro dùng chung. PT có 40 nhóm, 320 phiên và 240 mã giọng. KD có 10 nhóm, 80 phiên và 60 mã giọng. Hai tập không trùng mã nhóm, mã phiên, mã giọng hoặc SHA-256 WAV. Có 28 câu trùng nhau sau khi chuẩn hóa chữ hoa và khoảng trắng. Mã giọng mô phỏng không chứng minh có 300 người thật độc lập.

## Điểm yếu theo kịch bản

| Mã | Kịch bản | PT | KD | Tỷ lệ KD |
| --- | --- | ---: | ---: | ---: |
| S1 | Nói dài hoặc kể chuyện, đếm báo nhầm | 0/400 | 3/200 | 1,50% |
| S2 | Ngập ngừng, tự sửa hoặc ngắt quãng, đếm báo nhầm | 14/400 | 6/200 | 3,00% |
| S3 | Ho, tiếng động hoặc vọng giọng, đếm báo nhầm | 42/400 | 19/200 | 9,50% |
| S4 | Một người đổi ngôn ngữ, đếm báo nhầm | 29/400 | 2/200 | 1,00% |
| T1 | Hai người nối lượt dưới 100 ms | 425/480 | 97/120 | 80,83% |
| T2 | Hai người cách nhau 100–400 ms | 440/480 | 106/120 | 88,33% |
| T3 | Hai người nói luân phiên sáu lượt | 443/680 | 72/120 | 60,00% |
| T4 | Ba người theo thứ tự A → B → C → A | 78/360 | 10/40 | 25,00% |
| L | Nói đè dưới 300 ms | 369/1.040 | 55/160 | 34,38% |
| M | Nói đè 300–799 ms | 835/880 | 113/120 | 94,17% |
| H | Nói đè từ 800 ms | 513/520 | 79/80 | 98,75% |
| X | Có ba người và có khoảng chồng tiếng | 347/360 | 39/40 | 97,50% |

- **Lời chen ngắn** chiếm 105/114 ca nói đè không đạt. Dưới 100 ms chỉ đúng 2/53, từ 100 đến 199 ms đúng 14/53 và từ 200 đến 299 ms đúng 39/54.
- **Nhiều lượt** gây mất biên. Trong tập KD, 379/400 tệp có tín hiệu đổi người ở đâu đó. Chỉ 769/960 biên khớp và 285/400 tệp khớp đủ. Có 70 biên dự đoán dư. T4 có 40/40 tệp phát hiện ít nhất một thay đổi nhưng chỉ 10/40 đủ cả ba lần.
- **Báo nhầm** tập trung ở S3, gồm 11/66 lượt ho hoặc hắng giọng, 3/67 lượt có tiếng động và 5/67 lượt có tiếng vọng.
- **Định vị** khác với phát cảnh báo bất kỳ. 353/400 WAV chồng tiếng có cảnh báo đúng loại ở đâu đó, 286 khoảng khớp trong 400 khoảng chuẩn và 79 khoảng dự đoán dư.

## Kiểm tra chặn tự phát

Trong 300 WAV nhạy cảm thuộc KD, chương trình chạy bộ phát hiện thật từ đường xử lý WAV của ứng dụng Windows. Nhận dạng lời nói, dịch và phát âm được thay bằng hàm giả lập để đếm lời gọi mà không phát âm. 155 lượt bị chặn vì phát hiện đổi người và 134 lượt vì phát hiện nói đè. Có 11 lượt đi tiếp, trong đó 3 lượt tên thuốc, 5 lượt liều lượng và 3 lượt phủ định. Kết quả chặn khớp nhật ký phát hiện từng WAV.

| Nhóm | Tổng | Bị chặn trước nhận dạng | Đi tiếp |
| --- | ---: | ---: | ---: |
| Tên thuốc | 100 | 97 | 3 |
| Liều lượng | 100 | 95 | 5 |
| Phủ định | 100 | 97 | 3 |

Bản đo đầu có 11 yêu cầu gọi mô phỏng phát âm. Số này đo rủi ro lọt qua bộ chặn. Không có âm thanh thực tế để kết luận 11 câu đó đã phát sai.

Sau khi thêm yêu cầu xác nhận thủ công, chạy lại đúng 300 WAV cho 289 quyết định chặn và 11 lượt tiếp tục giống hệt lần đầu. Lời gọi loa giả lập giảm từ 11 xuống 0 do tắt tự phát. Đây là chốt dự phòng trong mã thử Windows, chưa chứng minh mục tiêu không phát sai khi bật loa tự động. Tập kiểm định chỉ được tính một lần.

## Thử cải thiện mốc đổi người trên tập phát triển

Đã chạy [phương án căn lại biên giọng theo năng lượng](../../src/speaker_r4/detector_onset.py) trên toàn bộ 2.000 WAV đổi người của PT. Sai số tuyệt đối trung vị trên các biên khớp giảm từ 44 xuống 18 ms. Số biên khớp tăng từ 4.541 lên 4.545 trên 5.440 biên. Số tệp đủ toàn bộ biên vẫn là 1.386/2.000. Chi phí xử lý bổ sung ở p95 là 3,15 ms trên laptop, chưa tính suy luận chính. Chưa đưa thay đổi này vào bộ phát hiện mặc định hoặc chấm lại trên KD.

## Phương pháp và giới hạn

- Bộ phát hiện [ONNX pyannote-segmentation-3.0](../../models/speaker_r4/README.md) nhận PCM. Không cấp nội dung, vai người nói, tên kịch bản hay mốc nhãn cho mô hình. Chưa tách nguồn hoặc nhận diện người quay lại xuyên cửa sổ.
- Áp dụng [quy tắc R4](SPEAKER_R4_PLAN.md) đã định trước. Mỗi biên đổi người so với đầu lượt kế tiếp, sai số tối đa ±100 ms. Ghép một đối một. Mỗi tệp T phải khớp đủ các biên. Mỗi khoảng chồng phải đạt tỷ số giao trên hợp theo thời gian ≥0,5. Gộp các khoảng liền nhau có ít nhất hai giọng, kể cả khi chuyển từ hai lên ba giọng. Nhóm X đo chồng tiếng, chưa chấm nhận dạng người thứ ba. Phần dự đoán dư được ghi riêng.
- Tệp một người có bất kỳ báo động hoặc lỗi nào được tính báo nhầm. Tệp đa giọng lỗi được tính trượt. Lấy mẫu lại theo nhóm 2.000 lần, hạt giống 211. Với 10 nhóm KD giọng tổng hợp, các khoảng trên chỉ mô tả độ dao động nội bộ.
- Chạy ngoại tuyến trên Windows, AMD Ryzen 5 5500U, Python 3.12.14, ONNX Runtime 1.30.0 và 4 luồng xử lý tệp đồng thời. Trên KD, riêng bước suy luận trọn WAV có p50 322,4 ms và p95 473,8 ms. Số này phụ thuộc độ dài WAV và tải máy. Không so với mốc tăng thêm 150 ms trên RB3.
- Không thay đổi ngưỡng hoặc mô hình sau khi xem KD để tính lại điểm chính thức. Dùng PT cho vòng phát triển kế tiếp. Cần kiểm định mới bằng hội thoại người thật, micro riêng đồng bộ khi đánh giá tách giọng và phép đo trên RB3 đến màn hình cùng loa.

## Tái lập

Đặt nhãn tại `tmp/speaker-r4/groundtruth.json` và các WAV gốc trong `tmp/speaker-r4/wavs`. Mở PowerShell từ thư mục `research`. Dùng tên kết quả mới để tách các lượt thử.

```powershell
$py = '.\.venv\Scripts\python.exe'
$data = 'tmp/speaker-r4'
& $py -m pytest -q tests/test_r4_detector.py tests/test_score_speaker_r4.py tests/test_r4_detector_onset.py
& $py scripts/benchmark_speaker_r4.py $data "$data/recheck.jsonl" --workers 4
& $py scripts/score_speaker_r4.py "$data/groundtruth.json" "$data/recheck.jsonl" "$data/recheck.json"
& $py scripts/eval_speaker_r4_onset.py $data "$data/recheck.jsonl"
```

Báo cáo chi tiết lưu trên máy kèm mã băm nhãn, mô hình, mã suy luận, mã chấm và kết quả theo tệp. Trường `positive` trong nhóm một người là số báo nhầm. Trong nhóm đổi lượt và nói đè, đó là số tệp khớp đủ. Dữ liệu gốc và nhật ký chi tiết chỉ giữ trên máy.

## Thử Hội thoại trên Windows

Chương trình [chạy thử R4](../../scripts/run_speaker_r4_trial.py) dùng môi trường Python của ứng dụng ở trên `research` một cấp. Chạy lệnh đầu để kiểm tra 7 WAV tiếng Việt từ PT. Lệnh thứ hai mở dịch vụ cục bộ để thử giao diện với 7 WAV thay đầu vào micro, tắt phát âm và chỉ lắng nghe trên máy này.

```powershell
& .\.venv\Scripts\python.exe scripts/run_speaker_r4_trial.py
& .\.venv\Scripts\python.exe scripts/run_speaker_r4_trial.py --serve
```

Mở [bản thử cục bộ](http://127.0.0.1:8766/) khi dịch vụ chạy, chọn **Dịch → Hội thoại** và bấm **Bắt đầu nghe**. Chọn **Dừng** khi đã nghe hết mẫu và dùng Ctrl+C để kết thúc chương trình. Tệp dùng thử được tạo tạm, không tính thêm giờ thử nghiệm. Toàn bộ biến môi trường chỉ áp dụng cho tiến trình thử. Bản Sign và dịch vụ đang dùng ở cổng 8765 giữ nguyên.

Trong lần khởi động lạnh đầu tiên của công cụ, một mẫu vượt thời hạn 2 giây và bị chặn. Công cụ đã chuyển bước nạp thư viện ONNX ra trước lần kiểm tra đầu tiên. Vẫn cần đo khởi động lạnh trên bo thật. Sự cố này thuộc phép thử tích hợp riêng, tách khỏi lần chấm 8.000 WAV không đặt thời hạn trên từng tệp.
