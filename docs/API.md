# Thống kê API của AI Video Studio

Backend công bố **60 endpoint trên 58 đường dẫn `/api/`** trong OpenAPI. Mỗi cặp phương thức HTTP và đường dẫn được tính là một endpoint. Có **30 GET, 29 POST và 1 DELETE**.

Trong 60 endpoint có **54 API chính** và **6 API tương thích**. Trong nhóm tương thích, 4 endpoint vẫn phục vụ yêu cầu và 2 endpoint đã ngừng xử lý, trả HTTP `410` với yêu cầu hợp lệ. Swagger (`/docs`), tài liệu OpenAPI (`/openapi.json`), tệp tĩnh và route bắt lỗi `404` nằm ngoài số đếm.

Trong cột **Input**, tham số trong `{}` thuộc đường dẫn, các trường JSON nằm sau chữ **Body**, và dấu `?` sau tên trường nghĩa là có thể bỏ qua. Cột **Output** ghi mã HTTP và dữ liệu trả về trong trường hợp thông thường. Khi bật `AGENT_SERVICE_TOKEN`, các endpoint cần header `X-Service-Token` và `X-User-Id`, riêng `/api/health` được miễn.

## Hệ thống và dự án · 5 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 1 | `GET /api/health` | Kiểm tra máy chủ có đủ công cụ dựng video. | — | `200` JSON gồm `ready`, `dependencies` và `storage` (`postgres` hoặc `file`). |
| 2 | `GET /api/projects` | Liệt kê các dự án đã lưu của người dùng. | — | `200` JSON `{projects}` gồm ID, tên và dữ liệu tóm tắt dự án. |
| 3 | `GET /api/projects/{project_id}/state` | Đọc trạng thái hiện tại của dự án. | `{project_id}`. | `200` JSON `ProjectState` gồm tác vụ đang chạy, kịch bản, đồ họa, preview, bản xuất và phiên sửa nếu có. |
| 4 | `GET /api/projects/{project_id}/events` | Theo dõi thay đổi trạng thái dự án theo thời gian thực. | `{project_id}`. | `200` luồng SSE `text/event-stream`, gửi `event: state` với `ProjectState` lúc kết nối và khi dữ liệu thay đổi. |
| 5 | `POST /api/images` | Tải ảnh minh họa hoặc ảnh tham chiếu lên dự án. | Body `projectId`, `number`, `kind` (`illustration` hoặc `reference`), `filename`, `dataUrl` (ảnh Base64). | `201` JSON gồm `id`, `number`, `kind`, `sha256`. |

## Tạo và sửa kịch bản · 3 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 6 | `POST /api/scripts` | Tạo kịch bản từ nội dung đầu vào. | Body `projectId`, `content`, `styleId?`, `images?` (mỗi ảnh gồm `number`, `kind`, `imageId`). | `202` JSON job kịch bản gồm `id`, `status` và thông tin tiến độ. |
| 7 | `GET /api/scripts/{script_id}` | Lấy tiến độ và kết quả của job tạo hoặc sửa kịch bản. | `{script_id}`. | `200` JSON job kịch bản với `status`, `stage`, `progress`, `error` hoặc `result` khi hoàn tất. |
| 8 | `POST /api/script-revisions` | Tạo bản sửa từ kịch bản đã lưu. | Body `projectId`, `baseScriptId`, `requestId`, `instruction`, `scope?` (`all`), `operation?` (`edit`). Nếu cần sửa một cảnh, nêu cảnh trong `instruction` và bỏ `sceneId`. | `202` JSON job sửa kịch bản. Dùng `id` để theo dõi qua `GET /api/scripts/{script_id}`. |

