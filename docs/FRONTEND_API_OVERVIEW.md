# Tổng quan API dành cho frontend

Tài liệu này giúp nắm các chức năng và thứ tự kết nối. Khi cần kiểu dữ liệu, ví dụ JSON hoặc lỗi chi tiết, xem [FRONTEND_API_GUIDE.md](FRONTEND_API_GUIDE.md). Luồng tạo video và SSE được tóm tắt riêng trong [VIDEO_FLOW_EVENTS.md](VIDEO_FLOW_EVENTS.md). Đối chiếu source hiện tại ngày 17/12/2026.

## 1. Có bao nhiêu API cần tích hợp?

Backend chính có **58 endpoint**, tính mỗi cặp method + đường dẫn là một endpoint. Tham số khác nhau không được tính thành API mới: phát và tải MP4 bằng `/file` vẫn là một endpoint.

Nếu dùng API tổng hợp và hỗ trợ toàn bộ tính năng giao diện được mô tả bên dưới, bộ API bàn giao gồm:

- **34 API nghiệp vụ JSON:** gửi yêu cầu, đọc danh sách, lấy trạng thái và hội thoại.
- **1 luồng SSE:** backend đẩy trạng thái dự án khi tác vụ thay đổi.
- **9 đường dẫn tài nguyên:** ảnh, HTML preview, audio và MP4; trình duyệt tải theo URL được trả về.
- Tổng cộng **44 endpoint dành cho giao diện**, bao gồm các lựa chọn tùy theo tính năng muốn triển khai. Đây không phải 44 API đều bắt buộc cho mọi giao diện.

**14 endpoint còn lại:** 10 API chạy từng bước hoặc đọc riêng (có thể dùng thay cách tổng hợp), 1 API kiểm tra hệ thống và 3 API cũ. Tổng: **44 + 10 + 1 + 3 = 58**.

**Để bắt đầu:** luồng tạo video với tiến độ SSE và xem/tải MP4 cần **4 endpoint số 3, 4, 7 và 58**; thêm số 1 nếu lấy danh sách phong cách từ backend này, số 11 nếu tải ảnh. Các chức năng thư viện, chat và chỉnh sửa bổ sung API theo từng nhóm bên dưới.

Chưa tính các trang tài liệu API và giao diện web có sẵn vào con số trên. Không có một bộ API HTTP “nội bộ” riêng được bảo vệ; các API thành phần vẫn gọi được nhưng thường không cần gọi từ luồng tạo video tổng hợp.

**Lộ trình triển khai:** làm nhóm tạo video cơ bản trước, thêm danh sách dự án và upload ảnh, rồi triển khai các màn hình sửa/chat theo nhu cầu. Cùng một API dùng lại giữa nhiều luồng chỉ được đếm một lần.

### Cách đọc các bảng

- **Bắt buộc:** cần cho chức năng tương ứng, nếu giao diện có chức năng đó.
- **Tùy chọn:** chỉ tích hợp khi có nút hoặc màn hình tương ứng.
- **Tài nguyên:** dùng URL cho ảnh, iframe, audio hoặc video; không phải lúc nào cũng cần tự viết một lời gọi lấy dữ liệu.
- **Thành phần / đọc riêng:** không cần gọi thêm nếu API tổng hợp đã cung cấp đủ dữ liệu.
- **Cũ:** frontend mới không cần tích hợp.

Nhãn nằm ở cột **Mục đích sử dụng** để các bảng luôn có đúng 5 cột. Số 1–57 giữ nguyên để đối chiếu tài liệu trước; SSE mới là số 58.

`{...}` trong URL là mã lấy từ lần gọi trước. Trường ghi “nếu có” có thể bỏ qua. “Theo dõi định kỳ” (polling) là gọi GET lặp lại để cập nhật kết quả.

## 2. Tạo video cơ bản — 10 endpoint

