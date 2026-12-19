# Thiết kế PostgreSQL của Agent Video

[DDL](schema.sql) ghi các migration theo thứ tự áp dụng. [ERD](ERD.drawio) thể hiện schema 13 bảng sau khi [gộp liên kết vào `jobs`](../../backend/migrations/video/0002_merge_job_links.sql). [Hướng dẫn vận hành](../DATABASE.md) mô tả cách kiểm kê, thay schema và cấu hình kết nối.

## Luồng dữ liệu

Frontend giữ bản nháp nội dung, thiết lập giao diện và danh sách dự án đã ẩn trong `localStorage`. Khi người dùng gửi nội dung hoặc ảnh, API tạo dự án theo mã frontend và chủ sở hữu. Mỗi lần tạo video liên kết với các job kịch bản, đồ họa và MP4 thực tế, kể cả khi dùng lại kịch bản đã có. Các API lấy danh sách dự án, lấy trạng thái và SSE cùng đọc dữ liệu đã ghi nhận từ PostgreSQL.

Kịch bản giữ dữ liệu đầu vào, metadata tham chiếu ảnh, bản phân tích dùng lại và JSON kịch bản đầy đủ. Sửa và hoàn tác tạo phiên bản mới. Đồ họa có thể dừng ở bước duyệt PNG, sau đó tạo preview từng phần và cuối cùng công bố bundle HTML hoàn chỉnh. Preview hoàn chỉnh ghi các ảnh và cảnh đã dùng. Khi sửa cảnh, bản mới liên kết với preview trước đó. Hoàn tác liên kết thêm bản cung cấp nội dung cần khôi phục. Mỗi lần xuất MP4 trỏ đến preview đã công bố cụ thể.

Trong PostgreSQL, selection là con trỏ đến phiên bản đang dùng của từng bước hoặc phần. Bản hoàn thành cũ đến muộn có thể vào lịch sử nhưng không đẩy lùi selection. Một bản sửa dựa trên preview không còn được chọn có thể tạo phiên bản lịch sử. Khi vừa tạo kịch bản mới, preview và MP4 cũ vẫn truy xuất được theo ID của chúng. API chọn bản xuất thành công gần nhất còn file để người dùng có thể phát khi lần xuất mới thất bại. Backend dùng thời gian tạo và ID để so thứ tự, không dùng thời gian sửa thư mục.

Job có trạng thái và các lần chạy tách biệt. Chờ duyệt thuộc cùng lần chạy. Hủy, từ chối, lỗi, hết hạn và gián đoạn lưu kết quả riêng. Sau restart, job đang chạy hoặc đang chờ hàng đợi được đánh dấu gián đoạn. Tác vụ chờ duyệt giữ trạng thái. Hội thoại nhân vật cập nhật cùng ID tin nhắn phản hồi khi bắt đầu, xong hoặc lỗi. Có thể tiếp tục lượt nhân vật bị gián đoạn bằng thao tác hiện có. Lượt gọi AI trong nhật ký worker của job bị gián đoạn được ghi lại theo UUID và số lần chạy, tránh tính hai lần khi phát lại.

Ba cột liên kết trên job video lưu các job con hiện tại. API lấy các ID từ cột và trả về `scriptJobId`, `graphicsJobId`, `exportJobId` khi có giá trị. Khi retry thay job con, job cũ vẫn tra cứu được theo ID và từng lần chạy của pipeline vẫn có bản ghi riêng. Khi xóa job con, khóa ngoại chỉ đặt cột liên kết tương ứng thành NULL. Migration dừng nếu hai nguồn liên kết cũ có ID khác nhau cho cùng một vai trò.

Style Studio lưu job, chat và các bản xem thử ở PostgreSQL. Catalog phong cách, gói đã công bố và nhật ký cài gói giữ trên đĩa. Cải tiến Skill lưu phiên làm việc và tin nhắn trong PostgreSQL, còn kế hoạch, chứng cứ, patch và biên nhận xuất bản là file. Thư viện nhân vật lưu job, chat và usage trong PostgreSQL. Catalog đã công bố vẫn dùng các preset và manifest tương thích với renderer.

## Ranh giới lưu trữ