## Tạo video tự động · 3 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 9 | `POST /api/videos` | Khởi chạy quy trình tạo video từ nội dung đến MP4. | Body `projectId`, `content`, `categoryId`, `styleId`, `images?`, `scriptId?` để dùng lại kịch bản. | `202` JSON job video với `id` và trạng thái ban đầu. |
| 10 | `GET /api/videos/{video_id}` | Theo dõi tiến độ tạo video và lấy liên kết MP4. | `{video_id}`. | `200` JSON job video, có trạng thái, công đoạn và job con nếu đã tạo. Khi xuất xong, `export.result` có `videoUrl` và `downloadUrl`. |
| 11 | `POST /api/videos/{video_id}/cancel` | Dừng tác vụ tạo video. | `{video_id}`. | `200` JSON job video với trạng thái sau khi xử lý yêu cầu dừng. |

## Đồ họa và animation · 5 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 12 | `POST /api/graphics` | Tạo đồ họa từ kịch bản đã hoàn tất. | Body `projectId`, `scriptId`, `categoryId`, `styleId`, `previewOnly?` (mặc định `true`). | `202` JSON job đồ họa với `id` và trạng thái ban đầu. |
| 13 | `GET /api/graphics/{graphics_id}` | Đọc tiến độ, ảnh chờ duyệt và kết quả animation. | `{graphics_id}`. | `200` JSON job đồ họa. `previews` chứa thông tin ảnh khi có, `result.id` là ID preview khi hoàn tất. |
| 14 | `POST /api/graphics/{graphics_id}/confirm` | Duyệt ảnh thành phần và bắt đầu dựng animation. | `{graphics_id}` của job đang chờ xác nhận. | `202` JSON job đồ họa với trạng thái đã cập nhật. |
| 15 | `GET /api/graphics/{graphics_id}/previews/{filename}` | Mở ảnh thành phần để duyệt. | `{graphics_id}`, `{filename}` từ URL trong `previews[].assets[]`. | `200` tệp PNG (`image/png`). |
| 16 | `POST /api/animation-edits` | Chỉnh sửa HTML animation của video theo mô tả. | Body `projectId`, `baseSnapshotId`, `requestId`, `instruction`, `referenceImageIds?`. | `202` JSON job chỉnh sửa. Xem tiến độ và kết quả qua `animationEdit` trong trạng thái dự án. |

## Xem trước animation · 4 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 17 | `GET /api/previews/{snapshot_id}` | Đọc thông tin bản xem trước. | `{snapshot_id}`. | `200` JSON preview gồm ID, kích thước, thời lượng và `phases` với URL các đoạn đã sẵn sàng. |
| 18 | `GET /api/previews/{snapshot_id}/index.html` | Mở trình phát của bản xem trước hoàn chỉnh. | `{snapshot_id}`. | `200` tệp trình phát (`text/html`). |
| 19 | `GET /api/previews/{snapshot_id}/{filename}` | Mở HTML của một đoạn animation. | `{snapshot_id}`, `{filename}` từ `phases[].url`, ví dụ `phase_1.html`. | `200` tệp HTML của đoạn (`text/html`). |
| 20 | `GET /api/previews/{snapshot_id}/assets/{asset_path}` | Cấp tài nguyên cho trình phát preview. | `{snapshot_id}`, `{asset_path}` là đường dẫn tương đối của tài nguyên, có thể gồm thư mục con. | `200` tệp tài nguyên như ảnh, âm thanh, phông chữ, CSS hoặc JavaScript. |

## Xuất và tải MP4 · 3 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 21 | `POST /api/exports` | Khởi chạy xuất MP4 từ preview hoàn chỉnh. | Body `snapshotId`, `config` (`filename?`, `fps?` = `30`, `quality?` = `delivery`). Có thể gửi `config: {}` để dùng mặc định. | `202` JSON job xuất MP4 với `id` và trạng thái. |
| 22 | `GET /api/exports/{job_id}` | Xem tiến độ và kết quả xuất MP4. | `{job_id}`. | `200` JSON job xuất. Khi thành công, `result` có `videoUrl`, `downloadUrl` và `bytes`. |
| 23 | `GET /api/exports/{job_id}/file` | Phát MP4 trong trình duyệt hoặc tải xuống. | `{job_id}`, query `download?` (mặc định `false`), header `Range?` để lấy một phần tệp. | `200` tệp `video/mp4` hoặc `206` cho yêu cầu Range hợp lệ. `download=true` gửi tệp dưới dạng đính kèm. |

