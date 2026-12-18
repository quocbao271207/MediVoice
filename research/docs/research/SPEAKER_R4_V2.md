# MediVoice R4 · Kết luận vòng 2

**18/12/2026 · Chọn 2B làm mốc nghiên cứu. Giữ v2.1.1 cho sử dụng thực tế.**

2B giảm 21 báo nhầm trên 800 câu đơn so với 2A và giữ nguyên số ca đổi người đúng. Đổi lại, 2B mất một cảnh báo nói đè dài 226 ms trong câu về liều lượng. Kiểm tra văn bản giữ lại ca đó ở cả hai phép thử ngoại tuyến. 2A vẫn được lưu để đối chiếu khi ưu tiên phát hiện sớm. Cả hai bản còn thiếu độ chính xác, còn một ca nhạy cảm lọt và chưa được đo trên RB3. R4 mặc định tắt.

## Kết quả cùng 1.600 WAV

| Chỉ tiêu | Bản 1 | 2A | 2B | Mục tiêu |
|---|---:|---:|---:|---|
| Định vị nói đè | 286/400 | 315/400 | **314/400 · 78,50%** | ≥380, thiếu 66 |
| Đủ các lần đổi người | 285/400 | 355/400 | **355/400 · 88,75%** | ≥380, thiếu 25 |
| Báo nhầm trên câu đơn | 30/800 | 30/800 | **9/800 · 1,125%** | ≤20, đạt trên bộ phát hiện ngoại tuyến |
| Độ trễ p95 tăng trên RB3 | Chưa đo | Chưa đo | Chưa đo | ≤150 ms cho từng đầu ra |
| Tự phát sai bản dịch gộp nhạy cảm | Chưa đo | Chưa đo | Chưa đo | 0 trên loa thật |

Đây là 9 giờ 53 phút 26 giây âm thanh tổng hợp trong [kho 8.000 WAV](SPEAKER_R4_RESULTS.md). Không cộng lại số giờ khi chạy nhiều bản. Hai ứng viên đều đọc lại 1.600 WAV gốc, so SHA-256, không có lỗi suy luận. Đầu vào bộ phát hiện chỉ có âm thanh. Số báo nhầm chưa tính hết tác động của nhận dạng văn bản, gián đoạn thiết bị hoặc quá hạn khi ứng dụng chịu tải.

Dùng [quy tắc đã định](SPEAKER_R4_PLAN.md). Mỗi khoảng nói đè phải có tỷ số giao trên hợp theo thời gian ≥0,5. Mỗi tệp đổi người phải khớp đủ các biên trong ±100 ms so với đầu lượt kế tiếp. Ghép một đối một và thống kê riêng dự đoán dư. 2B khớp 913/960 biên (95,10%) với 75 biên dư, vẫn chỉ có 355/400 tệp đủ biên. Ở nhóm nói đè có 62 khoảng dự đoán dư. Cảnh báo chung và yêu cầu xác nhận không được tính là định vị đúng.

## Nói đè ngắn và đổi người liên tục

| Tình huống | Bản 1 | 2A | 2B |
|---|---:|---:|---:|
| Nói đè 1–99 ms | 2/53 | 14/53 | 14/53 |
| 100–199 ms | 14/53 | 30/53 | 30/53 |
| 200–299 ms | 39/54 | 44/54 | 43/54 |
| **Tất cả dưới 300 ms** | **55/160** | **88/160** | **87/160** |
| Hai người nối lượt dưới 100 ms | 97/120 | 101/120 | 101/120 |
| Khoảng nghỉ 100–400 ms | 106/120 | 118/120 | 118/120 |
| Hai người luân phiên sáu lượt | 72/120 | 107/120 | 107/120 |
| Ba người theo thứ tự A → B → C → A | 10/40 | 29/40 | 29/40 |

Trong 86 tệp nói đè chưa đạt, 73 tệp có phần chồng dưới 300 ms. Ba nhóm còn lại đạt 227/240, giảm 4 ca so với bản 1. Riêng các tệp chỉ có một giọng, 7/9 báo nhầm còn lại thuộc S4.

## 11 ca nhạy cảm và kiểm tra mở rộng