Người dùng nhập nội dung, chọn phong cách và bấm **Tạo**. Backend tự xử lý đến MP4; giao diện không phải gọi từng bước tạo kịch bản, đồ họa và xuất video.

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 1 | `GET /api/style-config` | **Bắt buộc:** hiển thị các lựa chọn phong cách. | Không có. | Nhóm chủ đề (`categories`), phong cách (`styles`) và lựa chọn mặc định. |
| 2 | `GET /api/styles/{style_id}/preview` | **Tài nguyên, tùy chọn:** ảnh mẫu trên thẻ phong cách. | Mã phong cách đã chọn. | File ảnh mẫu. |
| 3 | `POST /api/videos` | **Bắt buộc:** nút Tạo video. | Mã dự án (`projectId`), nội dung (`content`), nhóm (`categoryId`), phong cách (`styleId`). Thêm danh sách ảnh (`images`) hoặc mã kịch bản đã lưu (`scriptId`) nếu có. | Mã tác vụ video (`id`), trạng thái (`status`) và bước đang xử lý (`stage`). |
| 4 | `GET /api/projects/{project_id}/state` | **Đọc khi mở lại hoặc mất kết nối:** lấy trạng thái hiện tại; có thể dùng để dự phòng nếu SSE không hoạt động. | Mã dự án trong URL. | Công việc đang chạy (`activeTasks`), kịch bản (`script`), đồ họa (`graphics`), preview (`preview`), lần xuất mới (`export`), video thành công gần nhất (`lastSuccessfulExport`) và lỗi. |
| 58 | `GET /api/projects/{project_id}/events` | **Nhận tiến độ chủ động:** mở một kết nối SSE cho dự án. | Mã dự án trong URL; trình duyệt dùng `EventSource`. | Sự kiện `state` chứa toàn bộ ProjectState lúc kết nối và mỗi khi thay đổi; comment `ping` giữ kết nối. |
| 5 | `POST /api/videos/{video_id}/cancel` | **Tùy chọn:** nút Dừng tạo video. | Mã tác vụ video; không cần nội dung gửi thêm. | Trạng thái sau yêu cầu dừng; tác vụ đang chạy chuyển sang `cancelled` khi dừng. |
| 6 | `POST /api/exports` | **Tùy chọn ở luồng cơ bản; cần khi xuất lại sau sửa phase:** nút Xuất lại video. | Mã preview (`snapshotId`) và cấu hình xuất (`config`); có thể gửi `config` rỗng để dùng mặc định, hoặc đặt tên bằng `config.filename`. | Mã tác vụ xuất và trạng thái ban đầu. |
| 7 | `GET /api/exports/{job_id}/file` | **Tài nguyên, bắt buộc để xem/tải MP4.** | Dùng URL video được trả về; thêm `download=true` để tải xuống. | File MP4 để phát trực tiếp hoặc tải về. |
| 8 | `GET /api/previews/{snapshot_id}/{filename}` | **Tài nguyên, cần nếu xem animation theo cảnh.** | Dùng URL trong danh sách cảnh preview (`phases[].url`). | HTML của cảnh để hiển thị trong iframe. |
| 9 | `GET /api/previews/{snapshot_id}/assets/{asset_path:path}` | **Tài nguyên, đi kèm preview:** tải audio, ảnh và các tài nguyên của cảnh. | Dùng URL backend trả về; trang preview cũng tự tải các tài nguyên cần thiết. | File audio, ảnh hoặc tài nguyên tương ứng. |

**Thao tác trên giao diện:** mở màn hình → chọn phong cách → nhập nội dung → bấm Tạo → lưu mã tác vụ → mở `/events` để nhận trạng thái → hiển thị cảnh và MP4 khi có kết quả. Đọc `/state` khi mở lại trang hoặc cần khôi phục sau lỗi kết nối. Lần tạo đầu đã tự xuất MP4; chỉ gọi `/exports` khi muốn xuất lại. Có thể bỏ phần HTML preview nếu giao diện chỉ cần xem MP4.

**Cách chọn kết quả:** lấy liên kết phát/tải trong `lastSuccessfulExport.result`. Nếu lần xuất mới đang chạy hoặc lỗi, video thành công trước đó vẫn có thể xem được. Preview hoặc MP4 này có thể thuộc bản nội dung cũ, nên giao diện cần phân biệt với lần tạo đang thực hiện.

## 3. Quản lý dự án và ảnh — 2 endpoint

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 10 | `GET /api/projects` | **Bắt buộc nếu có thư viện dự án:** mở lại dự án đã có dữ liệu. | Không có. | Danh sách dự án (`projects`), tiêu đề, nội dung, phong cách và kết quả đã lưu nếu có. |
| 11 | `POST /api/images` | **Bắt buộc nếu cho đính kèm ảnh:** tải từng ảnh lên trước khi tạo video. | Mã dự án (`projectId`), số thứ tự ảnh (`number`), loại ảnh (`kind`), tên file (`filename`) và dữ liệu ảnh (`dataUrl`). | Mã ảnh (`id`), số thứ tự và loại ảnh. Dùng mã này làm `imageId` khi tạo video. |

