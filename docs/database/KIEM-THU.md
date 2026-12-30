# Báo cáo triển khai và kiểm thử PostgreSQL

## Bổ sung kiểm thử Agent-first (2026-12-30)

| Hạng mục | Kết quả fixture/unit test |
|---|---|
| Agent-first video contract | 14/14 pass trong `backend.test_agent_video`. Bao phủ một thread duy nhất, publish screenplay sớm, dynamic tools, không gọi script/graphics pipeline cũ, không ép JSON chứa TSX, renderer tự chọn, preview từng phase, thay thế phase khi sửa, bundle CSS/asset path, callback cập nhật tiến độ, timeout, token budget, manifest resume, artifact preview/export và kiểm tra `window.renderAt(time)`. |
| VieNeu-TTS, cache và duration | 14/14 Agent-first pass. TTS được mock ở ranh giới `synthesize`, WAV fixture được đo duration. Hồi quy `backend.test_narration` đạt 23/23 pass, gồm cache hit/miss, voice cache và timeline theo duration thực tế. |
| Preview, edit, export compatibility | Artifact HTML có `renderAt` được nhận, snapshot được hoàn tất và `render_hyperframes.collect_scenes` đọc được. Các kiểm thử renderer/export hiện có đạt 13/13 pass trong `backend.test_render_hyperframes`. Không chạy Chrome, HyperFrames render hoặc MP4 thật. |
| SSE, cancellation và frontend | `backend.test_cancellation` đạt 2/2 pass. Vitest đạt 92/92 pass. Hai module `backend.test_project_events` và `backend.test_videos` không có kết quả hoàn tất trong môi trường này vì tiến trình test bị treo khi dùng `TestClient`, đã dừng trước khi có kết luận pass/fail. |

Tổng các nhóm đã có kết quả là 144 test pass và 0 test fail (14 Agent-first + 23 narration + 13 renderer/export + 2 cancellation + 92 frontend). Đây là unit/fixture test, không phải nghiệm thu tạo video thực tế. Chưa kiểm chứng Codex CLI thật, VieNeu model thật, lựa chọn renderer trong một job thật, SSE qua browser thật, chỉnh sửa artifact Agent qua API đầy đủ, export MP4 thật, chất lượng hình/lip-sync và chi phí token thực tế. HTTP fallback vẫn được giữ nguyên và không được thay thế trong đợt này.

## Môi trường và kết quả

| Kiểm tra | Kết quả |
|---|---|
| PostgreSQL 18.7 cô lập | 16 kiểm thử tích hợp qua FastAPI và PostgreSQL. Bao phủ cách ly user, mã hóa và chọn provider, cache phân tích, số liệu usage theo từng lượt, ảnh upload, chờ duyệt và xác nhận PNG, hội thoại nhân vật, Style Studio, khôi phục job và chặn tiến trình API thứ hai. |
| Pipeline và khôi phục | Tạo video qua API, compile Motion Canvas và kiểm tra preview trong Chrome, xử lý WAV mẫu, xuất MP4 bằng HyperFrames và kiểm tra cả luồng audio và video bằng ffprobe. Kiểm tra sửa cảnh, phân tích cải tiến Skill, hoàn tác, khôi phục selection sau restart, API lấy ảnh upload đã lưu và tải lại MP4. Đo trạng thái dự án qua SSE trên PostgreSQL. |
| DDL và thay schema | Test SQL xác minh khóa theo owner và project, giới hạn job chạy, ràng buộc token, đường dẫn artifact và view tổng hợp. Trên bản sao schema 16 bảng trong cụm thử nghiệm, đã kiểm tra chặn khởi tạo khi trùng tên, từ chối khi còn phụ thuộc bên ngoài hoặc sai mã xác nhận, sao lưu, thay bảng, chạy lại migration và phục hồi dữ liệu mẫu từ bản sao. |
| Chế độ file | 203 kiểm thử backend về API, project/SSE, kịch bản và sửa kịch bản, đồ họa, pipeline/MP4, hủy tiến trình, chỉnh cảnh, Style Studio, Skill, nhân vật, ảnh và audio. |
| Frontend | 88 kiểm thử Vitest và build TypeScript/Vite thành công. |
| Tài liệu và ERD | SQL được sinh từ migration và chạy qua `psql`. Ba trang Draw.io đọc được dưới dạng XML và có ID phần tử duy nhất. `git diff --check` sạch. |

