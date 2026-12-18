# Đo Marian và nhận diện ký hiệu Việt chạy đồng thời

**Kết luận ngày 14/12/2026.** Trên CPU Windows, chạy song song giúp hoàn tất cả hai tác vụ sớm hơn. Riêng bộ phân loại ký hiệu Việt (VSL) lại mất nhiều thời gian hơn. Vì thế hãy giữ ưu tiên cho thao tác đang tương tác trực tiếp và đo lại trên RB3 trước khi bật song song trong ứng dụng.

Phép thử dùng một đầu vào cố định của encoder Marian Việt → Anh và bốn đoạn đặc trưng bàn tay, tư thế đã trích sẵn. Bộ phân loại VSL nhận tensor `[1,32,160]`, trả về 1.084 điểm số. Không mở camera, micro hay mạng. Thời gian chưa gồm trích đặc trưng hình ảnh, nhận giọng, giải mã bản dịch, kiểm tra an toàn hay tổng hợp giọng. Bản thi dùng VinAI CTranslate2 cho Việt ↔ Anh. Marian chỉ là mô hình thử tải độc lập.

## Đã đo trên CPU Windows x64

Mỗi dòng gồm 100 lượt tuần tự và 100 lượt đồng thời, đổi thứ tự sau mỗi cặp, bỏ bốn lượt làm nóng mỗi chế độ. ONNX Runtime 1.30.0, một luồng nội bộ cho mỗi mô hình. Đơn vị ms. Các liên kết mở mẫu đo trên máy phát triển.

| Encoder | p50 cả hai, tuần tự → đồng thời | p95 cả hai | p95 riêng VSL | p95 riêng Marian |
|---|---:|---:|---:|---:|
| [FP32](../../data/reports/mt_sign_20261214/windows_cpu_fp32.json) | 50,18 → 40,52 | 61,91 → 47,70 | 15,69 → 17,26 | 47,44 → 47,36 |
| [W8A8 lần 1](../../data/reports/mt_sign_20261214/windows_cpu_qdq.json) | 33,71 → 29,46 | 38,88 → 33,60 | 11,00 → 14,03 | 28,07 → 33,15 |
| [W8A8 lần 2](../../data/reports/mt_sign_20261214/windows_cpu_qdq_repeat.json) | 38,04 → 29,69 | 48,53 → 37,20 | 12,85 → 14,81 | 34,81 → 36,92 |

Tải nền của máy có thể thay đổi giữa các lần đo. So sánh hai chế độ trong cùng dòng. Cả ba lần đều ghi nhận khoảng gọi suy luận giao nhau ở 100/100 lượt song song. Thời gian hoàn tất cả hai ở p95 giảm 23,0% với FP32 và 13,6–23,3% với W8A8. Các số này chỉ phản ánh hai tác vụ thử tải trên CPU.

**Giới hạn chất lượng.** Bản W8A8 dùng đúng một mẫu để hiệu chuẩn và thử chạy. Độ tương đồng cosine so với đầu ra FP32 chỉ đạt 0,95387 trên chính mẫu ấy. Không đưa bản thử này vào quy trình dịch. Bốn đoạn VSL kiểm tra tính nhất quán khi chạy song song, chưa đo độ chính xác nhận dạng. Mỗi lượt phải giữ nguyên lớp VSL cao nhất và cosine của cả hai đầu ra phải đạt 0,99 so với CPU chạy **cùng tệp mô hình**. Đây là tiêu chí phát hiện sai lệch khi thử tải. Báo cáo luôn giữ `promotion_allowed=false`.

## Chạy lại từ thư mục gốc Onevoice

Trong PowerShell, dùng thư mục ứng dụng có sẵn `models/sign/vsl.onnx` và `web/tests/fixtures/sign_parity.json`. Mỗi lần lưu báo cáo cần chọn tên tệp mới. Bỏ `--output` để chỉ xem tóm tắt.

```powershell
$app = (Resolve-Path '..').Path
$qdq = 'models/aihub/mt_exports/marian_vi2en/marian_probe.qdq.onnx'
.venv\Scripts\python.exe -m scripts.field_testing.benchmark_mt_sign --app $app --runs 100
if (-not (Test-Path -LiteralPath $qdq)) {
    .venv-aihub-models\Scripts\python.exe -m scripts.field_testing.prepare_marian_qdq --output $qdq
}
.venv\Scripts\python.exe -m scripts.field_testing.benchmark_mt_sign --app $app --qdq $qdq --runs 100 --output data/reports/mt_sign_cpu_new.json
```

