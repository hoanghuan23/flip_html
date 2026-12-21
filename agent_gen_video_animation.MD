# 10 bảng trong cơ sở dữ liệu `agent_gen_video_animation`

Schema hiện tại có **10 bảng**. Mỗi job tạo video lưu trực tiếp ba liên kết đến job kịch bản, đồ họa và xuất MP4. Bảng `versions` lưu cả phiên bản đang dùng, mốc duyệt và thông tin tệp đầu ra. View `token_usage` tổng hợp số liệu từ `usage_calls`. [Schema khởi tạo](backend/migrations/video/0001_video_schema.sql)

| STT | Tên bảng | Mục đích | Dữ liệu lưu | Lý do nên giữ |
| --- | --- | --- | --- | --- |
| 1 | `projects` | Quản lý dự án theo người dùng. | ID, tên, chủ sở hữu, loại dự án và thời gian cập nhật. | Để người dùng tìm và mở lại dự án của mình. |
| 2 | `provider_configs` | Lưu cấu hình dịch vụ AI. | Nhà cung cấp, model, địa chỉ API, khóa API đã mã hóa và lựa chọn mặc định. | Để mỗi người dùng chọn model và dùng khóa API của mình. |
| 3 | `jobs` | Theo dõi công việc đang xử lý. | Đầu vào, loại công việc, trạng thái, tiến độ và lỗi. Job video có thêm `script_job_id`, `graphics_job_id` và `export_job_id`. | Để biết video đang làm đến đâu và đang dùng kết quả của những job nào. |
| 4 | `job_attempts` | Lưu từng lần chạy của một job. | Số lần chạy, thời gian, cấu hình AI, trạng thái và lỗi của từng lần. | Khi chạy lại thành công, vẫn xem được lần trước lỗi vì sao. |
| 5 | `job_events` | Ghi lại diễn biến trong mỗi lần chạy. | Thứ tự, thời điểm và các thay đổi về trạng thái hoặc tiến độ. | Để biết job đã qua bước nào và dừng ở đâu. |
| 6 | `messages` | Lưu hội thoại với AI. | Nội dung, người gửi, thứ tự tin nhắn và phase liên quan nếu có. | Để mở lại và tiếp tục cuộc trò chuyện cũ. |
| 7 | `versions` | Lưu từng phiên bản kết quả và bản đang dùng. | Bản phân tích, kịch bản, dữ liệu đồ họa, preview, bản xuất MP4 và bản xem thử phong cách. `is_current`, `selected_at` và `approved_at` lưu lựa chọn và mốc duyệt. `storage_key`, `mime`, `bytes` và `sha256` lưu thông tin tệp đầu ra nếu có. | Để mở lại đúng bản đang dùng và tìm đúng tệp khi xem, phát hoặc tải xuống. |
| 8 | `project_images` | Quản lý ảnh người dùng tải lên. | ID ảnh, mã `@image_N`, loại ảnh, tên file, định dạng và dung lượng. | Để tìm đúng ảnh theo mã và dùng lại ảnh trong dự án. |
| 9 | `usage_calls` | Ghi mức sử dụng AI theo từng lượt gọi. | Job, lần chạy, công đoạn, model, số token, kết quả và chi phí nếu có. | Để biết công đoạn nào dùng nhiều token và tốn bao nhiêu. |
| 10 | `agent_migrations` | Theo dõi cập nhật schema. | Tên migration, mã kiểm tra nội dung và thời điểm áp dụng. | Để backend biết migration nào đã chạy khi nâng cấp. |