Dịch vụ văn bản và ảnh trong test dùng HTTP giả lập cục bộ. Fixture giọng đọc tạo WAV xác định, đi qua đường lưu audio, đo thời lượng và mux thật. Chất lượng giọng VieNeu, hành vi của provider thật và chi phí trên hóa đơn thực tế chưa được xác minh. Kiểm thử duyệt PNG trên PostgreSQL dùng manifest và worker thử nghiệm. Hồi quy chế độ file bao phủ phần kiểm tra ảnh và dựng cảnh hiện có. Test Skill trên PostgreSQL kiểm tra phân tích từ preview đã chỉnh sửa. Test xuất bản bản vá Skill chạy trong bộ hồi quy chế độ file.

Database đích chưa có `AGENT_DATABASE_URL` trong môi trường thực hiện. Các lệnh kiểm kê, sao lưu, thay bảng và khôi phục chỉ chạy trên database cô lập có dữ liệu mẫu. Không có kết quả kiểm kê hay xác nhận thao tác phá hủy đối với database đích. Hai kit do các lượt thử nghiệm tạo ban đầu đã được dời ra khỏi thư viện cục bộ và gỡ khỏi index. Test hiện chỉ dùng thư viện trong thư mục tạm riêng.

## File thay đổi và lý do

| File | Thay đổi |
|---|---|
| `backend/migrations/video/0001_video_schema.sql`, `backend/legacy_tables.json`, `backend/database.py` | Schema thực thi, chữ ký cột của bộ bảng cũ, migration có checksum, kiểm kê chỉ đọc và thay schema có xác nhận cùng bản sao lưu. |
| `backend/state.py`, `backend/app.py`, `backend/projects.py`, `backend/project_state.py`, `backend/users.py`, `backend/provider_routes.py` | Giao dịch trạng thái, lần chạy, event, phiên bản, selection và usage. Đọc project, SSE, preview và file theo chủ sở hữu. Bỏ nhập job cũ và bỏ thông tin kết nối database khỏi worker. |
| `backend/scripts.py`, `backend/script_worker.py`, `backend/script_revisions.py`, `backend/videos.py`, `backend/graphics.py`, `backend/jobs.py`, `backend/image_store.py`, `backend/narration.py` | Nối kịch bản và ảnh nguồn, cache phân tích, pipeline, bản xem trước, audio và MP4 vào dữ liệu đã ghi nhận. |
| `backend/phase_edits.py`, `backend/style_studio.py`, `backend/style_kits.py`, `backend/skill_improvements.py`, `backend/skill_improvement_worker.py`, `backend/character_kit_studio.py`, `backend/character_chat_worker.py` | Duy trì hội thoại, lịch sử và kết quả của các workflow. Parent giao chứng cứ Skill cho worker qua file và nhận usage về PostgreSQL. |
| `token_usage.py`, `plant_kurzge.py`, `image_asset_generator.py` | Ghi từng request với stage, loại việc, endpoint, model yêu cầu và dữ liệu phản hồi. Phân biệt token đo được, chi phí theo tiền tệ, lỗi và cache. |
| `backend/test_database.py`, `docs/database/schema_test.sql` | Kiểm thử tích hợp và kiểm tra ràng buộc SQL trong schema tạm. |
| `README.md`, `docs/DATABASE.md`, `docs/FRONTEND_API_GUIDE.md`, `docs/VIDEO_FLOW_EVENTS.md` | Hướng dẫn kết nối, vận hành và hợp đồng khôi phục trạng thái. |
| `docs/database/schema.sql`, `docs/database/make_erd.py`, `docs/database/ERD.drawio`, `docs/database/THIET-KE.md`, `docs/database/KIEM-THU.md` | DDL và ERD đồng bộ, mô tả dữ liệu và báo cáo này. |
