# MediVoice Edge 2.1.3 · Chữ → Kí và bản quay riêng

## Hai danh mục độc lập

- **Giao tiếp và Tập kí** giữ nguyên bộ nhận diện 131 nhãn VSL và 157 nhãn ASL. Việc nhập thêm video phục vụ chiều chữ không thay đổi hai mô hình này.
- **Chữ → Kí** chỉ dùng video người thật đã được duyệt. Nhập tiếng Việt cho VSL. ASL sẽ nhận tiếng Anh khi có video. Đây là cách tra từ hoặc cụm từ theo thứ tự nhập và đánh vần từ lạ, chưa chuyển trọn ngữ pháp của từng ngôn ngữ kí hiệu. Mô tả từng bước được ước lượng từ dữ liệu động tác có thể thiếu nét tay hay biểu cảm. Cần người dùng ngôn ngữ kí hiệu kiểm chứng trước khi dùng rộng rãi.
- Bản quay riêng gồm 1.087 mục VSL và 392 mục ASL có hướng dẫn bằng chữ. Bản thường đã có 178 video VSL và 356 ảnh. Còn 909 mục VSL và 392 mục ASL cần quay video. Các gợi nghĩa tiếng Việt dùng để tra cứu.
- Ở **Cài đặt → Chữ → Kí hiệu**, chọn bộ riêng cho chiều nhập, tốc độ, đánh vần, soi gương và lặp. Khi gặp phần chưa thể hiện đầy đủ, kiểm tra phần bị thiếu trước khi tự bấm phát. VSL chưa có số 0 đứng riêng. Các số không thể hiện trọn vẹn và dấu thập phân sẽ được báo thiếu.
- Không dùng ứng dụng thay cho phiên dịch viên trong tình huống cần xác nhận nội dung.

## Thử video mới trong Chữ → Kí

Chọn **Việt → VSL**. Nhập **Đau bụng, đơn thuốc** rồi bấm **Phát kí hiệu**. Hai video sẽ phát lần lượt. Tên kí hiệu nằm trên khung hình và lời hướng dẫn nằm bên dưới để thấy trọn hai tay.

47 mục mới đều dùng video chính thức. Có thể tra cứu **Kí tên** bằng **Ký tên** và **Nhà vệ sinh** bằng **nha ve sinh**. Bản quay dùng cùng video khi xem lại hướng dẫn. Các bản gốc, dữ liệu bàn tay và lượt quay dự phòng được lưu riêng.

## Quay một động tác trên Windows

1. Mở **Run_MediVoice_Quay_Ki_Hieu.bat** trong thư mục ứng dụng đã cài. Chế độ quay dùng cổng 8766. Bản thường dùng cổng 8765.
2. Mở **Danh mục**, chọn VSL hoặc ASL, lọc **Cần quay**. Có thể tìm không dấu. Nên bắt đầu với **VSL → Bệnh viện** còn 26 mục thiếu video gốc. Xem sổ tay tại [SO_TAY_QUAY_KI_HIEU.html](sign_basic/SO_TAY_QUAY_KI_HIEU.html).
3. Đặt máy cố định ngang ngực hoặc ngang mắt. Chọn phông đơn giản và ánh sáng đều. Đứng đủ xa để thấy cả đầu, thân trên, khuỷu tay và hai bàn tay suốt động tác. Tránh để người khác xuất hiện trong khung.
4. Xem video nếu có, đọc từng bước, kiểm tra tay thuận, hướng lòng bàn tay, điểm đặt tay và nét mặt. Nếu mẫu không rõ, ưu tiên cách kí đã được người sử dụng VSL hoặc ASL xác nhận. Có thể quay nhiều biến thể bằng các lượt riêng.
5. Bật camera, điền tên hoặc mã người kí và xác nhận đồng ý. Nhấn **Quay** hoặc **Space**, giữ tư thế đầu khoảng nửa giây, làm trọn một động tác ở tốc độ tự nhiên, giữ tư thế cuối nửa giây rồi nhấn **Kết thúc** hoặc **Space**. Mỗi lượt tối đa 30 giây. Thực hiện đúng động tác đang chọn, tránh đọc thêm câu hoặc ghép hai mục.
6. Bấm **Xem lại**. Nếu ra ngoài khung hoặc tay bị che, quay thêm một lượt. Phần mềm đánh số tăng dần, giữ các lần quay trước. Chọn **Mục chưa quay** để đi tiếp. Lọc **Đã quay** để kiểm tra tiến độ.
7. Giữ nguyên toàn bộ thư mục **MediVoice_Quay_Ki_Hieu** cạnh thư mục ứng dụng, hoặc thư mục do MEDIVOICE_SIGN_RECORDINGS chỉ định. Mỗi lượt có video không tiếng và JSON cùng tên trong VSL hoặc ASL, kèm danh sách chung **danh-sach-lan-quay.csv**. Sao lưu cả thư mục sau mỗi buổi. Video chưa duyệt luôn ở máy.

## Bàn giao qua Drive

Tải nguyên thư mục **MediVoice_Quay_Ki_Hieu** lên Drive và gửi đường dẫn cho người phụ trách tích hợp. Không cần đổi tên, bỏ dấu hoặc chọn lại số lần. Nếu muốn ưu tiên một lượt cụ thể, ghi tên kí hiệu và số lần vào ghi chú riêng. Giữ các lượt thử để có thể so sánh chất lượng. Chỉ chia sẻ trong nhóm có quyền xem.

## Đưa bản quay đã duyệt vào chiều chữ

Trên Windows hoặc RB3, tạo **data/sign_videos** dưới thư mục chạy ứng dụng. Chỉ sao chép những lượt đã xem và chọn. Giữ lại toàn bộ bản gốc. Với VSL, đặt tên bản sao trùng tên mục, ví dụ **Đau bụng.webm**, rồi mở lại Chữ → Kí. Với ASL, đặt video đã chọn trong thư mục **asl** bên dưới và khai báo **manifest.json** ở data/sign_videos.

```json
{
  "entries": [
    {"pack": "asl", "label": "doctor", "file": "asl/doctor.webm"},
    {"pack": "vsl", "label": "Đau bụng", "file": "Đau bụng.webm", "aliases": ["bụng đau"]}
  ]
}
```

Để đưa video đã duyệt vào các bộ cài, chuẩn hóa H.264 MP4 và ảnh đại diện, đăng ký tại **web/public/ki-hieu-vsl/extra.json** bằng nhãn chính xác và trường **pack** tương ứng. Sau đó dựng lại tài nguyên của từng nền tảng. Giữ **index.json** và danh sách nhãn camera nguyên trạng. Chỉ công bố video khi người kí cho phép. Chỉ đưa video đã duyệt và hai ảnh minh họa vào thư viện công khai.