## Danh mục phong cách · 2 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 24 | `GET /api/style-config` | Lấy nhóm chủ đề và danh sách phong cách. | — | `200` JSON cấu hình gồm `categories` và `styles`. |
| 25 | `GET /api/styles/{style_id}/preview` | Mở ảnh mẫu của phong cách trong danh mục. | `{style_id}`. | `200` tệp PNG (`image/png`). |

## Tạo và chỉnh sửa phong cách · 8 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 26 | `POST /api/style-drafts` | Tạo hoặc mở lại bản nháp phong cách. | Body `projectId`, `categoryId`, `sourceStyleId?`, `fresh?`. | `201` JSON bản nháp gồm `id`, `revision` và `status`. |
| 27 | `GET /api/style-drafts/{draft_id}` | Đọc trạng thái, thiết kế và hội thoại của bản nháp. | `{draft_id}`. | `200` JSON bản nháp, gồm `revision`, hội thoại và `preview.imageUrl` khi có ảnh mẫu. |
| 28 | `POST /api/style-drafts/{draft_id}/messages` | Gửi mô tả hoặc ảnh tham khảo để AI chỉnh phong cách. | `{draft_id}` và body `revision`, `text?`, `images?` (mỗi ảnh gồm `filename`, `dataUrl`). Cần nội dung hoặc ảnh. | `202` JSON bản nháp đã cập nhật, có revision mới và trạng thái chờ xử lý. |
| 29 | `POST /api/style-drafts/{draft_id}/regenerate` | Tạo ảnh mẫu khác từ thiết kế hiện tại. | `{draft_id}` và body `revision`. | `202` JSON bản nháp đã cập nhật và đang chờ tạo lại ảnh. |
| 30 | `POST /api/style-drafts/{draft_id}/name` | Đổi tên hiển thị của bản nháp. | `{draft_id}` và body `revision`, `name`. | `200` JSON bản nháp với `displayName` mới. |
| 31 | `POST /api/style-drafts/{draft_id}/save` | Lưu phong cách vào danh mục hoặc cập nhật phong cách đã có. | `{draft_id}` và body `revision`, `name`, `baseStyleRevision?` (dùng khi cập nhật). | `200` JSON gồm `style` đã lưu và `config` danh mục. |
| 32 | `GET /api/style-drafts/{draft_id}/references/{image_id}.png` | Mở ảnh tham khảo đã gửi trong hội thoại. | `{draft_id}`, `{image_id}`. | `200` tệp PNG (`image/png`). |
| 33 | `GET /api/style-drafts/{draft_id}/versions/{revision}/{filename}` | Mở ảnh mẫu của một phiên bản bản nháp. | `{draft_id}`, `{revision}`, `{filename}` (`preview_style.png`). | `200` tệp ảnh mẫu PNG. |