**Thao tác trên giao diện:** frontend tự tạo mã dự án và giữ bản nháp → người dùng chọn ảnh → upload từng ảnh → gửi danh sách mã ảnh vào API Tạo video. Loại `reference` là ảnh tham khảo; `illustration` là ảnh minh họa dùng trong cảnh. Số thứ tự ảnh cho phép người dùng nhắc `@image_1`, `@image_2` trong nội dung.

**Giới hạn ảnh hưởng giao diện:** chưa có API tạo, đổi tên, lưu bản nháp hoặc xóa dự án trên server. Danh sách dự án được khôi phục từ kết quả đã có; dự án mới chưa tạo xong có thể chưa xuất hiện. Cũng chưa có API xóa riêng ảnh upload. Ảnh nhận JPG/PNG/WEBP, tối đa khoảng 5 MB mỗi file.

## 4. Sửa kịch bản — 1 endpoint thêm, dùng lại API theo dõi và tạo video

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 12 | `POST /api/script-revisions` | **Bắt buộc nếu có sửa kịch bản:** sửa toàn bộ, sửa một cảnh hoặc hoàn tác. | Mã dự án (`projectId`), kịch bản hiện tại (`baseScriptId`), mã yêu cầu (`requestId`). Khi sửa: nội dung cần thay đổi (`instruction`), phạm vi (`scope`: `all` hoặc `scene`); sửa một cảnh cần mã cảnh (`sceneId`). Hoàn tác dùng `operation=undo`. | Mã tác vụ sửa và trạng thái. Khi hoàn tất, API theo dõi trả các cảnh mới và nội dung nguồn đã cập nhật (`sourceContent`). |

**Thao tác trên giao diện:** lấy kịch bản hiện tại từ `/state.script` → người dùng nhập yêu cầu sửa → gửi API trên → theo dõi `/state` đến khi xong → cập nhật nội dung và các cảnh → bấm Tạo video với `scriptId` mới. Hoàn tác dùng cùng API với mã yêu cầu mới.

**Điểm cần nhớ:** sửa kịch bản chưa tự thay video. Muốn video theo nội dung mới phải gọi `/api/videos`; gọi `/api/exports` chỉ xuất từ preview đã có. Chức năng sửa hiện giữ số lượng, thứ tự và mã cảnh; chưa phải chức năng thêm/xóa cảnh tùy ý.

## 5. Chat và quản lý nhân vật — 14 endpoint

