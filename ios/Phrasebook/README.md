# Sổ câu MediVoice (SwiftUI, iOS 17+)

Ứng dụng nhỏ, chạy được ngay mà không cần framework hay model. Có 62 câu cố định lấy từ `FlashCache` của nhóm, gồm 32 câu Việt → Anh và 30 câu Anh → Việt. Người dùng chọn câu, xem bản dịch chữ lớn rồi bấm đọc bằng giọng hệ thống iOS. 24 câu cần xác nhận riêng trước mỗi lần phát. Ứng dụng không thu âm, không mở camera, không lưu lịch sử và không kết nối mạng.

Mở `MediVoice.xcodeproj`, chọn Team, chạy trên iPhone hoặc trình mô phỏng. Kiểm tra biên dịch từ thư mục này:

```sh
xcodebuild -project MediVoice.xcodeproj -scheme MediVoice -configuration Debug \
  -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build
```

`MediVoice/Phrases.json` được sinh bởi `tools/export_phrases.py`. Chạy công cụ này từ thư mục gốc Onevoice (`.venv/Scripts/python.exe -m ios.export_phrases`) rồi chép lại tệp. Không sửa tay.

Đây là bản dự phòng cho buổi trình diễn khi chưa dựng được ứng dụng đầy đủ ở thư mục cha.