## Thư viện nhân vật · 14 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 34 | `GET /api/styles/{style_id}/kits` | Liệt kê bộ kit từ thư viện nhân vật dùng chung. | `{style_id}`, query `origin?` (`upload` mặc định hoặc `ai`). | `200` JSON `{kits}`. |
| 35 | `GET /api/styles/{style_id}/characters` | Liệt kê nhân vật có thể dùng trong kịch bản. | `{style_id}`. | `200` JSON `{characters}`, mỗi nhân vật gồm `id` và `name`. |
| 36 | `POST /api/styles/{style_id}/kit-references` | Tải ảnh tham chiếu để bắt đầu tạo bộ kit bằng AI. | `{style_id}` và body `filename`, `dataUrl` (PNG, JPG hoặc WebP). | `201` JSON thông tin ảnh tham chiếu với `id` dùng làm `kit_id` và `imageUrl`. |
| 37 | `GET /api/styles/{style_id}/kit-sessions` | Liệt kê phiên tạo bộ kit bằng AI. | `{style_id}`. | `200` JSON `{sessions}`, phiên mới nhất đứng đầu. |
| 38 | `POST /api/styles/{style_id}/kits` | Thêm ảnh bộ kit có sẵn vào thư viện. | `{style_id}` và body `filename`, `dataUrl` (PNG, JPG, WebP hoặc SVG tĩnh). | `201` JSON thông tin bộ kit gồm `id`, `name`, `format`, `size` và `imageUrl`. |
| 39 | `POST /api/styles/{style_id}/kits/{kit_id}/name` | Đổi tên bộ kit. | `{style_id}`, `{kit_id}` và body `name`. | `200` JSON thông tin bộ kit với tên mới. |
| 40 | `POST /api/styles/{style_id}/kits/{kit_id}/delete` | Xóa bộ kit và cập nhật danh mục nhân vật. | `{style_id}`, `{kit_id}`. | `200` JSON `{id}` của bộ kit đã xóa. |
| 41 | `GET /api/styles/{style_id}/kits/{kit_id}` | Xem chi tiết, hội thoại và tiến độ tạo bộ kit. | `{style_id}`, `{kit_id}`. | `200` JSON gồm `kit`, `reference`, `status`, `chat`, `presets`, `animations`, `canChat` và `canResume`. |
| 42 | `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/name` | Đổi tên một tư thế hoặc chuyển động. | `{style_id}`, `{kit_id}`, `{output_id}` và body `name`. | `200` JSON thông tin kết quả với tên mới. |
| 43 | `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/delete` | Ẩn một kết quả khỏi thư viện. | `{style_id}`, `{kit_id}`, `{output_id}`. | `200` JSON gồm `id` của kit và `outputId` đã ẩn. |
| 44 | `POST /api/styles/{style_id}/kits/{kit_id}/chat` | Yêu cầu AI tạo tư thế hoặc chuyển động nhân vật. | `{style_id}`, `{kit_id}` và body `text`, `basePresetId?`. | `202` JSON chi tiết bộ kit với hội thoại và trạng thái lượt xử lý đã cập nhật. |
| 45 | `POST /api/styles/{style_id}/kits/{kit_id}/resume` | Chạy lại lượt tạo bộ kit bị lỗi hoặc gián đoạn. | `{style_id}`, `{kit_id}` của bộ kit có `canResume=true`. | `202` JSON chi tiết bộ kit với trạng thái lượt chạy lại. |
| 46 | `GET /api/styles/{style_id}/kits/{kit_id}/files/{relative}` | Mở tệp kết quả của bộ kit. | `{style_id}`, `{kit_id}`, `{relative}` từ URL tệp, có thể gồm thư mục con. | `200` tệp kết quả, ví dụ ảnh tư thế hoặc GIF chuyển động. |
| 47 | `GET /api/styles/{style_id}/kits/{kit_id}/image` | Mở ảnh đại diện của bộ kit. | `{style_id}`, `{kit_id}`. | `200` tệp ảnh tải lên, ảnh tham chiếu hoặc ảnh xem trước tùy nguồn. |