Thư viện nhân vật được dùng chung. Trong các URL dưới, frontend có thể dùng `style_id=shared`, không cần tạo thư viện riêng cho từng phong cách.

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 13 | `POST /api/styles/{style_id}/kit-references` | **Bắt buộc cho luồng tạo từ ảnh nguồn:** đăng ký nhân vật mới. | Tên file (`filename`) và dữ liệu ảnh (`dataUrl`). | Mã nhân vật (`id`), tên và URL ảnh nguồn. |
| 14 | `GET /api/styles/{style_id}/kits/{kit_id}` | **Bắt buộc:** mở chi tiết, hội thoại và theo dõi tạo nhân vật. | Mã nhân vật (`kit_id`). | Ảnh nguồn (`reference`), hội thoại (`chat`), tư thế (`presets`), chuyển động (`animations`), trạng thái, lỗi và khả năng chat/chạy tiếp (`canChat`, `canResume`). |
| 15 | `POST /api/styles/{style_id}/kits/{kit_id}/chat` | **Bắt buộc:** yêu cầu tạo/chỉnh tư thế PNG hoặc chuyển động GIF. | Mô tả (`text`); mã tư thế làm mẫu (`basePresetId`) nếu muốn chỉnh tiếp từ kết quả có sẵn. | Chi tiết nhân vật với lượt chat đã nhận; kết quả được cập nhật sau khi xử lý. |
| 16 | `GET /api/styles/{style_id}/kits/{kit_id}/files/{relative:path}` | **Tài nguyên, cần để hiển thị kết quả chat.** | Dùng URL ảnh/GIF được backend trả về. | File ảnh, GIF hoặc dữ liệu kết quả được phép đọc. |
| 17 | `GET /api/styles/{style_id}/kit-sessions` | **Bắt buộc nếu mở lại chat:** liệt kê nhân vật/phiên đã lưu. | Không có dữ liệu ngoài mã thư viện. | Danh sách phiên (`sessions`) gồm mã, tên, thời gian và trạng thái. |
| 18 | `GET /api/styles/{style_id}/kits` | **Bắt buộc nếu có thư viện kết quả:** xem kit đã tải hoặc do AI tạo. | Chọn `origin=ai` để lấy kết quả AI; mặc định `origin=upload` lấy ảnh kit tải sẵn. | Danh sách nhân vật (`kits`); thư viện AI có các thẻ kết quả con (`outputs`) và URL ảnh/GIF. |
| 19 | `GET /api/styles/{style_id}/characters` | **Tùy chọn:** gợi ý nhân vật khi người dùng gõ `@`. | Không có dữ liệu ngoài mã thư viện. | Mã và tên các nhân vật dùng được (`characters`). |
| 20 | `POST /api/styles/{style_id}/kits/{kit_id}/resume` | **Tùy chọn:** nút Chạy tiếp sau lỗi hoặc gián đoạn. | Mã nhân vật; không cần mô tả mới. | Chi tiết nhân vật sau khi xếp hàng lại lượt cũ. |
| 21 | `POST /api/styles/{style_id}/kits/{kit_id}/name` | **Tùy chọn:** đặt/đổi tên toàn bộ nhân vật. | Tên mới (`name`). | Thông tin nhân vật với tên mới. |
| 22 | `POST /api/styles/{style_id}/kits/{kit_id}/delete` | **Tùy chọn:** xóa toàn bộ nhân vật. | Mã nhân vật. | Mã nhân vật đã xóa. |
| 23 | `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/name` | **Tùy chọn:** đổi tên một thẻ PNG/GIF. | Mã thẻ kết quả (`output_id`) và tên mới (`name`). | Thẻ kết quả với tên đã cập nhật. |
| 24 | `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/delete` | **Tùy chọn:** gỡ riêng một thẻ kết quả khỏi thư viện. | Mã nhân vật và mã thẻ kết quả. | Mã nhân vật và thẻ đã được gỡ. |
| 25 | `POST /api/styles/{style_id}/kits` | **Tùy chọn:** tab tải kit có sẵn. | Tên file (`filename`) và dữ liệu ảnh (`dataUrl`). | Thông tin kit đã lưu, mã kit và URL ảnh. |
| 26 | `GET /api/styles/{style_id}/kits/{kit_id}/image` | **Tài nguyên, tùy chọn:** ảnh đại diện của kit. | Dùng URL ảnh trả về nếu có dạng đường dẫn này. | File ảnh đại diện. |

**Thao tác trên giao diện:** tải ảnh nguồn → lưu mã nhân vật → đặt tên nếu cần → gửi mô tả qua `/chat` → theo dõi GET chi tiết nhân vật → hiển thị PNG/GIF và phản hồi. Muốn chỉnh tiếp một kết quả, gửi `presetId` của kết quả đó làm `basePresetId`. Mở lại chat bằng danh sách `/kit-sessions`; xem các thẻ đã có bằng `/kits?origin=ai`.

**Phân biệt hai cấp quản lý:** một nhân vật có nhiều tư thế/chuyển động. Xóa nhân vật xóa cả nguồn, kết quả và lịch sử chat liên quan. Gỡ một thẻ kết quả chỉ loại kết quả đó khỏi thư viện công khai; nhân vật và lịch sử chat vẫn có thể còn. Chưa có API xóa riêng lịch sử chat hoặc khôi phục thẻ đã gỡ.

**Theo dõi:** dùng GET chi tiết kit, không dùng `/state` của dự án. Chỉ tiếp tục polling khi `queued` hoặc `running`. `review_passed` là kết quả đạt kiểm tra; `needs_revision` là cần chỉnh tiếp. Khi `canResume=true`, nút Chạy tiếp dùng `/resume`. Không đổi tên/xóa khi nhân vật đang được xử lý. Ảnh nguồn AI phải là PNG/JPG/WEBP tĩnh; SVG chỉ dùng ở tab kit tải sẵn và không chat AI được.

## 6. Tạo và sửa phong cách — 8 endpoint thêm