| Lưu ở đâu | Dữ liệu |
|---|---|
| PostgreSQL | Chủ sở hữu, cấu hình provider đã mã hóa, lịch sử job và event, các lượt chat, phân tích, kịch bản, phiên bản cảnh, selection, metadata media công bố, usage. |
| Thư mục dữ liệu theo user | Ảnh upload, PNG/GIF, WAV, HTML/JS, MP4, manifest render, file giao việc, báo cáo render, cache và log. `artifacts.storage_key` tính từ gốc lưu trữ chung, kể cả thư mục phân vùng user. |
| Catalog và cache trên đĩa | Gói phong cách, preset, thư viện nhân vật đã công bố, tệp kỹ thuật của Motion Canvas, âm thanh đã tổng hợp, file chứng cứ và patch của Skill. |
| Trình duyệt | Nội dung đang nhập, thumbnail cục bộ, dự án đang mở và tùy chọn hiển thị. |

Worker nhận JSON giao việc và trả event qua stdout. Ứng dụng tạo hoặc xác minh file trước khi công bố metadata bằng một giao dịch PostgreSQL. Preview hoàn chỉnh và MP4 chỉ được phục vụ khi metadata đã commit và file còn tồn tại. File chưa commit có thể còn trên đĩa sau lỗi. Luồng khởi tạo không quét hoặc xóa chúng và không nhập lịch sử từ `job.json`.

## Bảng và cột

`UUID` là khóa ổn định giữa API và PostgreSQL, `timestamptz` biểu diễn thời điểm. Các cột `json` giữ thứ tự khóa khi cần giao lại cho renderer. Giới hạn, giá trị mặc định, index và khóa ghép đầy đủ nằm trong DDL.

### Dự án, cấu hình và chạy job

| Bảng | Các cột và mục đích |
|---|---|
| `projects` | `id` UUID nội bộ. `user_id` định danh từ gateway hoặc user cục bộ. `scope` phân biệt dự án video với kit nhân vật. `external_id` mã frontend hoặc mã kit. `title` tên khôi phục dự án. `created_at`, `updated_at` mốc tạo và hoạt động. Unique theo `(user_id, scope, external_id)`. |
| `provider_configs` | `id` UUID của cấu hình. `user_id` chủ key. `agent_id` phạm vi mặc định, NULL là chung trong user. `provider` giao thức cấu hình. `name` nhãn người dùng đặt. `model`, `endpoint_id` giá trị gửi khi gọi. `key_sealed` ciphertext, `key_last4` nhãn rút gọn. `is_default` lựa chọn mặc định theo phạm vi. `created_at`, `updated_at`, `deleted_at` vòng đời. Cấu hình đã thu hồi phải xóa ciphertext và cờ mặc định. |
| `jobs` | `id` UUID public API. `project_id`, `user_id` tham chiếu ghép về đúng dự án. `kind` quản lý job. `request_id` bảo vệ idempotency khi API cung cấp. `request` đầu vào cấu hình. `state` JSON dùng cho DTO và giao việc. `script_job_id`, `graphics_job_id`, `export_job_id` tham chiếu tự thân cùng dự án và chỉ có giá trị với job video. `status`, `stage`, `progress`, `error` trạng thái truy vấn. `attempt` số lần chạy hiện tại hoặc 0 cho phiên chưa chạy. `event_seq` số sự kiện đã cấp. `created_at`, `updated_at` mốc sắp xếp và khôi phục. |
| `job_attempts` | `job_id`, `number` khóa ghép của lần chạy. `user_id` giữ liên kết cùng chủ với job và key. `operation_id` lượt sửa hoặc chat. `status` kết quả của riêng lần chạy. `provider_config_id` cấu hình được đưa cho worker nếu dùng key theo user. `queued_at`, `started_at`, `finished_at` mốc vòng đời. `error` lý do kết thúc lỗi. |
| `job_events` | `job_id`, `seq` khóa ghép thứ tự. `attempt` FK tới lần chạy, có thể NULL cho trạng thái idle. `type` trạng thái hoặc tiến độ. `data` trạng thái API, stage, lỗi, tiến độ hoặc mốc duyệt. `created_at` thời điểm ghi. |
| `messages` | `job_id` chủ thread. `part_key` ID cảnh hoặc chuỗi rỗng cho hội thoại chung. `message_key` định danh ổn định để ghi hoặc cập nhật. `position` thứ tự duy nhất trong thread. `role`, `content` người gửi và nội dung. `data` thời điểm timeline, tham chiếu file, trạng thái hoặc metadata phản hồi. `created_at` mốc tạo. |