## Cải tiến Skill và duyệt tư thế nhân vật · 4 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 48 | `POST /api/skill-improvements` | Mở phiên cải tiến Skill và xem các tư thế PNG, GIF mới chờ duyệt. | Body `projectId`, `snapshotId` của preview Motion Canvas 2D hoàn chỉnh thuộc phong cách được hỗ trợ. | `202` JSON phiên cải tiến với `id`, `status`, `revision` và `mediaReview`. |
| 49 | `GET /api/skill-improvements/{session_id}` | Đọc tiến độ, kết quả phân tích, hội thoại và tư thế/GIF chờ lưu. | `{session_id}`. | `200` JSON phiên gồm `revision`, `status`, `analysis`, `messages`, `mediaReview` và cờ `outdated`. |
| 50 | `POST /api/skill-improvements/{session_id}/messages` | Trao đổi với AI để cập nhật phong cách hoặc lưu/bỏ tư thế và GIF đang chờ. | `{session_id}` và body `revision`, `requestId`, `text`, `analysisId` của phân tích hiện tại và/hoặc `mediaReviewId` từ `mediaReview.id`. | `202` JSON phiên đã cập nhật với trạng thái xử lý lượt trao đổi. |
| 51 | `POST /api/skill-improvements/{session_id}/reanalyze` | Phân tích lại bản xem trước mới nhất. | `{session_id}` và body `revision`, `requestId`. | `202` JSON phiên với trạng thái phân tích lại. |

## Cấu hình nhà cung cấp AI · 3 API

Các API nhóm này cần kết nối PostgreSQL qua `AGENT_DATABASE_URL`.

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 52 | `GET /api/provider-configs` | Liệt kê cấu hình AI của người dùng và endpoint được phép. | — | `200` JSON gồm `configs`, `provider`, `endpoints`. Mỗi cấu hình hiển thị `keyLast4`. |
| 53 | `POST /api/provider-configs` | Lưu cấu hình model và khóa API cho người dùng. | Body `model`, `apiKey`, `name?`, `endpointId?`, `isDefault?`, `agentId?`. | `201` JSON cấu hình gồm `id`, model, endpoint, phạm vi agent và `keyLast4`. |
| 54 | `DELETE /api/provider-configs/{config_id}` | Xóa cấu hình AI đã lưu. | `{config_id}` dạng UUID. | `204`, body rỗng. |

## API tương thích · 6 API

| STT | Tên API | Mục đích | Input | Output |
| --- | --- | --- | --- | --- |
| 55 | `POST /api/previews` | Giữ đường dẫn cũ cho `POST /api/graphics`. | Body `projectId`, `scriptId`, `categoryId`, `styleId`, `previewOnly?`. | `202` JSON job đồ họa, giống `POST /api/graphics`. |
| 56 | `GET /api/exports/{job_id}/video` | Phát MP4 qua đường dẫn cũ. | `{job_id}`, header `Range?`. | `200` tệp `video/mp4` phát trực tiếp hoặc `206` cho yêu cầu Range hợp lệ. |
| 57 | `GET /api/exports/{job_id}/download` | Tải MP4 qua đường dẫn cũ. | `{job_id}`, header `Range?`. | `200` tệp `video/mp4` dưới dạng đính kèm hoặc `206` cho yêu cầu Range hợp lệ. |
| 58 | `GET /api/phase-edits/{session_id}` | Đọc lịch sử phiên sửa từng đoạn đã lưu. | `{session_id}`. | `200` JSON phiên sửa cũ gồm trạng thái và lịch sử. |
| 59 | `POST /api/phase-edits` | Báo luồng mở phiên sửa từng đoạn đã ngừng. | Body cũ `projectId`, `snapshotId`. | `410` JSON `detail` hướng sang `POST /api/script-revisions`. |
| 60 | `POST /api/phase-edits/{session_id}/phases/{phase_id}/messages` | Báo luồng gửi yêu cầu sửa từng đoạn đã ngừng. | `{session_id}`, `{phase_id}` và body cũ `revision`, `requestId`, `text`, `time?`. | `410` JSON `detail` hướng sang `POST /api/script-revisions`. |

Đối chiếu OpenAPI do `backend.app:app` sinh tại `/openapi.json` và giá trị trả về trong các route. [Route chính](../backend/app.py) · [Swagger metadata](../backend/api_docs.py)
