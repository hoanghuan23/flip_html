# Dữ liệu lưu trong database và storage

Khi đặt `AGENT_DATABASE_URL`, PostgreSQL lưu lịch sử và trạng thái mà API dùng để khôi phục dự án. Storage lưu các file ảnh, âm thanh, video và dữ liệu làm việc của worker. Storage hiện là thư mục trên máy chủ, mặc định `storage/`, có thể đổi bằng `VIDEO_STORAGE_DIR`.

## Lưu trong PostgreSQL

| Dữ liệu | Bảng |
| --- | --- |
| Dự án, chủ sở hữu `user_id`, mã dự án từ frontend, tên và mốc hoạt động | `projects` |
| Yêu cầu, cấu hình, trạng thái, tiến độ và lỗi của job. Lịch sử từng lần chạy và liên kết từ job video tới job kịch bản, đồ họa, xuất MP4 | `jobs`, `job_attempts`, `job_events`, `job_links` |
| Nội dung đầu vào khi tạo kịch bản, yêu cầu sửa kịch bản và hội thoại sửa cảnh, Style Studio, cải tiến Skill, kit nhân vật. Tin nhắn có thể kèm tham chiếu file đính kèm | `messages`, `jobs.state` |
| Kết quả phân tích dùng lại, JSON kịch bản đầy đủ, manifest asset, dữ liệu phiên bản từng cảnh, metadata preview và MP4, thiết kế của bản xem thử phong cách. Quan hệ giữa các phiên bản, bản đang chọn và mốc duyệt PNG | `versions`, `version_inputs`, `selections` |
| Metadata ảnh tải lên gồm dự án, số `@image_N`, loại ảnh, tên file, định dạng, kích thước và SHA-256 | `project_images` |
| Tham chiếu đến bundle HTML preview hoàn chỉnh, file MP4 và ảnh preview phong cách. `storage_key` là đường dẫn tương đối tính từ gốc storage chung | `artifacts` |
| Cấu hình provider theo user, model, endpoint, cờ mặc định và API key đã mã hóa | `provider_configs` |
| Thống kê từng lượt gọi AI theo lần chạy, model, token và chi phí nếu có | `usage_calls`, view `token_usage` |
| Tên, checksum và thời điểm áp migration | `agent_migrations` |

## Lưu trong storage

Các đường dẫn sau tính từ thư mục dữ liệu của user. User mặc định dùng trực tiếp gốc `VIDEO_STORAGE_DIR`. Các user khác dùng `users/<mã-băm-user>/` bên dưới gốc này.

| Đường dẫn | File lưu trên đĩa |
| --- | --- |
| `images/<projectId>/<imageId>/` | Ảnh tham chiếu hoặc minh họa tải lên dưới tên `original.<ext>`. |
| `videos/<id>/` | `request.json` là payload mà bộ điều phối đọc khi chạy. `render_config.json` chốt cấu hình dựng hình và phong cách cho lần chạy đó. Payload cũng được ghi vào `jobs.request`. |
| `scripts/<thư-mục-job>/` | `input.txt`, `kich_ban.json`, file giao việc và bản sao ảnh đầu vào. Khi bật PostgreSQL, worker ghi `kich_ban.json` rồi backend lưu nội dung kịch bản vào `versions.data`. Bước dựng đồ họa đọc phiên bản đó để tạo bản `kich_ban.json` cho renderer. |
| `previews/<thư-mục-preview>/` | `index.html`, HTML từng cảnh, mã dựng hình, PNG/GIF, JS/CSS, WAV và manifest. `preview.json` mô tả bản đang dựng dở, `snapshot.json` đi kèm bản đã dựng xong. |
| `exports/<id>/` | `video.mp4`, bundle dựng HyperFrames, báo cáo và `render.log`. |
| `phase_edits/<id>/`, `skill_improvements/<id>/` | File giao việc, ảnh đính kèm, kế hoạch sửa, chứng cứ và kết quả trung gian. Bản trước/sau, patch và biên nhận công bố Skill nằm ở `style_versions/<styleId>/<requestId>/` dưới gốc storage chung. |
| `style_drafts/<id>/` | Ảnh tham chiếu, `design.json` và `preview_style.png` theo từng revision. |
| `character_kit_requests/<thư-mục-kit>/` | Ảnh nguồn, file giao từng lượt chat và file làm việc của kit như PNG, GIF, sprite, preset và manifest. |
| `audio_cache/` và thư mục job | Cache WAV, file giao việc như `worker_input.json` và log như `usage_calls.jsonl` khi worker tạo các file này. |

Catalog phong cách đã công bố nằm trên đĩa ở `config/style_config.json` và `skills/styles/`. Thư viện nhân vật đã công bố nằm trong thư mục `character_kits/` của kho template, mặc định `skills/templates/character_kits/` cho user mặc định và `users/<mã-băm-user>/templates/character_kits/` dưới storage cho các user khác.

## Khi đọc lại và khôi phục dữ liệu

- Để phục vụ preview hoàn chỉnh và MP4, API tra phiên bản và `storage_key` trong PostgreSQL, sau đó lấy file trong thư mục của đúng user. Muốn khôi phục dự án cùng media, cần sao lưu và phục hồi PostgreSQL, storage và các catalog trên đĩa theo cùng một mốc. Giữ `AGENT_KEY_SECRET` trong cấu hình máy chủ để giải mã lại các API key đã lưu.
- Khi bỏ `AGENT_DATABASE_URL`, backend chạy ở chế độ file, đọc trạng thái job từ `job.json` và metadata ảnh upload từ `image.json`. Mỗi chế độ đọc lịch sử riêng.
- Trình duyệt lưu nội dung đang soạn, thumbnail cục bộ, dự án đang mở và danh sách dự án đã ẩn trong `localStorage`. Nội dung gửi lên để tạo job được lưu theo các mục ở trên.

Xem [cách cấu hình PostgreSQL](DATABASE.md), [thiết kế chi tiết](database/THIET-KE.md) và [migration hiện hành](../backend/migrations/video/0001_video.sql).
