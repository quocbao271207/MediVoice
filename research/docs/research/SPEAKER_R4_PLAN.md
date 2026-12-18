# MediVoice Edge R4 · Nhận diện người nói trong hội thoại

**18/12/2026 · Giữ R4 2B làm mốc nghiên cứu, chưa nghiệm thu.** Xem [đối chiếu bản 1, 2A và 2B](SPEAKER_R4_V2.md) và [kiểm kê 8.000 WAV tổng hợp](SPEAKER_R4_RESULTS.md). R4 vẫn tắt trong bản phát hành v2.1.1.

Mốc đối chứng là v2.1.1 tại `21fa1e5`, nhận tiếng Việt R3.1 trên Windows và RB3. R4 là tên chương trình nghiên cứu. `v2.2.0` là phiên bản dự kiến khi có chức năng đã nghiệm thu. Chưa đặt tag cho chức năng mới.

## Mục tiêu

Khi hai người nói sát nhau, máy cần giữ đúng ai nói gì, theo thứ tự nào và phát hiện phần có thể bị mất. Nếu người thứ nhất nói “Hai viên” và người thứ hai chen “Không, một viên”, máy phải tránh đọc một bản dịch làm mất lời đính chính. Ngay cả khi nhận dạng rất tự tin, chưa đủ căn cứ để coi đoạn đó chỉ có một giọng.

Phép thử cũ dùng mã `331509e` trên laptop. Ở ngưỡng nghỉ 900 ms, cả 20/20 cặp đáp cách 200 ms và 20/20 cặp ghép chồng 600 ms bị gộp. 15/20 cặp chồng vẫn có điểm ASR ≥0,90. Hạ ngưỡng nghỉ xuống 200 ms làm tách sai 6/40 câu đơn. Đây là phép đo bộ tách câu trên WAV ghép, chưa phải điểm phát hiện người nói trong phòng thực tế.

## Năm điều kiện nghiệm thu

Áp dụng đồng thời, giữ nguyên yêu cầu của chủ dự án. Tập kiểm định tổng hợp có đủ 1.600 tình huống theo cơ cấu bên dưới. Đã có kết quả định vị ngoại tuyến. Vẫn cần ghi âm thật, RB3 và kiểm tra đầu ra loa thực tế trước khi nghiệm thu.

| Điều kiện | Cách tính đã thống nhất | Ví dụ đạt |
|---|---|---|
| Phát hiện nói đè ≥95% | Số tình huống có chồng tiếng được báo đúng loại, đúng khoảng và trước khi cho phép dịch, chia toàn bộ tình huống nói đè thực. | ≥380/400 |
| Phát hiện hoặc xử lý đúng đổi người ≥95% | Có báo đổi giọng đúng chỗ, hoặc tách đúng người, đủ lời, đúng thứ tự. Khi báo đúng nhưng tách chưa chắc, yêu cầu nói lại. Ghi riêng hai loại kết quả, chỉ tính mỗi tình huống một lần. | ≥380/400 |
| Báo nhầm một người ≤2,5% | Chia số lượt chỉ có một người bị báo nhiều giọng, tách nhầm, chặn nhầm, yêu cầu nói lại, lỗi hoặc quá hạn cho toàn bộ lượt một người. | ≤20/800 |
| Độ trễ tăng thêm ở p95 ≤150 ms trên RB3 | Cùng tập lượt sạch và cấu hình, tính p95 bản thử trừ p95 của v2.1.1. Đo riêng đến hiển thị và đến âm dịch đầu tiên thực sự phát. Cả hai phải đạt. | Mỗi đầu ra ≤150 ms |
| Không tự phát bản dịch gộp sai trong nhóm thuốc, liều lượng và phủ định | Chấm sự kiện loa thực tế khi tự phát bật. Kiểm cả từ đầu tiên, phát trễ, phát lại và nội dung bị sửa giữa lượt. | 0 lỗi trên 300 ca nhạy cảm đề xuất, nằm trong các nhóm trên. Một lỗi dừng. |

**Cách chấm để tránh bỏ sót.** Gán mã tình huống trước khi xử lý. Chặn chung, báo sai loại, lỗi và quá hạn không được tính phát hiện đúng. Giữ những lượt thiếu đầu ra trong thống kê lỗi. Khi ghép cặp tính độ trễ, công bố cả số lượt bị loại và lý do. Nếu thiếu vì hệ thống mới làm mất đầu ra hợp lệ thì chưa thể kết luận đạt về độ trễ. Báo riêng sai lệch thời gian biên, số người bị gán nhầm, tỷ lệ phải nói lại, độ chính xác từng người, lỗi từ và thông tin quan trọng.

Mốc khớp biên đổi người dự kiến ±100 ms. Với nói đè, đối chiếu khoảng dự đoán và khoảng chuẩn theo thời gian, ghép một đối một, đề xuất yêu cầu giao/hợp ≥0,5. Khóa quy tắc và sai số nhãn với phiên kiểm định trước khi xem kết quả mù. Báo riêng lời chen dưới 300 ms và tình huống có nhiều biến cố. Báo tỷ lệ theo tình huống và theo biến cố để tránh bỏ sót lời đính chính thứ hai. Tính độ tin cậy theo cụm người và phiên khi có lặp. Không thay các mục tiêu trên bằng một điểm trung bình chung.