Danh mục phong cách và ảnh mẫu của style đã lưu dùng lại API số 1–2.

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 27 | `POST /api/style-drafts` | **Bắt buộc:** mở chat tạo hoặc chỉnh phong cách. | Mã dự án (`projectId`), nhóm chủ đề (`categoryId`). Nếu sửa style đã lưu: thêm mã phong cách gốc (`sourceStyleId`). Muốn phiên mới: `fresh=true`. | Bản nháp với mã phiên (`id`), phiên bản (`revision`), hội thoại và ảnh mẫu nếu đã có. |
| 28 | `GET /api/style-drafts/{draft_id}` | **Bắt buộc:** theo dõi và mở lại hội thoại phong cách. | Mã bản nháp. | Trạng thái, hội thoại (`messages`), thiết kế (`design`), ảnh mẫu (`preview`) và lỗi. |
| 29 | `POST /api/style-drafts/{draft_id}/messages` | **Bắt buộc:** mô tả hoặc chỉnh phong cách bằng chat. | Phiên bản hiện tại (`revision`), lời mô tả (`text`) và ảnh tham khảo (`images`) nếu có. | Bản nháp sau khi nhận yêu cầu; ảnh mẫu mới được trả qua GET khi xong. |
| 30 | `POST /api/style-drafts/{draft_id}/save` | **Bắt buộc để dùng style mới:** lưu vào danh mục chọn phong cách. | Tên (`name`), phiên bản bản nháp (`revision`) và phiên bản style gốc (`baseStyleRevision`) backend đã trả; tạo mới dùng giá trị rỗng `null`. | Phong cách đã lưu (`style`) và danh mục cập nhật (`config`). |
| 31 | `GET /api/style-drafts/{draft_id}/versions/{revision}/{filename:path}` | **Tài nguyên, cần để xem ảnh mẫu bản nháp.** | Dùng URL ảnh trong `preview.imageUrl`. | Ảnh mẫu phong cách. |
| 32 | `POST /api/style-drafts/{draft_id}/regenerate` | **Tùy chọn:** nút Tạo lại ảnh mẫu. | Phiên bản bản nháp hiện tại (`revision`). | Bản nháp được xếp hàng tạo ảnh mẫu mới. |
| 33 | `POST /api/style-drafts/{draft_id}/name` | **Tùy chọn:** đổi tên hiển thị trước khi lưu. | Phiên bản hiện tại (`revision`) và tên (`name`). | Bản nháp với tên hiển thị mới. |
| 34 | `GET /api/style-drafts/{draft_id}/references/{image_id}.png` | **Tài nguyên, cần nếu chat có ảnh tham khảo:** hiển thị lại ảnh đã gửi. | Mã ảnh trong hội thoại (`messages[].images[].id`). | File ảnh tham khảo. |

**Thao tác trên giao diện:** mở bản nháp → nhập mô tả/ảnh → gửi chat → theo dõi GET bản nháp → xem ảnh mẫu → đặt tên và Lưu → cập nhật danh sách phong cách theo `config` trả về. Tạo lại ảnh mẫu là một lượt xử lý mới và cần tiếp tục theo dõi.

**Điểm cần nhớ:** mẫu phong cách là ảnh tĩnh. Chỉ sửa được style do người dùng tạo; không phải mọi style có sẵn đều cho sửa qua màn hình này. Tối đa 5 ảnh tham khảo cộng dồn trong một bản nháp. Không có API xóa style đã lưu. Khi tạo ảnh mới bị lỗi, ảnh mẫu cũ có thể vẫn được giữ để xem.

## 7. Sửa phase — 5 endpoint thêm

“Phase” là một cảnh animation đã dựng. Luồng này sửa phần nhìn; khác sửa nội dung kịch bản ở nhóm 4.

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 35 | `POST /api/phase-edits` | **Bắt buộc:** mở phiên sửa từ preview. | Mã dự án (`projectId`) và mã preview (`snapshotId`). | Mã phiên sửa, phiên bản hiện tại (`revision`), preview và hội thoại theo cảnh (`threads`). |
| 36 | `GET /api/phase-edits/{session_id}` | **Bắt buộc khi có khung chat:** theo dõi sửa và đọc hội thoại đầy đủ. | Mã phiên sửa. | Trạng thái, lỗi, phiên bản mới nhất, hội thoại và preview đã được chấp nhận (`snapshot`). |
| 37 | `POST /api/phase-edits/{session_id}/phases/{phase_id}/messages` | **Bắt buộc:** yêu cầu sửa bố cục, chữ, hình ảnh hoặc chuyển động. | Mã cảnh; phiên bản hiện tại (`revision`), mã yêu cầu (`requestId`), mô tả (`text`) và ảnh (`images`) nếu có. Có thể thêm thời điểm đang xem trong cảnh (`time`, giây; mặc định 0). | Phiên sửa với yêu cầu mới đã nhận; kết quả cập nhật qua GET. |
| 38 | `POST /api/phase-edits/{session_id}/phases/{phase_id}/undo` | **Tùy chọn:** hoàn tác lần sửa gần nhất của cảnh đang chọn. | Mã cảnh, phiên bản hiện tại (`revision`) và mã yêu cầu mới (`requestId`). | Phiên sửa với tác vụ hoàn tác; khi xong có preview cập nhật. |
| 39 | `GET /api/phase-edits/{session_id}/images/{image_id}` | **Tài nguyên, cần nếu gửi ảnh:** hiển thị lại ảnh đính kèm trong chat. | Dùng URL ảnh backend trả về trong hội thoại. | File ảnh đính kèm. |

