# 10 bảng trong cơ sở dữ liệu `agent_gen_video_animation`

Schema hiện tại có **10 bảng**, gồm cả `agent_migrations`. Các liên kết giữa job video và job con nằm trong `jobs`. Bảng `versions` lưu bản đang dùng, mốc duyệt và thông tin tệp đầu ra. [Schema PostgreSQL](docs/database/schema.sql)

| STT | Tên bảng | Mục đích | Dữ liệu lưu trữ | Lý do nên giữ |
| --- | --- | --- | --- | --- |
| 1 | `projects` | Quản lý dự án theo người dùng. | ID, mã dự án trên ứng dụng, tên, chủ sở hữu, loại dự án và thời điểm tạo, cập nhật. | Cho phép người dùng tìm và mở lại dự án của mình. |
| 2 | `provider_configs` | Quản lý cấu hình dịch vụ AI. | Nhà cung cấp, model, mã endpoint, khóa API đã mã hóa và cấu hình mặc định. | Cho phép từng người dùng chọn model và dùng khóa API riêng. |
| 3 | `jobs` | Quản lý công việc xử lý. | Dự án, loại job, đầu vào, trạng thái, bước xử lý, tiến độ và lỗi. Job video lưu thêm ID các job kịch bản, đồ họa và xuất MP4. | Theo dõi tiến độ và truy xuất kết quả của từng công đoạn tạo video. |
| 4 | `job_attempts` | Lưu lịch sử các lần chạy của job. | Số thứ tự lần chạy, mốc vào hàng đợi, bắt đầu và kết thúc, ID cấu hình AI, trạng thái và lỗi. | Tra cứu kết quả và nguyên nhân lỗi của từng lần chạy, kể cả sau khi chạy lại. |
| 5 | `job_events` | Ghi lại diễn biến của job. | Số thứ tự sự kiện, thời điểm, lần chạy liên quan nếu có và dữ liệu thay đổi trạng thái hoặc tiến độ. | Xác định job đã đi qua những bước nào và dừng ở đâu. |
| 6 | `messages` | Lưu hội thoại giữa người dùng và trợ lý. | Job, phần hoặc cảnh liên quan nếu có, người gửi, nội dung, thứ tự và thời điểm tạo tin nhắn. | Khôi phục lịch sử để người dùng tiếp tục cuộc trò chuyện. |
| 7 | `versions` | Quản lý các phiên bản kết quả theo công đoạn. | Bản phân tích, kịch bản, dữ liệu đồ họa và thông tin tệp của bản xem trước, bản xuất MP4, bản thử phong cách. Có cờ bản đang dùng và thời điểm chọn, duyệt. | Mở lại đúng phiên bản và tìm đúng tệp khi xem hoặc tải xuống. |
| 8 | `project_images` | Quản lý thông tin ảnh tải lên. | Dự án, ID ảnh, số dùng trong mã `@image_N`, loại ảnh, tên tệp, định dạng, dung lượng và mã kiểm tra nội dung. | Tra cứu và dùng lại ảnh tham chiếu hoặc ảnh minh họa trong dự án. |
| 9 | `usage_calls` | Ghi mức sử dụng AI theo từng lượt gọi. | Job, lần chạy, công đoạn, nhà cung cấp, model, kết quả, số token và chi phí nếu có. | Thống kê mức dùng token, tỷ lệ lỗi và chi phí theo công đoạn. |
| 10 | `agent_migrations` | Theo dõi các bản cập nhật schema. | Tên tệp migration, mã kiểm tra nội dung và thời điểm áp dụng. | Giúp backend xác định migration đã chạy và kiểm tra nội dung tệp khi khởi động. |

View `token_usage` tổng hợp lượt gọi, token và chi phí từ `usage_calls` theo ngày UTC. Tổng số 10 bảng được tính theo các khai báo `CREATE TABLE` trong schema.