Bước chuẩn bị đã chạy trong môi trường ONNX 1.18.0, ONNX Runtime 1.22.1. Bản QDQ 19.151.091 byte nằm ở đường dẫn trên. Tệp ONNX và báo cáo đo nằm cục bộ, được Git bỏ qua. Mã SHA-256 của hai mô hình, hai đầu vào và tensor tham chiếu nằm trong báo cáo JSON. Mô hình và bộ thử phải lấy từ nguồn nội bộ đã xác minh.

## Thử NPU và GPU trên RB3 Gen 2

Bộ thử mang sang bo đã được tạo ở `dist/rb3_mt_sign_qnn`. Có thể chép riêng thư mục này. Tệp đặc trưng đã bỏ mốc bàn tay và tư thế gốc. Không cần cài PyTorch, ONNX, ứng dụng dịch, hoặc tải dữ liệu trên bo. Để dựng lại từ Windows, chọn một thư mục mới.

```powershell
.venv\Scripts\python.exe -m scripts.field_testing.build_rb3_mt_sign --app $app --output dist/rb3_mt_sign_new
```

Để thử CPU, dùng Python 3.10 trở lên đã có NumPy và ONNX Runtime. Để thử gói QNN đã chuẩn bị, dùng môi trường riêng Python 3.12 Linux ARM64 với NumPy, ONNX Runtime 1.31.1 và onnxruntime-qnn 2.7.0. Khởi tạo đường dẫn thư viện QAIRT theo hướng dẫn của bộ cài QNN trước khi chạy. Chương trình hỗ trợ cả [QNN cài qua plugin](https://github.com/onnxruntime/onnxruntime-qnn/blob/main/docs/execution_providers/QNN-ExecutionProvider.md) lẫn [QNN tích hợp sẵn](https://onnxruntime.ai/docs/execution-providers/QNN-ExecutionProvider.html).

Mở terminal tại thư mục chứa `run.py`. Chọn tên tệp kết quả mới trên ổ Linux hỗ trợ hard link. Kiểm tra SHA-256 chỉ cần thư viện chuẩn Python.

```bash
python3 run.py --verify-only
python3 run.py --runs 4
python3 run.py --qnn --runs 40 --output "$HOME/rb3_mt_sign_01.json"
```

Chương trình đo CPU trước, kiểm tra định danh QCS6490 qua device tree và ghi SoC ID khi sysfs có sẵn. Mỗi cấu hình chạy trong tiến trình riêng với thời hạn chờ kết quả 90 giây cộng một giây mỗi lượt. Các phiên QNN cấm tự chuyển phép tính sang CPU. Nếu một bộ tăng tốc lỗi, cấu hình độc lập còn lại vẫn được thử.

| Khóa báo cáo | Marian | VSL |
|---|---|---|
| `cpu` | CPU | CPU |
| `htp_mt_cpu_vsl` | NPU | CPU |
| `cpu_mt_gpu_vsl` | CPU | GPU |
| `htp_mt_gpu_vsl` | NPU | GPU |

Mã thoát 2 khi có `--qnn` cho biết chỉ có CPU (`cpu_fallback`) hoặc đã đo được một số cấu hình (`partial`). Xem `qnn_failure` hoặc `qnn_failures` và log ONNX Runtime để chẩn đoán. `qnn_status=completed` cho biết cả ba cấu hình tăng tốc đã chạy và đạt kiểm tra đầu ra. `host_overlap_ms` chỉ ghi giao nhau giữa các lệnh gọi từ máy chủ. Cần đối chiếu với dấu thời gian thực thi trên thiết bị để xác nhận hai bộ tăng tốc xử lý đồng thời.

Trước khi thay đổi ứng dụng, đo thêm thời gian đến khung hình phản hồi, thời gian tới âm dịch đầu tiên, RAM, công suất và nhiệt trong phiên 30 phút với luồng thực. Nếu VSL tụt tốc, thử chỉ nhận khung mới nhất trong lúc bận. Giữ nguyên cổng kiểm tra bản dịch. Dùng bộ kiểm thử độc lập để đánh giá lại sau hiệu chuẩn và đo trên bo theo quy trình `scripts/capture_qcs6490_runtime.py`.