**Thao tác trên giao diện:** chọn cảnh → mở phiên sửa → gửi yêu cầu → theo dõi GET phiên → cập nhật preview. Sửa xong, muốn MP4 mới thì gọi lại `/api/exports` với `snapshot.id` mới. Không cần gọi Tạo video từ đầu cho bước xuất này. Có thể dùng `/state` để cập nhật tổng thể dự án, nhưng hội thoại đầy đủ vẫn lấy từ phiên sửa.

**Điểm cần nhớ:** mở phiên sửa mới cần preview hoàn chỉnh và đã có lần xuất MP4 thành công. Sửa phase giữ nguyên lời đọc, audio, thời lượng và thứ tự cảnh. Mỗi phiên chỉ xử lý một yêu cầu tại một thời điểm. Ảnh gửi trong chat chọn làm tham khảo (`useAs=reference`) hoặc dùng trực tiếp trong cảnh (`useAs=asset`); tối đa 5 ảnh mỗi lượt. Câu hỏi giải thích có thể chỉ trả lời, không tạo preview mới.

## 8. Cải tiến Skill — 4 endpoint thêm

Đây là màn hình rút kinh nghiệm từ những lần sửa phase để cải thiện phong cách cho video tạo về sau. “Skill” ở đây là các quy tắc hướng dẫn tạo hình và chuyển động của phong cách.

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 40 | `POST /api/skill-improvements` | **Bắt buộc:** mở phân tích cải tiến từ video hiện tại. | Mã dự án (`projectId`) và preview (`snapshotId`). | Mã phiên và trạng thái phân tích; có thể mở lại phiên đã có. |
| 41 | `GET /api/skill-improvements/{session_id}` | **Bắt buộc:** theo dõi phân tích, trao đổi và kết quả cập nhật. | Mã phiên. | Danh sách đề xuất (`analysis.items`), hội thoại (`messages`), trạng thái, lỗi và dấu hiệu phân tích đã cũ (`outdated`). |
| 42 | `POST /api/skill-improvements/{session_id}/messages` | **Bắt buộc để trao đổi/áp dụng:** hỏi thêm hoặc yêu cầu cập nhật các mục được chọn. | Phiên bản hiện tại (`revision`), mã yêu cầu (`requestId`), mã phân tích (`analysisId`) và nội dung (`text`), ví dụ “Cập nhật mục 1 và 2”. | Phiên đã nhận yêu cầu; sau khi xong cho biết đề xuất nào đã áp dụng (`applied`) và phiên bản phong cách mới. |
| 43 | `POST /api/skill-improvements/{session_id}/reanalyze` | **Cần khi kết quả đã cũ:** nút Phân tích lại. | Phiên bản hiện tại (`revision`) và mã yêu cầu mới (`requestId`). | Phiên đang phân tích lại; kết quả mới có mã phân tích mới. |

**Thao tác trên giao diện:** mở phân tích → theo dõi GET phiên → hiển thị các đề xuất → người dùng hỏi hoặc yêu cầu cập nhật → theo dõi đến khi xong → tải lại danh mục phong cách nếu đã lưu thay đổi. Khi `outdated=true`, cần phân tích lại trước khi áp dụng.

**Điểm cần nhớ:** chỉ hỗ trợ Character Cartoon, Art Line và Data Visualization. Có thể không có đề xuất nào nếu chưa có thay đổi đủ rõ. Hỏi giải thích không tự cập nhật Skill. Cập nhật thành công ảnh hưởng lần tạo video sau, không thay video đang xem. Chức năng này có API theo dõi riêng, không nằm trong `/state` của dự án.

## 9. API thành phần và đọc riêng — 10 endpoint không cần gọi thêm khi đã dùng luồng tổng hợp

