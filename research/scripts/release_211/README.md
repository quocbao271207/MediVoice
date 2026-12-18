# Dựng lại MediVoice Edge v2.1.1

Mã ứng dụng ở kho `medivoice-edge-submission`, tag cục bộ `v2.1.1`, commit `21fa1e5`. [Bản ghi phát hành](../../docs/finals/MEDIVOICE_v2.1.1.json) lưu các mã băm ở lần dựng đã bàn giao. Chương trình ở đây dùng các bộ nền ngoại tuyến còn trên đĩa và không tải mô hình.

## Đầu vào

1. Dùng một bản sao sạch của tag trên Windows, thêm bộ video và ảnh VSL ở `web/public/ki-hieu-vsl`, công cụ Android và phụ thuộc web của dự án. Giữ riêng thay đổi thử nghiệm trong kho làm việc. Không đưa các tệp `vi_en_profile.py`, `vi_en_worker.py`, `vi_en_retry.py`, `vi_en_resident.py` hay sửa đổi bộ nhớ dịch đang thử vào mốc này.
2. Trong `web` của bản sao, chạy `pnpm build`, `pnpm build:quay`, `pnpm build:android`. Dựng `assembleDebug` bằng Gradle 8.11.1, JDK 17 và khóa thử đã dùng trước đó. Mã gói phải là `vn.medivoice.edge`, phiên bản 2.1.1, build 2. Có thể cần tái tạo bộ nhớ đệm Gradle nếu máy đã dọn cache.
3. Dùng Python 3.12 hoặc mới hơn. Biến `$src` bên dưới trỏ tới bản sao sạch đã có cả ba giao diện. Các bộ nền `dist/MediVoice_Windows_20261217_R2` và `dist/MediVoice_Portrait_20261217` cùng bảng SHA-256 tương ứng phải còn nguyên. Đặt chúng trên cùng ổ NTFS với thư mục đích. Trình dựng dùng liên kết cứng cho các tệp chỉ đọc lớn.

## Trình tự

Chạy từ Onevoice trong **bản sao có thư mục đích mới**. Công cụ sẽ dừng nếu đã có bộ cài v2.1.1. Giữ bộ đã bàn giao nguyên trạng. Khi có sự cố, kiểm tra thư mục `.building` và nhật ký trước khi thử trong vùng dựng mới.

```powershell
$sha = git -C $src rev-parse "v2.1.1^{}"
if ($sha -ne '21fa1e5f72e2060ad0d40d57ca02483d5a156a9d') { throw 'Sai mốc nguồn' }
$apk = Join-Path $src 'android/app/build/outputs/apk/debug/app-debug.apk'
python -B scripts/release_211/assemble.py windows $src
if ($LASTEXITCODE) { throw 'Windows' }
python -B scripts/release_211/assemble.py rb3 $src
if ($LASTEXITCODE) { throw 'RB3' }
python -B scripts/release_211/assemble.py mobile $src --apk $apk
if ($LASTEXITCODE) { throw 'Mobile' }
python -B scripts/release_211/assemble.py finalize $src --commit $sha
if ($LASTEXITCODE) { throw 'Chưa hoàn tất' }
& .\dist\MediVoice_v2.1.1\KIEM_TRA_USB.ps1
```

Sau khi dựng, kiểm tra thêm `install_tablet.ps1 -VerifyOnly`, `setup_mac.sh --check`, và hai bản giao diện Windows. Kiểm tra tệp không xác nhận được việc chạy trên thiết bị. Dự án iOS cần Mac và Xcode để dựng.

## USB

Chỉ dùng `usb.py` với hai ổ đã nhận diện và bảng tham chiếu trong `outputs/portrait_20261217/usbs`. Lệnh `prepare` dùng bảng kê của bộ đầy đủ để tạo gói trong một thư mục mới. Lệnh `publish` từ chối ghi đè nếu ổ đã có thư mục này.

Hai USB đã bàn giao có bản sửa nhãn iOS cuối cùng trong `ios_metadata`. Trình ghép trên mỗi ổ đọc ba tệp này và so SHA-256. Các lần dựng mới bằng `mobile.py` đã có sẵn sửa đổi đó, nên không cần thêm thư mục này nếu tự tạo gói từ đầu. Mã băm gói nén có thể khác giữa các lần dựng. Dùng bảng kê của chính bộ vừa tạo khi xác minh.