| Hành động trên 300 WAV nhạy cảm | 2A | 2B |
|---|---:|---:|
| Giữ bằng âm thanh trong 11 ca lọt trước đây | 7 | 6 |
| Giữ thêm bằng văn bản trong 11 ca đó | 3 | 4 |
| Còn lọt trong 11 ca đó | 1 | 1 |
| Trong 289 ca từng giữ, nay cần văn bản giữ lại | 4 | 4 |
| Tổng giữ bằng âm thanh | 292 | 291 |
| Tổng giữ thêm bằng văn bản | 7 | 8 |
| Còn lọt sau hai bước ngoại tuyến | **1/300** | **1/300** |

- **6984.wav** thuộc nhóm liều lượng theo nhãn chuẩn. Cả bộ phát hiện và bước kiểm tra văn bản đều cho qua. **5966.wav** là cảnh báo 2B mất so với 2A, cả hai đoạn nhận dạng của ca này đều có cảnh báo xung đột liều.
- 291 lượt bị giữ bằng âm thanh gồm mọi cảnh báo. Trong đó 256/300 tệp đạt quy tắc định vị đúng. Chạy riêng đường xử lý WAV của ứng dụng Windows cho kết quả khớp bộ phát hiện, không có quá hạn. Lần chạy cùng tác vụ nặng trước đó có 23 lượt quá hạn. Các lượt này được giữ để yêu cầu nói lại và không được tính là nhận diện đúng.
- Phép thử ứng dụng dùng mô phỏng cho nhận dạng lời, dịch và phát âm sau bộ chặn. Trong thử nghiệm tách biệt, 9 WAV lọt đều dài hơn 15 giây. Dùng GIPformer và Parakeet thật để nhận dạng cả tệp với giới hạn 30 giây, rồi kiểm tra nội dung trước bước dịch. Bốn cảnh báo xung đột liều, ba cảnh báo tên thuốc, một cảnh báo trạng thái. Không lưu lời nhận dạng trong gói.
- Thử độc lập chia 9 WAV thành 18 đoạn gối nhau, mỗi đoạn dài 10,415–13,488 giây. Kết quả giữ cùng 8/9 ca. Phép chia này chưa tích hợp vào luồng trực tiếp. Không có kết quả dịch hoặc âm thanh loa thật. Chế độ thử yêu cầu xác nhận thủ công và không tự đọc qua luồng kiểm tra hàng loạt, nên không thể suy ra tỷ lệ tự phát sai.

## Phạm vi kỹ thuật và khả năng lặp lại

2A dùng một lần phân đoạn pyannote, các mô hình đối chiếu đặc trưng giọng quanh điểm đổi lượt, mạng tích chập để căn lại khoảng nói đè ngắn và bộ quét bổ sung. 2B chỉ loại cảnh báo do riêng bộ quét tạo ra khi cả phân đoạn gốc và bộ đổi lượt đều không có dấu hiệu. Đối chiếu toàn bộ đầu ra cho thấy 22 tệp thay đổi, gồm 21 câu đơn và 1 ca nói đè. Không đổi trọng số giữa 2A và 2B.

Các mô hình bổ sung dùng nhóm phát triển P01–P32. Trên 1.280 WAV P33–P40, 2A đạt 522/560 nói đè, 380/400 đổi người, báo nhầm 4/320. Khi sử dụng lại kết quả phân đoạn ban đầu trên cùng 1.280 WAV, 2B đạt 519/560 nói đè, 380/400 đổi người, báo nhầm 4/320. Nội dung câu chuẩn có lặp giữa các nhóm phát triển. 2B được sửa sau khi đã xem lỗi trên tập KD nên kết quả KD là kết quả hồi quy. Cần tập mới có hội thoại thật để đánh giá độc lập.

Đã qua 70 kiểm thử phía Onevoice và 130 phía ứng dụng. Một kiểm thử riêng cho Linux được bỏ qua trên Windows. Kiểm tra nhanh qua ứng dụng với bảy WAV phát triển ở bảy nhóm cho đủ bảy phản hồi hợp lệ. Chưa kết nối được RB3 để đo chênh lệch p95 đến lúc hiển thị và lúc âm đầu tiên thực sự phát so với v2.1.1. Không dùng thời gian chạy trên Windows để thay số đo này.

Để thử trên máy mới, xem [hướng dẫn R4](../../README.md). Báo cáo chi tiết và kho kiểm định được lưu riêng.
