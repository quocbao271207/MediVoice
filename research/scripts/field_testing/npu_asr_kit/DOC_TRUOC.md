# Thử encoder nhận giọng tiếng Việt trên NPU của RB3

Đây là gói thử, chưa thay đổi ứng dụng. Ứng dụng hiện chạy gipformer int8 (lượng tử hóa động) trên CPU qua sherpa-onnx. NPU Hexagon V68 không chạy được dạng này. Gói này có hai bản encoder đã chuyển sang dạng QDQ tĩnh, đầu vào cố định 1000 khung (10 giây):

| Tệp | Lượng tử hóa | Ghi chú |
|---|---|---|
| `encoder_f1000.a16w8_mm8.qdq.onnx` | trọng số 8 bit, activation 16 bit, MatMul giữa hai activation 8 bit | Cách SEASALT và VNU dùng trên QCS6490 |
| `encoder_f1000.a8w8.qdq.onnx` | 8 bit toàn bộ | Dự phòng nếu HTP từ chối bản 16 bit |

Cả hai được tạo trên laptop từ chính tệp `encoder.int8.onnx` của ứng dụng, không tải thêm gì. Bước hiệu chuẩn dùng 24 câu tiếng Việt của tập vi_zh và vi_ko. Bước đánh giá dùng 40 câu của tập vi_to_en, tách riêng với dữ liệu hiệu chuẩn.

Hai bước sửa đồ thị quyết định chất lượng:

- Bỏ phần đệm rỗng trong các khối giảm mẫu. Với 1000 khung, mọi tầng chia hết nên phần đệm có độ dài 0, nhưng bộ lượng tử hóa lại biến nó thành 1 khung.
- Viết lại 84 hàm Swoosh từ `Log(1 + Exp(z))` sang `Relu(z) + Log(1 + Exp(−|z|))`. Hai dạng bằng nhau về toán học, nhưng dạng cũ có `Exp` lên tới 2 × 10²⁰ trên giọng thật nên không lượng tử hóa được.

**Đo trên CPU laptop ngày 14/12/2026** (mô phỏng QDQ, chưa phải NPU):

| Bản | Cosine trung bình | Câu trùng bản ứng dụng | CER so với ứng dụng |
|---|---:|---:|---:|
| Số thực cố định | 0,9996 | 40/40 | 0% |
| A16W8, MatMul 8 bit | 0,975 | 39/40 | 0,04% |
| A8W8 | 0,965 | 37/40 | 0,37% |
| A16W8 trước khi sửa Swoosh | 0,59 | 24/40 | 5,9% |

## Chạy

Chép cả thư mục này vào bo, mở terminal tại đó và chạy:

```bash
bash chay_tren_bo.sh
```

Với mỗi bản, chương trình mở phiên HTP với tùy chọn cấm chạy dự phòng trên CPU, nên phiên mở được nghĩa là toàn bộ encoder chạy trên NPU. Sau đó nó so với bản int8 của ứng dụng chạy trên CPU của bo:

- `cosine_min`, `cosine_mean`: độ giống của đầu ra encoder.
- `same_transcript`: số câu giải mã tham lam ra đúng như bản ứng dụng.
- `cer_vs_app_mean`: tỷ lệ lỗi ký tự so với bản ứng dụng.
- `p50_ms`, `p95_ms`: thời gian encoder. Dòng `encoder.int8.onnx (app, dynamic shape)` là thời gian CPU hiện tại trên cùng câu.

Chỉ đưa vào ứng dụng khi câu nhận dạng gần như trùng khớp và encoder nhanh hơn rõ rệt. Bước tiếp theo khi đó là ghép encoder NPU với beam search và từ điển tên thuốc trên CPU.

## Công cụ đi kèm

- `asr_encoder_htp.py`: trích fbank, dựng, so khớp (`features`, `build`, `parity`).
- `qnn_doctor.py`: liệt kê thiết bị QNN và thử mở phiên NPU/GPU cho một mô hình bất kỳ.
- `qnn_gpu_try.py`: thử backend GPU Adreno. Ngày 14/12, plugin không đăng ký thiết bị GPU trên bo.
