# Rà soát 14 bảng PostgreSQL của Agent Video

Báo cáo ghi nhận cấu trúc trước khi gộp liên kết job và tinh giản phiên bản. Xem [thiết kế hiện hành](THIET-KE.md) để tra cứu schema 10 bảng.

Ngày 19/12/2026, khoảng 08:58–08:59 giờ Việt Nam · `agent_gen_video_animation.public`

**Đề xuất giữ 14 bảng nếu tiếp tục hỗ trợ đầy đủ các tính năng hiện tại.** Nếu muốn giảm số đầu mối ghi dữ liệu và chấp nhận cố định ba vai trò của job video, có thể đưa `job_links` vào `jobs` để còn 13 bảng. Chỉ cân nhắc xuống 12 bảng nếu cũng chấp nhận bỏ lịch sử chuyển trạng thái của `job_events` hoặc đã chuyển lịch sử sang hệ thống khác.

Đã kiểm kê bằng giao dịch PostgreSQL chỉ đọc và đối chiếu truy vấn của backend, ràng buộc, view và mã kiểm thử. Không chạy migration hay thay đổi dữ liệu. Checksum ghi trong `agent_migrations` khớp [0001_video.sql](../../backend/migrations/video/0001_video.sql). [Trình nạp migration](../../backend/database.py) chọn thư mục `migrations/video`. Bản `0001_shared.sql` nằm ngoài thư mục đó.

## 1. Kết quả từng bảng

Dung lượng tính theo KiB bằng `pg_total_relation_size`, bao gồm chỉ mục và vùng lưu dữ liệu lớn. Tổng 14 bảng là **1.080 KiB**, trong đó chỉ mục trực tiếp chiếm **576 KiB**. Đây là dung lượng cấp phát tại lúc đo, chưa bao gồm file media trên đĩa. Con số trong trình duyệt DB có thể khác theo thời điểm và cách tính.

| Bảng | Dòng | KiB | Đề xuất | Căn cứ |
|---|---:|---:|---|---|
| `projects` | 7 | 112 | Giữ | 3 dự án video, 4 dự án nhân vật. Khóa theo người dùng, phạm vi và mã ngoài. Một dự án có nhiều job và có thể nhận ảnh trước khi chạy. |
| `jobs` | 14 | 272 | Giữ | 4 job nhân vật, 4 kịch bản, 3 đồ họa và 3 video. Điều phối, trạng thái hiện tại, chống tạo trùng và khôi phục khi khởi động lại. |
| `job_attempts` | 15 | 72 | Giữ | Một job video đã chạy hai lần. Mỗi lần có thời gian, lỗi và cấu hình provider riêng. Lượt gọi AI, sự kiện và phiên bản tham chiếu lần chạy. |
| `job_events` | 69 | 64 | Có thể bỏ có điều kiện | 69 sự kiện trạng thái, chưa có sự kiện chỉ thay đổi tiến độ. Đây là lịch sử theo thứ tự, hữu ích khi điều tra job lỗi. |
| `job_links` | 6 | 48 | Có thể gộp vào `jobs` | 3 liên kết kịch bản, 3 đồ họa. Cả 6 khớp dữ liệu JSON, đúng loại và cùng dự án. Khóa ngoại hiện ngăn liên kết chéo dự án. |
| `messages` | 12 | 48 | Giữ | 8 tin nhân vật, 4 tin kịch bản. Backend lấy lại chat nhân vật trực tiếp từ bảng này. Các luồng chỉnh cảnh còn phân chia hội thoại theo `part_key`. |
| `versions` | 6 | 176 | Giữ | 3 bản phân tích và 3 kịch bản. Một job có thể tạo nhiều kết quả. Nội dung đầy đủ của cả 3 kịch bản đều khác phần `jobs.state.result`. |
| `version_inputs` | 3 | 40 | Giữ | Cả 3 kịch bản đều có nguồn phân tích. Preview có thể dùng nhiều cảnh, ảnh và kịch bản cùng lúc. Khi sửa, backend tra nguồn của preview trước để dùng lại cảnh. |
| `selections` | 3 | 32 | Giữ | 3 kịch bản đang chọn. Mỗi bước hoặc cảnh có tối đa một lựa chọn hiện tại, kèm mốc duyệt. Bản cũ hoàn thành muộn vẫn có thể vào lịch sử. |
| `usage_calls` | 68 | 96 | Giữ | 63 lượt thành công và 5 lượt lỗi. Mỗi UUID chống ghi trùng khi đọc lại nhật ký worker. Có thể thống kê theo lần chạy, bước, model và ngày. |
| `artifacts` | 0 | 24 | Giữ | Liên kết phiên bản với thư mục preview hoàn chỉnh, MP4 hoặc PNG phong cách. Hiện chưa có phiên bản nào thuộc ba loại này. |
| `project_images` | 0 | 24 | Giữ khi có upload | Ảnh gốc thuộc dự án, dùng qua `@image_N`. Cần ID, số thứ tự, loại, định dạng và mã kiểm tra để xác minh khi đọc lại. |
| `provider_configs` | 0 | 40 | Giữ khi hỗ trợ key theo user | API quản lý cấu hình, chọn mặc định theo user và agent, thu hồi key và liên kết tới lần chạy. Cả 15 lần chạy hiện có đều để trống `provider_config_id`. |
| `agent_migrations` | 1 | 32 | Giữ | Backend kiểm tra tên và checksum khi khởi động. Xóa bảng này trong khi còn các bảng khác khiến trình nạp phát hiện xung đột schema. |

