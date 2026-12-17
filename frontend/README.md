# Giao diện video

Nhập văn bản hoặc tài liệu, chọn phong cách và bấm **Tạo** một lần. Backend tự tạo
kịch bản, ảnh, audio, HTML animation và MP4. Video thành phẩm hiển thị trực tiếp
với nút **Tải MP4**. Kịch bản và ảnh AI mặc định thu gọn, người dùng tự mở xem.

Bản nháp và ID pipeline được lưu trên trình duyệt. Tải lại trang hoặc chuyển dự án
vẫn theo dõi đúng tác vụ; pipeline tiếp tục chạy trên máy chủ. Bấm **Tạo** sau lỗi
để tiếp tục với cùng nội dung, ảnh và phong cách.

Xem [hướng dẫn cài đặt, render và kiểm thử](../README.md).

```bash
npm ci
npm run dev
```

Vite dùng cổng 5173 và proxy API tới `http://127.0.0.1:8001`.
`npm run build` tạo `dist/` để FastAPI phục vụ cùng API. `npm test` kiểm tra bản nháp
và các component. `npm run test:graphics` kiểm tra toàn bộ luồng với API fixture và
MP4 mẫu tạo bằng FFmpeg, không cần backend đang chạy hoặc dịch vụ AI.
`test:analysis` và `test:exports` cùng chạy bộ kiểm thử này.