Chỉ triển khai nhóm này nếu thiết kế giao diện muốn chạy riêng từng bước hoặc cần đọc một bản kết quả cụ thể. Không gọi đồng thời cả hai cách cho cùng một thao tác tạo video.

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 44 | `POST /api/scripts` | **Thành phần:** tạo kịch bản để duyệt trước khi dựng video. | Mã dự án (`projectId`), nội dung (`content`), ảnh đã upload (`images`) và phong cách (`styleId`) nếu có. | Mã tác vụ kịch bản và trạng thái ban đầu. |
| 45 | `GET /api/scripts/{script_id}` | **Đọc riêng:** theo dõi chính xác một lần tạo/sửa kịch bản. | Mã tác vụ kịch bản. | Trạng thái, lỗi và tiêu đề/các cảnh khi thành công. |
| 46 | `POST /api/graphics` | **Thành phần:** dựng đồ họa từ kịch bản đã có. | Mã dự án, kịch bản, nhóm và phong cách; `previewOnly=true` nếu muốn duyệt ảnh trước. | Mã tác vụ đồ họa, tiến độ và kết quả xuất hiện dần. |
| 47 | `GET /api/graphics/{graphics_id}` | **Đọc riêng:** theo dõi đồ họa hoặc màn hình duyệt ảnh. | Mã tác vụ đồ họa. | Tiến độ, danh sách ảnh và preview nếu có. |
| 48 | `POST /api/graphics/{graphics_id}/confirm` | **Thành phần:** xác nhận ảnh để dựng tiếp animation. | Mã tác vụ đồ họa đang chờ xác nhận. | Trạng thái sau xác nhận, tiếp tục xử lý. |
| 49 | `GET /api/graphics/{graphics_id}/previews/{filename}` | **Tài nguyên của luồng thành phần:** xem ảnh cần duyệt. | Dùng URL ảnh trong kết quả đồ họa. | File PNG thành phần. |
| 50 | `GET /api/videos/{video_id}` | **Đọc riêng:** xem một lần tạo video theo mã tác vụ. | Mã tác vụ video. | Trạng thái video và các bước con. |
| 51 | `GET /api/previews/{snapshot_id}` | **Đọc riêng:** mở đúng một bản preview cụ thể. | Mã preview. | Danh sách cảnh và thông tin preview. |
| 52 | `GET /api/previews/{snapshot_id}/index.html` | **Tài nguyên thay thế:** xem trình phát toàn bộ preview có sẵn. | Mã preview hoàn chỉnh. | Trang HTML phát các cảnh. |
| 53 | `GET /api/exports/{job_id}` | **Đọc riêng:** theo dõi chính xác một lần xuất MP4. | Mã tác vụ xuất. | Tiến độ, lỗi và liên kết MP4 khi xong. |

**Thao tác nếu có màn hình duyệt từng bước:** Tạo kịch bản → theo dõi và duyệt → tạo đồ họa → theo dõi → nếu chờ xác nhận thì người dùng duyệt ảnh và bấm xác nhận → preview hoàn chỉnh → xuất MP4. Nếu không cần sinh ảnh, bước chờ xác nhận có thể được bỏ qua. Nếu chỉ muốn dùng kịch bản đã duyệt để tạo video tự động, gửi `scriptId` vào `/api/videos` thay cho chuỗi đồ họa thủ công.

Các GET đọc riêng cũng hữu ích khi cần theo dõi đúng mã tác vụ, vì `/state` ưu tiên kết quả mới nhất của dự án. Không cần poll đồng thời tất cả GET nếu dữ liệu tổng hợp đã đủ cho màn hình.

## 10. Kiểm tra hệ thống và API cũ — 4 endpoint

| STT | API (Method + URL) | Mục đích sử dụng | Input — Frontend gửi gì? | Output — Backend trả gì? |
| --- | --- | --- | --- | --- |
| 54 | `GET /api/health` | **Tùy chọn:** màn hình kiểm tra kết nối/công cụ cần thiết. | Không có. | Trạng thái sẵn sàng (`ready`) và các kiểm tra cơ bản. |
| 55 | `POST /api/previews` | **Cũ, không cần tích hợp mới:** tên thay thế của tạo đồ họa. | Giống `POST /api/graphics`. | Giống API tạo đồ họa. |
| 56 | `GET /api/exports/{job_id}/video` | **Cũ, không cần tích hợp mới:** URL phát MP4. | Mã tác vụ xuất. | File MP4 để phát. |
| 57 | `GET /api/exports/{job_id}/download` | **Cũ, không cần tích hợp mới:** URL tải MP4. | Mã tác vụ xuất. | File MP4 để tải xuống. |