**Giới hạn của mẫu.** Có 5 job hoàn thành, 9 job thất bại, trong đó cả 3 job đồ họa và 3 job video đều thất bại. Chưa có bản preview hoàn chỉnh, export hoặc style trong `versions`. Kết luận về các luồng chưa phát sinh dữ liệu dựa trên mã nguồn và kiểm thử đã có trong repo. Chưa chạy lại pipeline hay kiểm thử thay đổi schema. Công cụ báo cáo hoặc dịch vụ bên ngoài repo có thể có thêm truy vấn.

## 2. Hai quyết định có thể giảm số bảng

### Gộp `job_links` vào `jobs` nếu ba vai trò được cố định

[PgState.publish_videos](../../backend/state.py#L440) cập nhật bảng theo từng vai trò mỗi khi lưu job video. [VideoJobManager](../../backend/videos.py#L42) và [state_view](../../backend/project_state.py#L179) lại lấy ID từ `scriptJobId`, `graphicsJobId`, `exportJobId` trong trạng thái. Trong mã chạy của repo chưa thấy truy vấn đọc trực tiếp `job_links`. Giá trị riêng của bảng hiện tại là kiểm tra quan hệ, tính duy nhất theo vai trò và tra cứu ngược bằng chỉ mục.

| Phương án | Lợi ích | Điều kiện và chi phí |
|---|---|---|
| Giữ bảng, lấy bảng làm nguồn chính | Thêm vai trò dễ hơn, giữ khóa ngoại, một kịch bản có thể được nhiều video dùng | Nạp liên kết theo lô khi đọc danh sách, ghép lại các trường ID cho API và worker. Có thể giảm ghi ngay bằng cách chỉ cập nhật khi ID đổi. |
| Thêm ba cột UUID trên job video | Bỏ được một bảng, truy vấn trực tiếp ba vai trò | Các job loại khác có ba cột trống. Thêm vai trò cần migration. Phải xử lý việc xóa job con và chuyển đổi mã đọc, ghi JSON. |
| Chỉ giữ ID trong JSON | Ít thay đổi mã đọc | Mất kiểm tra khóa ngoại cùng dự án và xử lý liên kết khi job con bị xóa. Không khuyến nghị. |

Nếu chọn ba cột, đặt `script_job_id`, `graphics_job_id`, `export_job_id` trên **job video**. Mỗi cặp `(<cột ID>, project_id)` tham chiếu `jobs(id, project_id)`. Chặn tự trỏ, chỉ cho phép job video mang các liên kết này và kiểm tra loại job con ở lớp ghi hoặc bằng ràng buộc bổ sung. Khóa ngoại ghép hiện tại chỉ bảo đảm cùng dự án. Khi xóa job con cần xóa riêng tham chiếu tương ứng, tránh xóa dây chuyền sang job video hoặc đặt `project_id` thành NULL. Một cột `parent_id` trên job con sẽ làm mất khả năng nhiều video dùng chung kịch bản đã có.

### Bỏ `job_events` nếu chấp nhận mất lịch sử từng bước

[PgState.write](../../backend/state.py#L206) tăng `jobs.event_seq` và chèn một sự kiện khi đổi trạng thái, bước, lỗi hoặc tiến độ. Cả 14 job có thứ tự sự kiện liên tục, nhiều nhất 8 sự kiện mỗi job. [Luồng SSE](../../backend/project_events.py#L48) nhận thông báo trong bộ nhớ rồi đọc lại trạng thái dự án. Trong repo, [kiểm thử lịch sử bước](../../backend/test_database.py#L230) đọc trực tiếp bảng này.

- Nếu cần trả lời “lần chạy này đã qua những bước nào trước khi lỗi”, giữ bảng. Chỉ đặt thời hạn lưu khi đã có yêu cầu vận hành. Hiện chưa có cơ sở dung lượng để cắt lịch sử.
- Nếu chỉ cần trạng thái cuối của từng lần chạy, `job_attempts` đã có trạng thái, thời điểm và lỗi. Cần thêm thông tin bước cuối nếu muốn biết bước lỗi của từng lần thử cũ. Khi bỏ bảng phải sửa cả đoạn tăng `event_seq`, lệnh chèn, kiểm thử và tài liệu liên quan.
- Tránh nhét tất cả sự kiện vào mảng JSON trong `jobs`. Mảng sẽ tăng theo thời gian, phải ghi lại khi thêm sự kiện và khó xóa riêng các bản ghi cũ.

## 3. Những cặp có vẻ giống nhau nhưng nên tách

| Cặp bảng | Khác biệt quyết định |
|---|---|
| `jobs` và `job_attempts` | Job giữ cùng ID khi thử lại. Lượt gọi AI tham chiếu chính xác `(job_id, attempt)`. Chỉ giữ lần cuối sẽ làm mất lịch sử của lần trước. |
| `jobs` và `versions` | Job lỗi có thể không có kết quả. Job thành công có thể tạo nhiều phiên bản theo cảnh. [screenplay_bytes](../../backend/state.py#L596) lấy kịch bản từ `versions.data`. |
| `versions.parent_id` và `version_inputs` | Cha mô tả bản trước của cùng bước và phần. Đầu vào mô tả nhiều nguồn khác bước. [publish_snapshot](../../backend/state.py#L353) dùng đồng thời hai quan hệ khi chỉnh cảnh. |
| `versions` và `selections` | Có thể đưa cờ chọn và thời điểm duyệt vào phiên bản kèm unique index có điều kiện. Khi đó phải sửa dữ liệu lịch sử để đổi lựa chọn và xử lý cạnh tranh. Giữ con trỏ riêng giúp đổi bản an toàn hơn. Không thể suy ra bản đang chọn bằng `MAX(number)`. |
| `project_images` và `artifacts` | Ảnh đầu vào có thể tồn tại trước mọi job, được đọc theo user và dự án. File đầu ra sống theo vòng đời phiên bản, có thể là cả thư mục. Chỉ hợp nhất khi cần quản lý mọi file qua một kho chung. Khi đó cần phân biệt nguồn, kiểm tra chủ sở hữu và giữ các quy tắc riêng cho từng loại. Nếu chỉ cần danh sách file chung, có thể tạo view. |
| `usage_calls` và `job_events` | Một lượt gọi có UUID độc lập, token, model, kết quả và chi phí có thể thiếu. Một sự kiện được đánh số thứ tự theo job. Hai loại dữ liệu có cách đối soát và thời gian lưu khác nhau. |

**Ba bảng trống vẫn có đường đọc và ghi.** Xem [upload và tra cứu ảnh](../../backend/image_store.py#L77), [đọc preview và MP4](../../backend/state.py#L547), [API cấu hình provider](../../backend/provider_routes.py#L31) và [chọn key cho worker](../../backend/users.py#L180). Riêng `artifacts` đã xuất hiện trong `LEFT JOIN` khi [đọc trạng thái dự án](../../backend/project_state.py#L145), nên xóa bảng có thể làm lỗi cả dự án chưa có preview. Chỉ cân nhắc bỏ `provider_configs` nếu sản phẩm chuyển hẳn sang cấu hình máy chủ, đồng thời thay API, cơ chế chọn key và khóa ngoại liên quan.

## 4. Ưu tiên giảm dữ liệu trùng

1. **Liên kết job.** Cả 6 liên kết khớp hai chiều. Nếu giữ bảng, tránh ghi lại cùng giá trị ở mỗi lần đổi trạng thái. Sau đó thống nhất nguồn đọc cho API, danh sách dự án và worker.
2. **Yêu cầu ban đầu.** 6/6 giá trị `jobs.request` khác `{}` khớp `state.request` hoặc `state.config`. Tám job còn lại lưu `{}`. Cột này chỉ được gán khi chèn, còn `state` thay đổi khi cập nhật. Nếu cần giữ yêu cầu gốc, giữ cột và phân biệt rõ với cấu hình đang chạy. Chưa đủ căn cứ để bỏ.
3. **Hội thoại.** 4/4 tin nhắn kịch bản trùng `state.sourceContent` trong mẫu. Các lần sửa có thể lưu `instruction` hoặc nội dung từ file. Với nhân vật, [PgState.read](../../backend/state.py#L127) dựng lại hội thoại từ `messages`. Có thể áp dụng cách này cho các luồng chat còn lưu cả JSON sau khi kiểm tra thứ tự, cập nhật tin nhắn và khôi phục phiên.
4. **Danh sách dự án.** [postgres_project_data](../../backend/project_state.py#L129) nạp toàn bộ `state` của các job liên quan. Khi lịch sử tăng, ưu tiên đo dung lượng phản hồi và thời gian truy vấn, sau đó tách truy vấn danh sách rút gọn khỏi chi tiết. Cần giữ các job đang chạy và khả năng tìm MP4 thành công trước đó khi bản mới lỗi.

**Đối soát usage.** View `token_usage` tổng hợp đúng 68 lượt gọi từ 3 bảng `usage_calls`, `job_attempts`, `jobs`. Có 42 lượt đồ họa, 14 lượt nhân vật và 12 lượt kịch bản. Cả 68 lượt có số đo token, chưa lượt nào có `cost`. Chi phí thực tế chưa xác định. [Nhật ký worker](../../token_usage.py#L302) và [cơ chế ghi lại sau gián đoạn](../../backend/state.py#L468) dùng cùng UUID. Không cộng thêm số liệu từ `usage_calls.jsonl` hoặc `token_usage.json` vào tổng từ DB.

## 5. Kiểm tra nếu triển khai thay đổi sau này

- Tạo migration mới trong `backend/migrations/video/`. Giữ nguyên migration đã áp dụng để không vi phạm kiểm tra checksum. Sao lưu DB và storage cùng mốc trước khi chuyển đổi.
- Nếu gộp liên kết, chuyển dữ liệu sang cột mới, đối chiếu hai chiều theo dự án, video và vai trò. Chuyển mã đọc và ghi, kiểm tra API cũ, sau đó mới bỏ bảng cũ. Mẫu hiện tại chưa có liên kết export nên cần kiểm thử riêng trường hợp này.
- Kiểm tra nhiều video dùng lại một kịch bản, thử lại sau lỗi, hủy job, thay hoặc xóa job con, cách ly giữa dự án và user, SSE, khôi phục sau restart, duyệt ảnh, sửa cảnh, hoàn tác và tải MP4.
- So sánh số lượt gọi, số lỗi, token và tiền theo từng loại tiền trước và sau chuyển đổi. Xác nhận việc đọc lại nhật ký không làm tăng số lượt. Cập nhật [kiểm thử DB](../../backend/test_database.py), [kiểm thử SQL](schema_test.sql), tài liệu và ERD nếu đổi cấu trúc.

**Kết luận vận hành.** Hai bảng có thể tinh giản hiện chiếm tổng cộng 112 KiB kể cả chỉ mục. Đây là dung lượng hiện tại của hai bảng, không phải mức tiết kiệm ròng sau chuyển đổi. Lợi ích đáng xem xét nhất là giảm ghi trùng và làm rõ nguồn dữ liệu mà ứng dụng tin cậy.
