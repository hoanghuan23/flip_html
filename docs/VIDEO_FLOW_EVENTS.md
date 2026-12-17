# Luồng tạo video và nhận tiến độ

Tài liệu bàn giao tối thiểu cho giao diện web do bên khác xây dựng. Backend nhận lệnh qua HTTP và chủ động đẩy tiến độ bằng Server-Sent Events (SSE). Các API thư viện nhân vật, quản lý style và dữ liệu tài khoản không thuộc luồng này.

## Endpoint cần cho luồng chính

| Bước | Endpoint | Cách dùng |
| --- | --- | --- |
| Chọn style | `GET /api/style-config` | Dùng nếu giao diện lấy danh mục style từ backend này; nếu bên tích hợp cấp `categoryId` và `styleId` từ DB riêng thì không cần gọi. |
| Đính kèm ảnh | `POST /api/images` | Gọi một lần mỗi ảnh trước khi tạo video; dùng `id` trả về trong `images[].imageId`. Bỏ qua nếu không có ảnh. |
| Bắt đầu | `POST /api/videos` | Gửi `projectId`, `content`, `categoryId`, `styleId`, `images` nếu có. HTTP 202 trả `id` của tác vụ và trạng thái ban đầu. |
| Nhận tiến độ | `GET /api/projects/{project_id}/events` | Mở `EventSource` sau khi POST thành công; giữ kết nối khi còn tác vụ. |
| Khôi phục | `GET /api/projects/{project_id}/state` | Đọc trạng thái khi mở lại trang hoặc cần dự phòng cho SSE. Dự án chỉ có bản nháp local có thể trả 404. |
| Xem phase | URL trong `state.preview.phases[].url` | Mỗi phase đã công bố có thể hiển thị bằng iframe; tài nguyên đi kèm được trang HTML tải từ `/api/previews/.../assets/...`. |
| Xem và tải MP4 | `state.lastSuccessfulExport.result.videoUrl` và `.downloadUrl` | Dùng URL khi `fileAvailable=true`. Lần xuất mới lỗi không xóa video tốt trước đó. |

Nút dừng là `POST /api/videos/{video_id}/cancel`. Sau khi sửa phase và cần MP4 mới, dùng `POST /api/exports` với `snapshotId` mới.

`projectId` do bên tích hợp tạo và giữ ổn định cho dự án. `categoryId` và `styleId` có thể lấy từ DB của bên tích hợp, nhưng **phải là ID đã được đăng ký hợp lệ trong cấu hình backend**; DB bên ngoài không tự tạo style mà bộ dựng video này chưa biết.

## Hợp đồng SSE

`GET /api/projects/{project_id}/events` trả `Content-Type: text/event-stream`. Khi kết nối, backend gửi ngay một sự kiện `state` chứa **toàn bộ** ProjectState; khi worker cập nhật, backend gửi bản trạng thái mới nhất. Các thay đổi đến quá nhanh có thể được gộp thành một sự kiện. Backend gửi comment `: ping` khi rảnh để giữ kết nối. Comment này không làm thay đổi giao diện.

Trường cần theo dõi trong `state`: `activeTasks`, `video`, `script`, `graphics`, `preview`, `export`, `lastSuccessfulExport` và `error`. `preview.phases` có thể tăng dần trước khi video hoàn tất. Một sự kiện `state` là bản trạng thái mới nhất; frontend thay thế bản cũ, không cộng dồn các sự kiện.

```js
const source = new EventSource(`/api/projects/${encodeURIComponent(projectId)}/events`);

source.addEventListener("state", (event) => {
  const state = JSON.parse(event.data);
  renderProgress(state);
  if (state.activeTasks.length === 0) source.close();
});

source.addEventListener("missing", () => {
  source.close();
  showProjectMissing();
});
```

`EventSource` tự nối lại nếu kết nối mạng đứt. Mỗi lần nối lại backend gửi bản trạng thái đầy đủ, nên frontend không cần lưu `Last-Event-ID` để dựng lại tiến độ. Nếu không mở được SSE, frontend có thể gọi `/state` định kỳ. Nếu dự án không tồn tại khi kết nối, endpoint trả HTTP 404; nếu dữ liệu bị xóa sau khi đã kết nối, backend gửi sự kiện `missing` rồi đóng luồng.

## Giới hạn triển khai hiện tại

Kênh báo thay đổi hiện ở bộ nhớ **một tiến trình backend**. Chạy nhiều tiến trình hoặc nhiều máy chủ cần pub/sub dùng chung để mọi kết nối SSE đều nhận được cập nhật, còn trạng thái bền vững cần chuyển khỏi file `job.json` sang DB/queue phù hợp. API hiện chưa có xác thực người dùng hoặc CORS; khi frontend khác origin, dùng proxy cùng origin hoặc cấu hình CORS và phân quyền trước khi mở dịch vụ cho nhiều người dùng. SSE không thay các API bắt đầu, hủy hoặc tải tài nguyên.