### Kết quả, nguồn đầu vào và file

| Bảng | Các cột và mục đích |
|---|---|
| `versions` | `id` UUID của kết quả. `project_id` dự án sở hữu. `step_key` là analysis, script, assets, scene, preview, export hoặc style. `part_key` tên bước phân tích, ID cảnh hoặc ID nháp phong cách nếu có. `number` số dương tăng trong phạm vi dự án, bước và phần. `parent_id` bản cha trong cùng chuỗi. `job_id`, `attempt` job và lần chạy công bố. `note` ghi chú sửa. `data` nội dung bất biến. `input_hash` định danh cache hoặc bản phong cách. `created_at` mốc công bố. |
| `version_inputs` | `project_id` dự án chung. `version_id` bản dẫn xuất. `input_version_id` bản nguồn. Cặp bản dẫn xuất–nguồn là khóa chính. |
| `selections` | `project_id`, `step_key`, `part_key` khóa ghép của lựa chọn hiện tại. `version_id` trỏ đến bản trong chính phạm vi khóa này. `approved_at` mốc duyệt PNG nếu có. `updated_at` mốc đổi lựa chọn. |
| `project_images` | `id` mã upload. `project_id` chủ ảnh. `number` số trong `@image_N`, `kind` ảnh tham chiếu hoặc minh họa. `filename`, `extension` tên hiển thị và định dạng đã xác minh. `bytes` kích thước. `sha256` kiểm tra nội dung. `created_at` mốc nhận. Tên file lưu được suy ra từ dự án, ID và phần mở rộng. |
| `artifacts` | `version_id`, `role` khóa ghép của file hoặc bundle. `storage_key` đường dẫn tương đối duy nhất. `mime` loại media khớp vai trò. `bytes`, `sha256` thuộc tính file đơn. Bundle preview dùng `index.html` và manifest của renderer. |

### Thống kê và migration

| Bảng | Các cột và mục đích |
|---|---|
| `usage_calls` | `id` UUID chống đếm lại. `job_id`, `attempt` FK về lần chạy. `stage`, `operation`, `part_key`, `operation_id` bối cảnh nghiệp vụ. `endpoint_id` định danh endpoint, URL ảnh được lưu dưới dạng dấu vân tay. `provider`, `model` do phản hồi khai báo nếu có, adapter TTS biết provider cục bộ. `requested_model` giá trị gửi đi. `outcome` thành công/lỗi của lượt gọi. `input_tokens`, `output_tokens`, `cached_tokens` các số đo độc lập, NULL khi thiếu. `cost` số thập phân và `currency` mã tiền tệ nếu được báo cáo. `created_at` thời điểm ghi nhận. |
| `agent_migrations` | `name` tên file migration, `sha256` checksum và `applied_at` mốc áp dụng. Startup đối chiếu checksum trước khi mở workspace. |

View `token_usage` nhóm theo ngày UTC, chủ sở hữu, loại job, provider config, endpoint, model yêu cầu, model trả về, stage, operation và tiền tệ. View cộng số đo có mặt và đếm riêng số lượt thiếu token. Cached token là một phần của input token. Chi phí chỉ được ghi với tiền tệ rõ ràng. Kết quả lấy từ cache không tạo thêm request.

## Đối chiếu với schema trước

Migration dùng chung giữ được các ý tưởng cần thiết như FK theo phạm vi, event có thứ tự, bảng version riêng và selection. Nó còn yêu cầu danh mục đa agent, sequence UID workspace, thông tin lưu trữ tổng quát và thuộc tính không có luồng dùng trong Agent Video. Bản mới dùng các index và ràng buộc của ứng dụng thực tế, đồng thời đọc selections trực tiếp khi khôi phục dự án. Bộ 16 bảng cũ được nhận diện bằng manifest kiểm kê. Migration shared được giữ nguyên để nhận diện các môi trường đã áp bộ schema đó.
