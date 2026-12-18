# Bản quay video VSL và ASL trên USB

Chạy bằng Windows x64, Python 3.12 và Node.js 24 trên máy dựng. Cần có thư mục ứng dụng ở cấp trên `research`, gồm môi trường Python, runtime Windows, wheelhouse, mô hình, dự án web đã cài thư viện, 178 video VSL cùng 356 ảnh trong `web/dist-quay/ki-hieu-vsl`, danh mục `web/dist-quay/huong-dan-quay.json` và sổ tay. Xem [hướng dẫn giao diện](README_UI.md) để kiểm tra khi đổi mã nguồn ứng dụng.

Từ thư mục `research`, chạy trong PowerShell. Thư mục tạm chỉ dành cho mã và tài nguyên dựng. Không đặt video tự quay vào đây.

```powershell
$tmp = 'tmp/sign-update'
$ui = Join-Path $tmp 'portable-build-v2.1.3'
$runtime = Join-Path $tmp 'portable-runtime'
New-Item -ItemType Directory -Force -Path $ui,$runtime | Out-Null
foreach ($name in 'build.mjs','entry-head.tsx','index.html','portable.css') {
    Copy-Item -LiteralPath "scripts/record_usb/$name" -Destination $ui
}
Copy-Item -LiteralPath 'scripts/record_usb/freeze.py' -Destination $runtime
$env:TEMP = $env:TMP = (Resolve-Path $tmp).Path
node "$ui/build.mjs"
if ($LASTEXITCODE) { throw 'Lỗi dựng giao diện' }
& ..\.venv\Scripts\python.exe -B "$runtime/freeze.py"
if ($LASTEXITCODE) { throw 'Lỗi tạo môi trường Python' }
& ..\.venv\Scripts\python.exe -B scripts/record_usb/build.py
if ($LASTEXITCODE) { throw 'Lỗi đóng gói' }
& .\dist\QUAY_VIDEO_KY_HIEU_VSL_ASL_v2.1.3\01_MO_BAN_QUAY.bat --verify
```

Kiểm tra 909 mục VSL và 392 mục ASL cần quay. Chép nguyên thư mục kết quả vào một thư mục mới trên USB. Đối chiếu toàn bộ tệp với `SHA256SUMS.txt`. Giữ nguyên thư mục trống `VIDEO_GUI_DRIVE`. Khi nâng cấp, sao lưu các lượt quay đã có trước và giữ riêng bản cũ đến khi đã kiểm tra đủ video, JSON và CSV.

Trong bộ quay, `01_MO_BAN_QUAY.bat` khởi động máy chủ cục bộ tại `127.0.0.1:8786`. Chỉ mở một bộ trên mỗi máy để tránh ghi nhầm ổ. Chạy thêm `--no-open` để thử máy chủ mà không mở trình duyệt. Đối chiếu đường dẫn đầu ra tại `/api/ban-quay` trước khi thử lưu video.
