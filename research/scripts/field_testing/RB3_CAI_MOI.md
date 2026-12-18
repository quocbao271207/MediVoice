# Cài MediVoice Field Testing trên RB3 mới

Bộ cài dùng các mô hình từ gói **eval Windows Vòng 3 của MediVoice** và các tệp chạy Linux ARM64 trong thư mục `RB3_Cai_moi`. Có thể ghép các tệp trên laptop Windows hoặc ngay trên bo. Toàn bộ thao tác ghép chạy offline.

## Chuẩn bị

Tải `RB3_Tao_bo_cai.zip`, `RB3_Application.zip` và đủ 16 phần `RB3_Offline_*.zip` vào cùng một thư mục. Chỉ giải nén `RB3_Tao_bo_cai.zip` tại đây để `assemble_rb3_kit.py` và `RB3_manifest.json` nằm cạnh các ZIP còn lại. Tải thêm gói eval Windows của đội, hoặc dùng thư mục đã giải nén của gói đó (thư mục chứa `models` và `run_eval.bat`). Chuẩn bị một thư mục đích mới cho RB3, đủ chỗ cho toàn bộ bộ cài sau khi ghép.

## Ghép bộ cài

Mở terminal tại thư mục chứa `assemble_rb3_kit.py`. Chọn một trong hai cách sau.

**Trên Windows (PowerShell).** Ví dụ dưới dùng Python có sẵn trong gói eval đã giải nén ở `D:\MediVoiceEdge`. Đối số đầu trỏ đến thư mục chứa `models`. Đối số thứ hai là thư mục kết quả.

```powershell
& 'D:\MediVoiceEdge\runtime\python\python.exe' .\assemble_rb3_kit.py 'D:\MediVoiceEdge' 'D:\MediVoice_RB3'
```

**Trên Linux/RB3.** Với Python 3.9 trở lên, có thể đọc trực tiếp bản ZIP Windows. Thay đường dẫn ví dụ dưới bằng đường dẫn tệp đã tải.

```bash
python3 assemble_rb3_kit.py "/duong/dan/goi-eval-Windows.zip" "$HOME/medivoice"
```

Trình ghép kiểm tra kích thước và SHA-256 của từng tệp rồi mới công bố thư mục kết quả. Muốn kiểm tra toàn bộ nguồn trước khi ghép, thêm `--verify-only` vào cuối lệnh. Nếu báo một phần ZIP bị thiếu hoặc sai mã kiểm tra, tải lại phần đó từ thư mục nộp bài rồi chạy lại. Nếu thư mục đích đã có, chọn tên mới.

## Chạy trên RB3

Nếu ghép trên laptop, chép **nội dung** thư mục kết quả sang `~/medivoice` trên bo, sao cho thấy `~/medivoice/board/setup_from_folder.sh`. Cắm mic và loa vào bo. Qua SSH hoặc console của bo, chạy:

```bash
cd ~/medivoice
bash board/setup_from_folder.sh
.venv/bin/python board/shims/sounddevice.py --selftest
bash scripts/field_testing/run_eval_board.sh --mic logs/eval vi2en
```

Nhấn **Enter** rồi nói một câu khi được nhắc. Đợi nghe xong bản dịch và nhập `q` giữa hai lượt để đóng phiên. Dùng `en2vi` cho chiều Anh → Việt. Trong `logs/eval/session_…`, `input_audio/MIC_0001.wav` chứa tiếng mic và `output_audio/MIC_0001.wav` chứa giọng dịch cho cùng mã. Mở `result.csv` để đối chiếu các lượt.

Để tạo một ZIP bàn giao, thay `TEN_THU_MUC_PHIEN` bằng tên phiên vừa kết thúc:

```bash
bash scripts/field_testing/run_eval_board.sh --export "logs/eval/TEN_THU_MUC_PHIEN"
```

Lấy file ZIP bên cạnh thư mục phiên. Bên trong có các WAV, `result.csv`, `log.txt` và bảng ghép file theo mã lượt `audio_index.csv`.

Khi chạy bằng giao diện MediVoice, chọn **Eval Mode → Log âm thanh → Tạo phiên mới**, sau đó **Thu một lượt**. Hai file WAV của lượt hiện riêng trên màn hình. **Tải ZIP của phiên** tải bản bàn giao về trình duyệt đang điều khiển.
