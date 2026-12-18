# RB3 · Thu và xuất log âm thanh cho BGK

Gói bổ sung này dùng cho **RB3 đã cài MediVoice Field Testing**. Giải nén toàn bộ vào thư mục hiện có `~/medivoice` để cập nhật `scripts/field_testing`, `src/eval` và `src/web`, sau đó mở lại ứng dụng. Với bo mới, làm theo hướng dẫn trong thư mục `RB3_Cai_moi`.

**Trong giao diện MediVoice**, mở **Eval Mode → Log âm thanh**, chọn **Tạo phiên mới**, chọn chiều dịch rồi bấm **Thu một lượt**. Nói vào mic cắm trên bo. Trong cùng màn hình có thể nghe lại riêng tiếng mic và bản dịch theo mã lượt. Bấm **Tải ZIP của phiên** để lưu bản bàn giao trên laptop đang mở trình duyệt.

**Dùng dòng lệnh qua SSH**

1. Cắm mic và loa vào RB3. Dừng app/panel đang chạy bằng **Ctrl+C** trong cửa sổ launcher. Từ laptop mở `ssh rb3`, rồi chạy trên bo:

   ```bash
   cd ~/medivoice
   bash scripts/field_testing/run_eval_board.sh --mic logs/eval vi2en
   ```

2. Dùng `vi2en` cho chiều Việt → Anh, `en2vi` cho chiều Anh → Việt. Khi được nhắc, nhấn **Enter**, nói vào mic rồi dừng ở cuối câu. Chờ loa đọc xong bản dịch. Nhập `q` rồi nhấn **Enter** giữa hai lượt để đóng phiên.
3. Dùng `ls -dt logs/eval/session_*` để xem tên thư mục phiên. Thay `TEN_THU_MUC_PHIEN` bằng tên vừa ghi và xuất ZIP:

   ```bash
   bash scripts/field_testing/run_eval_board.sh --export "logs/eval/TEN_THU_MUC_PHIEN"
   ```

4. File ZIP nằm cạnh thư mục phiên. Từ PowerShell laptop, dùng `scp "rb3:medivoice/logs/eval/TEN_FILE.zip" .` với tên ZIP thực tế để chép về. Bàn giao ZIP cho BGK.

| Trong ZIP | Dùng để đối chiếu |
|---|---|
| `input_audio/MIC_0001.wav` | **Input Audio Log** · giọng người nói thu từ microphone của bo. |
| `output_audio/MIC_0001.wav` | **Output Audio Log** · giọng dịch do ứng dụng tổng hợp cho cùng mã lượt. |
| `result.csv`, `log.txt`, `audio_index.csv` | Bản dịch, trạng thái, log chẩn đoán và bảng ghép file. Kiểm tra cặp WAV cho từng dòng `ok` và giữ trạng thái của lượt lỗi. |

Khi BTC cung cấp bộ WAV theo manifest, dùng `bash scripts/field_testing/run_eval_board.sh INPUT OUTPUT` rồi `bash scripts/field_testing/run_eval_board.sh --export OUTPUT`. Trong trường hợp này, các WAV đầu vào có nguồn là bộ dữ liệu của BTC.