**Cách dùng:** chỉ gọi `/health` khi cần chẩn đoán cơ bản. Tạo mới dùng `/api/videos` hoặc `/api/graphics`; phát/tải MP4 dùng `/file` của nhóm 2. Các URL cũ vẫn có thể xuất hiện trong dữ liệu lịch sử và vẫn hoạt động. Không có luồng người dùng mới nào bắt buộc dùng ba API cũ này.

## 11. Quy tắc theo dõi kết quả — dùng chung cho các màn hình

- Gửi yêu cầu thành công, đặc biệt HTTP **202**, chỉ có nghĩa backend đã nhận việc; chưa có nghĩa video hoặc ảnh đã tạo xong.
- Với luồng dự án mới, dùng `/events` để nhận trạng thái; chỉ gọi GET định kỳ nếu SSE không dùng được. Các màn hình nhân vật, phong cách và Skill vẫn dùng GET riêng.
- Video/kịch bản/xuất MP4: dừng khi thành công (`succeeded`), lỗi (`failed`), bị dừng (`cancelled`); kịch bản còn có từ chối nội dung (`rejected`).
- Phiên sửa phase/phong cách/Skill: theo dõi khi chờ/chạy (`queued`, `running`), dừng lượt khi xong hoặc lỗi. Sau thao tác mới thì theo dõi lại.
- `/events` gửi trạng thái ban đầu và trạng thái mới; có thể đóng kết nối khi `activeTasks` rỗng, rồi mở lại sau thao tác mới. `/state` dùng để khôi phục hoặc dự phòng.
- Đồ họa có thể chờ người dùng duyệt (`awaiting_confirmation`); cần nút Xác nhận, không chờ bằng polling mãi.
- Mất mạng không đồng nghĩa backend đã dừng. Giữ kết quả đang xem và thử lại GET; đóng màn hình cũng không tự hủy tác vụ.

Với sửa phase, phong cách và Skill, gửi `revision` backend trả về để tránh sửa nhầm phiên bản. Sửa kịch bản dùng `baseScriptId` để chỉ bản cần sửa. Các luồng sửa kịch bản, phase và Skill còn có `requestId` riêng cho mỗi yêu cầu; khi gửi lại cùng yêu cầu do mất phản hồi, giữ nguyên mã và nội dung. Nếu báo xung đột **409**, lấy trạng thái mới và hiển thị lý do trước khi gửi tiếp. Với chat nhân vật/phong cách không có mã chống gửi trùng từ frontend, hãy đọc lại hội thoại trước khi gửi lại.

## 12. Những điểm cần thống nhất khi kết nối

1. **Địa chỉ:** môi trường local hiện dùng `http://127.0.0.1:8001`; địa chỉ triển khai do team backend cung cấp. URL tài nguyên trong response thường bắt đầu bằng `/api/...`, cần trỏ về backend.
2. **Giao diện ở domain khác:** backend chưa bật CORS; cần thống nhất proxy cùng origin hoặc cấu hình cho phép truy cập trước khi kết nối. Hiện chưa có cơ chế đăng nhập/token bắt buộc trong các API này.
3. **Vai trò các mã:** mã dự án dùng theo dõi `/events` và đọc `/state`; mã tác vụ video dùng Dừng; mã preview dùng Xuất; mã phiên chat dùng đọc/gửi hội thoại. Không dùng thay cho nhau.
4. **Giữ kết quả cũ:** sửa hoặc tạo lại bị lỗi không nên làm mất video tốt đang xem. `lastSuccessfulExport` giúp giữ video này; chỉ gắn nhãn là kết quả mới khi đúng bản nội dung/preview.
5. **Chức năng chưa có:** CRUD dự án trên server, xóa riêng lịch sử chat nhân vật, xóa phong cách và thêm/xóa cảnh tùy ý. Chỉ đặt các nút tương ứng khi team đã thống nhất cách xử lý bổ sung.
6. **Nhập tài liệu và xuất video:** API nhận nội dung chữ, không trực tiếp nhận DOCX/TXT để trích xuất. Giao diện cần đọc file thành chữ trước khi gửi. Xuất hiện chỉ hỗ trợ 30 FPS và chất lượng `delivery`.

Phần này là bản đọc tổng quan; các điều kiện, lỗi và ví dụ cụ thể vẫn được giữ nguyên trong [tài liệu API chi tiết](FRONTEND_API_GUIDE.md).
