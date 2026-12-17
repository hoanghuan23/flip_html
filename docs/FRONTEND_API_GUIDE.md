# Hướng dẫn API bàn giao frontend

Đối chiếu source tại workspace ngày 17/12/2026. Tài liệu mô tả API đã tồn tại, gồm cả luồng SSE trạng thái dự án và URL MP4 hiện có. Luồng tạo video tối thiểu xem [VIDEO_FLOW_EVENTS.md](VIDEO_FLOW_EVENTS.md). Không yêu cầu frontend đọc mã Python.

## Mục lục

1. [Phạm vi và phân loại](#1-phạm-vi-và-phân-loại)
2. [Kết nối và quy ước](#2-kết-nối-và-quy-ước)
3. [Các cấu trúc output dùng chung](#3-các-cấu-trúc-output-dùng-chung)
4. [Hệ thống, dự án và upload](#4-hệ-thống-dự-án-và-upload)
5. [Video, kịch bản và đồ họa](#5-video-kịch-bản-và-đồ-họa)
6. [Preview và xuất MP4](#6-preview-và-xuất-mp4)
7. [Nhân vật và thư viện](#7-nhân-vật-và-thư-viện)
8. [Tạo và sửa phong cách](#8-tạo-và-sửa-phong-cách)
9. [Sửa phase](#9-sửa-phase)
10. [Cải tiến Skill](#10-cải-tiến-skill)
11. [Thứ tự gọi và theo dõi](#11-thứ-tự-gọi-và-theo-dõi)
12. [Phạm vi pipeline nhân vật](#12-phạm-vi-pipeline-nhân-vật)
13. [Tài liệu tự sinh và dịch vụ nội bộ](#13-tài-liệu-tự-sinh-và-dịch-vụ-nội-bộ)
14. [Vấn đề và giới hạn cần thống nhất](#14-vấn-đề-và-giới-hạn-cần-thống-nhất)

## 1. Phạm vi và phân loại

Backend chính `backend.app:app` có **58 cặp method + đường dẫn nghiệp vụ/tài nguyên** (tính cả 3 alias deprecated). Pipeline nhân vật nằm trong `backend/character_kit`; web thử nghiệm cũ đã được gỡ trong source hiện tại. Không tính `/docs`, `/redoc`, `/openapi.json`, route giao diện và route bắt lỗi vào 58.

- **Frontend:** API cho tính năng người dùng; tích hợp theo màn hình cần triển khai.
- **Thành phần:** API công khai để chạy riêng một bước; luồng tạo video đầy đủ đã được `/api/videos` điều phối. Không phải endpoint được bảo vệ dành riêng cho server.
- **Tài nguyên:** trả file HTML/ảnh/audio/JS/font/MP4; dùng URL backend trả về, không gọi `.json()` cho response thành công.
- **Cũ:** còn hoạt động để tương thích, OpenAPI đánh dấu deprecated; frontend mới dùng route thay thế.
- **Vận hành:** kiểm tra hệ thống, không cần poll từ mọi màn hình.
- **Nội bộ:** worker, lời gọi AI, TTS và filesystem; frontend không gọi trực tiếp. Không có cơ chế xác thực riêng giữa “nội bộ” và “frontend” ở các route công khai.

Ví dụ JSON dùng ID, thời gian và nội dung mẫu cụ thể theo cấu trúc code; không phải cam kết về kết quả sáng tạo của AI. Response dài được **lược bớt trường**, không có wrapper `data`/`success` được tự thêm. Đọc kiểu đầy đủ trong mục 3. Chuỗi ảnh base64 mẫu là PNG 1×1 hợp lệ để minh họa định dạng upload; khi tạo nhân vật phải dùng ảnh nhân vật thật. Ví dụ thành công giả định đã có các dữ liệu/ID được tham chiếu; các ID mẫu không tự tồn tại trên server.

| Nhóm | Method + URL | Phân loại |
| --- | --- | --- |
| Phong cách | `GET /api/style-config` | Frontend |
| Phong cách | `GET /api/styles/{style_id}/preview` | Tài nguyên |
| Phong cách | `POST /api/style-drafts` | Frontend |
| Phong cách | `GET /api/style-drafts/{draft_id}` | Frontend |
| Phong cách | `POST /api/style-drafts/{draft_id}/messages` | Frontend |
| Phong cách | `POST /api/style-drafts/{draft_id}/regenerate` | Frontend |
| Phong cách | `POST /api/style-drafts/{draft_id}/name` | Frontend |
| Phong cách | `POST /api/style-drafts/{draft_id}/save` | Frontend |
| Phong cách | `GET /api/style-drafts/{draft_id}/references/{image_id}.png` | Tài nguyên |
| Phong cách | `GET /api/style-drafts/{draft_id}/versions/{revision}/{filename}` | Tài nguyên |
| Nhân vật | `GET /api/styles/{style_id}/kits` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits` | Frontend |
| Nhân vật | `GET /api/styles/{style_id}/characters` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kit-references` | Frontend |
| Nhân vật | `GET /api/styles/{style_id}/kit-sessions` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits/{kit_id}/name` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits/{kit_id}/delete` | Frontend |
| Nhân vật | `GET /api/styles/{style_id}/kits/{kit_id}` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/name` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/delete` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits/{kit_id}/chat` | Frontend |
| Nhân vật | `POST /api/styles/{style_id}/kits/{kit_id}/resume` | Frontend |
| Nhân vật | `GET /api/styles/{style_id}/kits/{kit_id}/files/{relative}` | Tài nguyên |
| Nhân vật | `GET /api/styles/{style_id}/kits/{kit_id}/image` | Tài nguyên |
| Sửa phase | `POST /api/phase-edits` | Frontend |
| Sửa phase | `GET /api/phase-edits/{session_id}` | Frontend |
| Sửa phase | `POST /api/phase-edits/{session_id}/phases/{phase_id}/messages` | Frontend |
| Sửa phase | `POST /api/phase-edits/{session_id}/phases/{phase_id}/undo` | Frontend |
| Sửa phase | `GET /api/phase-edits/{session_id}/images/{image_id}` | Tài nguyên |
| Cải tiến Skill | `POST /api/skill-improvements` | Frontend |
| Cải tiến Skill | `GET /api/skill-improvements/{session_id}` | Frontend |
| Cải tiến Skill | `POST /api/skill-improvements/{session_id}/messages` | Frontend |
| Cải tiến Skill | `POST /api/skill-improvements/{session_id}/reanalyze` | Frontend |
| Dự án/hệ thống | `GET /api/health` | Vận hành |
| Dự án/hệ thống | `GET /api/projects` | Frontend |
| Dự án/hệ thống | `GET /api/projects/{project_id}/state` | Frontend |
| Dự án/hệ thống | `GET /api/projects/{project_id}/events` | Frontend, SSE |
| Video/kịch bản/đồ họa | `POST /api/graphics` | Thành phần |
| Preview/xuất MP4 | `POST /api/previews` | Cũ |
| Video/kịch bản/đồ họa | `GET /api/graphics/{graphics_id}` | Thành phần |
| Video/kịch bản/đồ họa | `POST /api/graphics/{graphics_id}/confirm` | Thành phần |
| Video/kịch bản/đồ họa | `GET /api/graphics/{graphics_id}/previews/{filename}` | Tài nguyên |
| Video/kịch bản/đồ họa | `POST /api/scripts` | Thành phần |
| Video/kịch bản/đồ họa | `POST /api/videos` | Frontend |
| Video/kịch bản/đồ họa | `POST /api/script-revisions` | Frontend |
| Video/kịch bản/đồ họa | `GET /api/videos/{video_id}` | Frontend |
| Video/kịch bản/đồ họa | `GET /api/scripts/{script_id}` | Thành phần |
| Video/kịch bản/đồ họa | `POST /api/videos/{video_id}/cancel` | Frontend |
| Upload | `POST /api/images` | Frontend |
| Preview/xuất MP4 | `GET /api/previews/{snapshot_id}` | Frontend |
| Preview/xuất MP4 | `GET /api/previews/{snapshot_id}/index.html` | Tài nguyên |
| Preview/xuất MP4 | `GET /api/previews/{snapshot_id}/{filename}` | Tài nguyên |
| Preview/xuất MP4 | `GET /api/previews/{snapshot_id}/assets/{asset_path}` | Tài nguyên |
| Preview/xuất MP4 | `POST /api/exports` | Frontend |
| Preview/xuất MP4 | `GET /api/exports/{job_id}` | Frontend |
| Preview/xuất MP4 | `GET /api/exports/{job_id}/file` | Tài nguyên |
| Preview/xuất MP4 | `GET /api/exports/{job_id}/video` | Cũ |
| Preview/xuất MP4 | `GET /api/exports/{job_id}/download` | Cũ |

## 2. Kết nối và quy ước

### 2.1. Base URL và cấu hình

Chạy backend chính ở địa chỉ được README và Vite hiện tại sử dụng:

```bash
python3 -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
```

Base URL local: `http://127.0.0.1:8001`. Đây là cấu hình chạy, không phải cổng hard-code trong API. Khi deploy, team backend cung cấp host/HTTPS thực tế. Mọi endpoint bên dưới đã bao gồm `/api`.

- Hiện **không có đăng nhập, JWT, Bearer token, API key hoặc cookie session bắt buộc** cho API frontend. Không có phân quyền người dùng/tenant; `projectId` chỉ dùng liên kết dữ liệu, không phải bằng chứng quyền truy cập.
- `CODEX_API_TOKEN`, `IMAGE_API_KEY` chỉ dùng từ backend đến AI; không gửi chúng xuống trình duyệt.
- Backend **chưa cấu hình CORS**. Frontend hiện dùng Vite proxy `/api` sang cổng 8001. Nếu giao diện ở origin khác, cần proxy cùng origin hoặc thống nhất bổ sung CORS ở tầng triển khai/backend; hiện không có biến môi trường CORS được code đọc.
- URL trong response thường là `/api/...`. Với frontend khác origin, dùng `new URL(relativeUrl, BACKEND_ORIGIN).href` cho ảnh, iframe, audio và MP4, hoặc proxy `/api` cùng origin. Không dùng `preview_path`/`style_path`/`folder` như URL public.
- JSON POST dùng header `Content-Type: application/json`, không dùng multipart/form-data. GET không có body. Với POST không có request model có thể bỏ body hoặc gửi `{}`.
- Luồng dự án có SSE tại `/api/projects/{project_id}/events`; frontend hiện có vẫn dùng polling HTTP GET theo ID tác vụ.

Cấu hình backend cần được đội vận hành chuẩn bị: Python và requirements, Node/npx, Chrome, FFmpeg/ffprobe; biến `VIDEO_STORAGE_DIR` (mặc định `storage/`), `CHROME_PATH` nếu cần, `HYPERFRAMES_COMMAND` nếu tùy chỉnh renderer; dịch vụ văn bản `CODEX_API_URL`, `CODEX_API_TOKEN`, `CODEX_MODEL`; ảnh `IMAGE_API_BASE_URL`, `IMAGE_API_KEY`, `IMAGE_MODEL`, `IMAGE_QUALITY`; giọng đọc `VIENEU_VOICE` (mặc định Hải Đăng). Các biến này không phải input API frontend. `/api/health` không kiểm tra hết AI, model TTS, quyền ghi hoặc toolchain.

Ví dụ helper cho frontend mới:

```ts
const BACKEND_ORIGIN = "http://127.0.0.1:8001";
async function request(path: string, body?: unknown) {
  const response = await fetch(new URL(path, BACKEND_ORIGIN), body === undefined
    ? undefined
    : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const value = await response.json();
  if (!response.ok) throw {status: response.status, detail: value.detail};
  return value;
}
```

Helper trên chỉ cho endpoint JSON và giả định CORS/proxy đã được cấu hình.

### 2.2. ID, thời gian và ảnh

| Dữ liệu | Kiểu / quy tắc |
| --- | --- |
| `projectId` | String do frontend sinh, regex `^[a-zA-Z0-9_-]{1,100}$`. UUID có dấu gạch ngang dùng được. |
| ID tác vụ, snapshot, draft, session, ảnh, `requestId`, `analysisId` | String 32 ký tự hex thường: `^[a-f0-9]{32}$`. Backend sinh ID dữ liệu; frontend sinh requestId bằng `crypto.randomUUID().replaceAll("-", "")`. |
| `styleId` | Mã catalog, thường chữ thường/số/gạch ngang. Thư viện nhân vật dùng `shared`. |
| `phase_id`, `sceneId` | String lấy từ dữ liệu trả về, ví dụ `"1"`; không dùng chỉ số mảng làm ID. |
| `output_id` | Lấy nguyên từ `outputs[].outputId`; có thể là `original`, không luôn là hex. |
| `revision` phiên chat | Integer >=0, gửi đúng số của phiên mới nhất; không gửi chuỗi. |
| `revision` snapshot | String fingerprint; khác revision integer của phiên chat. |
| `createdAt`, `updatedAt`, `startedAt`, `completedAt`, `events[].at` | Chuỗi thời gian UTC ISO 8601 khi có; frontend tự đổi sang múi giờ hiển thị. |
| `duration`, `time`, `start`, `end` | Giây. `durationMs` của khung GIF là mili giây. |
| `dataUrl` | `data:image/png;base64,...`, MIME nhận `image/png`, `image/jpeg`, `image/webp`; kit tải sẵn còn nhận SVG tĩnh. |

`ImageBinding` dùng trong scripts/videos: `{number: integer 1..10000, kind: "reference" | "illustration", imageId: hex32}`. Tối đa 100 ảnh; không trùng number. Tất cả `@image_N` trong content phải có binding tương ứng. Backend kiểm tra ảnh thuộc đúng project, number và kind. Ảnh được nhắc mà đã mất/sai hash gây lỗi; một số binding không được nhắc có thể được bỏ qua nếu file đã mất.

`ReferenceUpload` dùng trong chat phong cách: `{filename: string 1..255, dataUrl: string}`.
`EditImage` dùng trong chat phase: thêm `useAs?: "reference" | "asset"` (mặc định reference). `asset` là dùng chính ảnh đó, reference chỉ làm mẫu.

Ảnh upload thông thường: tối đa 5 MiB/file. Chat phase và phong cách: tối đa 5 ảnh/lượt, mỗi ảnh tối đa 32 triệu pixel; tổng ảnh chuẩn hóa tối đa 20 MiB (phase: mỗi lượt; phong cách: cả draft, tối đa 5 ảnh cộng dồn). Kit tham chiếu: chỉ ảnh tĩnh, không hoàn toàn trong suốt, tối đa 32 triệu pixel, chuẩn hóa PNG tối đa 1024×1024. Không upload GIF làm ảnh nguồn AI; GIF là đầu ra chuyển động.

### 2.3. HTTP, lỗi và trạng thái

HTTP 201: đã tạo tài nguyên; 202: đã nhận tác vụ chạy nền, **chưa phải hoàn tất**; 200: lấy dữ liệu hoặc thao tác đồng bộ. Tác vụ nền lỗi thường vẫn trả HTTP 200 khi GET, với `status: "failed"` và `error`.

| Mã | Cách xử lý frontend |
| --- | --- |
| 404 | ID/file không tồn tại hoặc tài nguyên chưa được công bố. `/state` cũng 404 khi dự án chỉ có bản nháp local, chưa có dữ liệu server. |
| 409 | Xung đột: đang bận, revision cũ, dữ liệu khác dự án, preview chưa đủ điều kiện hoặc requestId bị dùng lại với payload khác. GET lại trạng thái, hiển thị detail; không tự sửa revision rồi gửi lại một thao tác ghi cũ. |
| 422 | Sai kiểu/thiếu trường/giới hạn/ảnh không hợp lệ hoặc lỗi kiểm tra nghiệp vụ được ánh xạ sang ValueError. |
| 503 | Backend đang dừng hoặc không thể khởi tạo/đọc/ghi dữ liệu. Có thể thử lại có khoảng nghỉ. |
| 500 | Lỗi không được route bắt; không giả định response luôn là JSON. Đọc lại trạng thái trước khi retry thao tác ghi. |

Hai dạng lỗi JSON thực tế frontend cần hỗ trợ:

```json
{"detail": "Phiên sửa đã thay đổi. Đã tải lại bản mới nhất, hãy gửi lại yêu cầu."}
```

```json
{"detail": [{"type": "missing", "loc": ["body", "projectId"], "msg": "Field required", "input": {}}]}
```

Thông báo cụ thể có thể thay đổi theo lỗi; kiểm tra `response.ok`, đọc `detail` là string hoặc array. Không cố định giao diện vào đúng câu chữ hoặc chi tiết `type` của Pydantic.

| Loại | Đang xử lý | Dừng polling tác vụ khi |
| --- | --- | --- |
| Video | queued, running | succeeded, failed, cancelled |
| Kịch bản / sửa kịch bản | queued, running | succeeded, rejected, failed, cancelled |
| Đồ họa | queued, running | succeeded, failed, cancelled; awaiting_confirmation là chờ người dùng xác nhận, không phải lỗi |
| Export | queued, running | succeeded, failed, cancelled |
| Draft phong cách / sửa phase / cải tiến Skill | queued, running | idle, succeeded, failed; gửi lượt mới sẽ poll lại |
| Kit nhân vật | queued, running | uploaded, master_ready, review_passed, needs_revision, unsupported, failed, interrupted |

Không áp một danh sách trạng thái chung cho mọi API. `needs_revision` nghĩa đã có kết quả cần sửa thêm, không phải đang chạy. Tin nhắn assistant có thể mang status succeeded trong khi status cấp kit là uploaded hoặc review_passed.

## 3. Các cấu trúc output dùng chung

Các route dưới trả object trực tiếp hoặc wrapper được ghi rõ (`{projects}`, `{kits}`…). Trường có dấu `?` có thể thiếu tùy tiến độ và dữ liệu cũ; trường `null` là chưa có kết quả. Không suy ra đã hoàn tất chỉ vì có một phần result.

### 3.1. Tác vụ và kết quả video

| Object / trường | Kiểu và ý nghĩa |
| --- | --- |
| Trường chung của job: `id`, `projectId?` | String: mã tác vụ, mã dự án nếu loại job có lưu. |
| `status`, `stage` | String: trạng thái tổng thể và bước chi tiết. Dùng status để dừng polling; stage để hiển thị thông báo. |
| `createdAt`, `updatedAt`, `startedAt?`, `completedAt?` | Thời gian tạo/cập nhật/bắt đầu/kết thúc. Không phải mọi loại job có startedAt/completedAt. |
| `error` | String hoặc null; lý do thất bại khi đã nhận tác vụ. |
| `result` | Object kết quả hoặc null. VideoJob không có result chung: đọc các job con. |
| VideoJob: `categoryId`, `styleId` | Mã nhóm và phong cách của lần tạo. |
| VideoJob: `scriptJobId?`, `graphicsJobId?`, `exportJobId?` | ID các bước con, xuất hiện dần theo tiến độ. |
| VideoJob từ `/api/videos/{id}`: `script?`, `graphics?`, `export?` | Chi tiết job con khi file metadata còn đọc được. VideoJob ở `/state.video` là record gốc, không tự nhúng các object con này; dùng `/state.script`, `.graphics`, `.export`. |
| ScriptJob: `styleId?`, `baseScriptId?` | Phong cách đã dùng; baseScriptId chỉ có ở bản sửa/hoàn tác. |
| ScriptJob bản sửa: `requestId`, `instruction`, `scope`, `sceneId`, `operation` | Payload yêu cầu đã lưu, sceneId có thể null. |
| ScriptJob.result: `title`, `scenes` | String tiêu đề và array Scene để hiển thị. Đây là bản chiếu cho UI, không phải toàn bộ JSON dựng video (`assets/actions` không được trả đầy đủ ở đây). |
| `result.sourceContent?` | String nguồn cập nhật, có khi sửa/hoàn tác kịch bản thành công. Frontend nên cập nhật nội dung đang lưu bằng trường này. |
| `result.input_type?` | general_script / visual_script / topic / detailed_script / legacy. |
| `result.research?` | `{status, sources, summary?}`; status là sources_reported / unverified / not_required. Mỗi nguồn `{title, url, claims: string[]}`. Nguồn do AI trả chưa được xác minh độc lập. |
| `result.warnings?` | Array string: cảnh báo nội dung/nguồn. |
| Scene: `id`, `name`, `narration`, `description`, `duration` | Mã cảnh (string), tên (1–160 ký tự), lời dẫn tóm tắt (<=2000), mô tả hình ảnh (<=3000), giây (>0, <=120). Tổng 1–100 cảnh, <=1800 giây. |
| Scene: `voiceover?`, `annotations?`, `duration_status?`, `illustrationNumbers` | Lời đọc nguyên văn (có thể chuỗi rỗng, <=10000); chú giải; estimated nếu thời lượng ước tính; danh sách number ảnh upload được dùng trong cảnh. |
| Annotation | `{text, target, action_index?, cue?}`: chữ hiển thị, ID đích, chỉ số action hoặc null, cụm lời đọc làm mốc hoặc null. |
| GraphicsJob: `config`, `renderer`, `sourceSignature` | config gồm projectId/scriptId/categoryId/styleId; renderer là phiên bản engine; sourceSignature là chuỗi JSON nhận diện input. |
| GraphicsJob: `completed`, `total`, `attempt` | Số phần đã xử lý, tổng phần và số lần chạy. completed/total không phải phần trăm của toàn pipeline. |
| GraphicsJob: `workflow?`, `confirmed?`, `previews?` | assets-v1 khi có luồng duyệt ảnh; đã xác nhận hay chưa; danh sách ảnh theo phase. |
| GraphicsJob.result | PreviewSnapshot hoàn chỉnh hoặc từng phần; chỉ export khi hoàn chỉnh. |
| `previews[]` | `{id, name, complete, assets}`: phase và danh sách PNG đã sẵn sàng. |
| `previews[].assets[]` | `id` (ID ảnh), `assetId` (ID đối tượng), `name`, `category`, `pose`, `transparent`, `url`, `width`, `height`, `sha256`; có thể có `illustrationNumber`. |
| ExportJob: `snapshotId`, `revision`, `config` | Preview nguồn, fingerprint nguồn và cấu hình xuất `{filename, fps:30, quality:"delivery"}`. |
| ExportJob: `duration`, `width`, `height`, `progress` | Thời lượng/kích thước video; progress number 0–100 hoặc null. Có thể chưa có phần trăm ở một số bước. |
| ExportJob.result | `{videoUrl, downloadUrl, bytes}`: URL phát, URL tải, kích thước MP4 theo byte. URL từ dữ liệu lịch sử có thể dùng route cũ. |
| `key?` của Script/Graphics/Video metadata | Chuỗi nội bộ phục vụ so trùng nếu có; không gửi ngược để điều khiển pipeline. |

Video stage chính: script → graphics → export → completed. Khi lỗi, stage có thể vẫn là bước vừa thất bại; status=failed mới là dấu hiệu kết thúc. Script stage: queued, validating, classifying, researching, generating, normalizing, saving, completed/failed/rejected/cancelled. Graphics stage: queued, preparing, stills, images, narration, synchronizing, phases, compiling, checking, awaiting_confirmation, completed/failed/cancelled. Export stage: queued, preparing, checking, snapshotting, rendering, verifying, complete/failed/cancelled. Cho phép hiển thị dự phòng nếu gặp stage mới.

### 3.2. PreviewSnapshot, ProjectState và Project

| Object / trường | Kiểu và ý nghĩa |
| --- | --- |
| PreviewSnapshot: `id`, `revision`, `renderer` | Mã preview, fingerprint string, phiên bản renderer. |
| `projectId`, `scriptId`, `categoryId`, `styleId` | Các mã nguồn gốc của preview. Dữ liệu cũ có thể thiếu một số trường. |
| `duration`, `width`, `height` | Tổng giây của các phase đã công bố, chiều rộng/cao pixel (preview mới: 1920×1080). |
| `complete`, `totalPhases`, `phases` | Đã hoàn tất toàn bộ hay chưa, tổng phase cần dựng, các phase đã sẵn sàng. complete=false không được xuất MP4. |
| Phase preview | `{id, name, duration, url, audio?}`. audio nếu có: `{url, duration}`. url là đường dẫn HTML, audio.url là đường dẫn âm thanh. |
| `sourceSignature`, `styleRevision`, `assetMode` | Chữ ký nguồn, số phiên bản style, code/mixed. Không dùng số revision của phiên chat thay fingerprint này. |
| `editSessionId?`, `rootSnapshotId?` | Phiên sửa phase và preview gốc của chuỗi sửa. |
| ProjectState: `projectId` | Mã dự án đang đọc. |
| `activeTasks`, `activeTask` | Array các công việc đang hoạt động; activeTask là mục đầu hoặc null. Mỗi mục `{id, type, status, stage, progress, error}`; type: video/script/graphics/export/phase_edit. |
| `video`, `script`, `graphics`, `export` | Job gần nhất của từng loại hoặc null; không nhất thiết cùng phiên bản nguồn. Export tại đây có thêm `fileAvailable: boolean`. |
| `preview` | Snapshot được công bố gần nhất hoặc null. Bản sửa chưa commit vào phiên không được chọn. Preview được chọn theo thời điểm file metadata, không chỉ createdAt của job. |
| `lastSuccessfulExport` | Export thành công gần nhất còn file MP4 khác rỗng, có fileAvailable=true; hoặc null. Giữ để xem video cũ trong lúc tạo/xuất bản mới. |
| `phaseEdit` | Tóm tắt phiên gắn với preview hiện tại: `{id, revision, status, stage, error, operation, tokenUsage}`, hoặc null. Không chứa hội thoại đầy đủ. |
| `error` | Lỗi của tác vụ độc lập được cập nhật gần nhất nếu failed/rejected và không còn active task; từng job vẫn có error riêng. |
| Project từ `/api/projects`: `id`, `title`, `sourceContent`, `categoryId`, `styleId`, `scenes`, `messages`, `updatedAt` | Dự án khôi phục từ kết quả server. messages ở danh sách khôi phục được khởi tạo rỗng; không phải toàn bộ lịch sử chat. |
| Project: `scriptId?`, `scriptReview?`, `tokenUsage?`, `snapshot?`, `graphicsPreviewId?`, `videoJobId?`, `jobId?`, `lastSuccessfulExportId?` | ID/kết quả khôi phục để mở lại; jobId là ID export. Một số dự án chưa tạo được kịch bản sẽ không xuất hiện trong danh sách dù `/state` đã có job. |
| Project: `scriptRevision?`, `pendingScriptRevision?` | Bản sửa đã có `{parentId, sourceSignature}`; bản sửa đang chạy gồm payload sửa, jobId, sourceSignature. sourceSignature khôi phục ảnh có giới hạn ở mục 14. |

ProjectState chọn job bằng createdAt, dữ liệu cũ thiếu thì dùng updatedAt; chọn activeTasks theo updatedAt giảm dần, gộp các bước con vào pipeline còn chạy. Cập nhật riêng sau khi pipeline dừng vẫn có thể hiện thành active task. `export.result` ở `/state` chỉ có khi fileAvailable=true và được chuẩn hóa về `/file`, không sửa metadata lịch sử.

### 3.3. Nhân vật: KitImage, KitDetail, output

| Trường | Kiểu và ý nghĩa |
| --- | --- |
| KitImage: `id`, `styleId`, `name`, `filename`, `format`, `size`, `createdAt`, `imageUrl` | Mã nhân vật, thư viện shared, tên, tên file, định dạng, byte, thời gian, URL ảnh. `id` của các thẻ output vẫn là ID nhân vật, không phải ID thẻ. |
| `origin?`, `folder?`, `preview?`, `status?` | Nguồn upload/reference/ai; thư mục lưu (không dùng làm URL); đường dẫn tương đối preview; trạng thái đánh giá nếu có. |
| Output card: `outputId`, `presetId?`, `framing?` | Mã thẻ kết quả để đổi tên/xóa; mã tư thế cho chat tiếp; framing `{width,height,bounds:[x,y,width,height]}` giúp căn thumbnail theo vùng có nhân vật. |
| `/kits?origin=ai`: `kits[].outputs` | Array các thẻ con. Một nhân vật có thể có thẻ ảnh gốc outputId=original, PNG tư thế và GIF chuyển động; không hiển thị mỗi khung chuyển động như một thẻ riêng. |
| KitDetail: `kit`, `reference` | Metadata đại diện và ảnh nguồn riêng (hoặc null). Dùng reference để ảnh gốc không bị thay bằng kết quả vừa sinh. |
| `status`, `error`, `events` | Trạng thái cấp nhân vật, lỗi string/null và tối đa 100 dòng tiến độ `{at,message}`. |
| `canChat`, `canResume`, `configUrl` | Có hỗ trợ chat, có thể chạy tiếp lượt lỗi/gián đoạn, URL config public hoặc null. canChat không thay thế kiểm tra busy; đang queued/running vẫn bị 409 khi gửi lượt mới. |
| `chat[]` | `{id,role,text,createdAt?,status?,turnId?,presetId?,name?,image?,review?,cycleChecks?,animation?}`. image là URL PNG/GIF; dữ liệu chat cũ có thể được chuẩn hóa thành một GIF. |
| `review` | `{passed?,summary,issues:[{target?,severity,detail}]}`: đã đạt hay chưa, tóm tắt, các lỗi/cảnh báo. severity: warning/error. |
| `cycleChecks` | Array kết quả kiểm tra chu kỳ; hiển thị detail nếu có, không dùng thay status đánh giá. |
| `presets[]` | Tư thế ảnh: `id`, `name`, `kind:"image"`, `description` (mô tả), `view` (góc nhìn, dữ liệu mới dùng front/back/side_left/side_right), `status`, `image`, `imageUrl` và metadata bổ sung tùy config. Dùng imageUrl đã có prefix, không tự ghép trường image. |
| `animations[]` | `id`, `name`, `description`, `status`, `sprite` (ảnh sprite sheet), `manifest` (URL JSON chuyển động), `gif` (URL GIF), `loop` (hành động lặp hay một lần), `frames`. URLs sprite/manifest/gif đã có prefix. frame gồm `{presetId,name,image,durationMs}`. Các thông số motion/composition khác nếu có phục vụ renderer. |
| Config JSON tại configUrl | `version`: số phiên bản file; `character:{id,name,description}`: nhận diện; `default_preset`: mã tư thế mặc định hoặc null; `presets`: map presetId→thông tin tư thế; `animations`: map lượt→chuyển động; `kits` nếu có là cấu trúc tương thích cũ. Các path ảnh trong config có thể là tương đối; UI thông thường dùng URL đã chuẩn hóa trong KitDetail. |

Không tự thiết kế thêm trường cấu hình kit gửi qua API: phần lớn cấu hình public được trả nguyên từ pipeline, không có DTO response chặt cho mọi biến thể. Giao diện có thể bỏ qua các trường metadata bổ sung chưa dùng. Config JSON được lấy qua configUrl để xem/kết nối kỹ thuật; API chat chỉ nhận text và basePresetId.

### 3.4. Phong cách: StyleConfig và StyleDraft

| Trường | Kiểu và ý nghĩa |
| --- | --- |
| StyleConfig: `version`, `default_category`, `default_style`, `categories`, `styles` | Phiên bản catalog, lựa chọn mặc định, các nhóm và các style. |
| Category | `{id,label,allowed_styles:string[]}`. Chỉ cho chọn các style nằm trong allowed_styles. |
| StyleEntry | `id,name,description,preview_path,skill_path,style_path`; có thể có `asset_mode`, `render_engine`, `user_created`, `revision`, `publication`, `saved_draft_id`, `saved_draft_revision`, `skill_improvement_commit`. Các path và dấu commit là metadata backend; ảnh public lấy qua `/api/styles/{id}/preview`. |
| StyleDraft | `id,projectId,categoryId,sourceStyleId,baseStyleRevision,revision,status,stage,error,messages,design,preview,displayName,createdAt,updatedAt`; có thể có `archived,saved,tokenUsage`. |
| `messages[]` | `{role,text,images:[{id,filename}]}`. Dùng route references để xem ảnh đã gửi. |
| `design` | null hoặc `{name,description,asset_mode,reason,background,palette,traits,visual,composition,animation,positive,negative,sample_scene,assistant_message}`. Đây là thiết kế AI, không phải form input của POST messages. |
| Design cụ thể | palette: array `{name,hex}`; traits: object string→string; background: mã #RRGGBB; visual/composition/animation: object quy tắc; positive/negative: string[]; sample_scene: mô tả một ảnh mẫu; assistant_message: phản hồi giải thích. |
| `preview` | null hoặc `{revision:integer,imageUrl:string}`. Có thể giữ ảnh tốt của revision cũ khi đang tạo/lỗi ở revision mới. |
| `saved` | null hoặc `{styleId,revision}`; có khi đã lưu vào catalog. |

Style Studio hiện tạo **một ảnh mẫu tĩnh**, không phải video mẫu. Chỉ lưu khi status=succeeded và preview.revision=revision hiện tại. Chỉ mở chỉnh sửa sourceStyleId của style user_created=true. Không có API xóa style hoặc xóa draft.

### 3.5. Phiên sửa phase và cải tiến Skill

| Object / trường | Kiểu và ý nghĩa |
| --- | --- |
| PhaseSession: `id,projectId,rootSnapshotId,snapshotIds,snapshot,revision,status,stage,error,createdAt,updatedAt` | Phiên chỉnh sửa, chuỗi các preview đã chấp nhận, preview hiện tại và phiên bản integer. |
| `threads` | Object theo phase ID; mỗi thread `{messages,history}`. history là ID snapshot để undo riêng phase. |
| Thread message | `{id,role,text,images,time?}`. Ảnh lưu `{id,filename,useAs,extension,url}`; time là giây trong phase người dùng đang xem. |
| `requests` | Map requestId→hash, dùng chống trùng; frontend giữ nguyên, không chỉnh. |
| `operation` | null hoặc `{id,phaseId,undo,baseSnapshotId}`: thao tác gần nhất. |
| ImprovementSession | `id,projectId,rootSnapshotId,snapshotId,editSessionId,styleId,styleName,styleRevision,revision,status,stage,error,messages,analysis,requests,receipts,tokenUsage,createdAt,updatedAt`; có thêm operation và các trường view dưới đây. |
| ImprovementSession.operation | `{id,kind,text,analysisId}`; kind là analyze/chat, text/analysisId có thể null. |
| `outdated`, `latestSnapshotId?` | Phân tích đã cũ hoặc không còn đối chiếu được; snapshot mới nhất nếu xác định được. |
| `analysis` | null hoặc `{id,snapshotId,editRevision,items,warnings,createdAt}`. editRevision có thể null; warnings là string[]. |
| Analysis item | `{id,number,title,before,after,phaseIds,evidence,rule,verification,applied,appliedRevision?}`. number để hiển thị; id ổn định trong analysis để đối chiếu. verification source/limited; rule là quy tắc đề xuất; applied cho biết đã áp dụng. |
| Improvement message | `{id,role,text,analysisId}`: nội dung chat và analysis liên quan (có thể null). |
| `receipts`, `publication?` | Array requestId đã commit, token của commit nếu có. Thành công cập nhật được server xác nhận qua dữ liệu này và applied; không dựa vào lời AI đơn thuần. |

Phase stage: queued, analyzing, images, generating, compiling, checking, completed/failed. Cải tiến Skill: queued, analyzing, summarizing, preparing, saving, completed/failed. Chat giải thích có thể succeeded nhưng không tạo preview mới hoặc commit Skill.

### 3.6. Token usage

`tokenUsage?` là object theo giai đoạn (script, graphics, images, animation, phase_edits; Style Studio dùng style, cải tiến dùng skill_improvements). Trong các job video/kịch bản/phase/style, mỗi giai đoạn thường có input_tokens, output_tokens, cached_input_tokens, total_tokens, requests, unknown_requests; có thể thêm fresh_input_tokens, model_steps, image_tool_calls, unknown_model_steps_requests, unknown_image_tool_calls_requests, phases (map phase ID), shared, operations (map lượt), unattributed và steps của operations.

input/output/cached/total: số token; requests: số lượt AI; unknown_requests: số lượt thiếu số liệu; model_steps/image_tool_calls: số bước model/tool được quan sát. Cached input đã nằm trong input, không cộng lần nữa; fresh=input−cached, total=input+output. Nếu thiếu số liệu, hiển thị chưa biết; không tự tính như đã biết đầy đủ. Các snapshot usage là tổng tích lũy thay thế lần trước, không cộng dồn mỗi lần polling. Thống kê compact của pipeline nhân vật có thể là map theo request với generation_attempts/failures/retries, không đồng nhất với TokenCounts; KitDetail không có trường tokenUsage riêng trong contract hiện tại.

## 4. Hệ thống, dự án và upload

### `GET /api/health`

**Nhóm:** Vận hành. **Khi gọi:** Khi cần chẩn đoán môi trường render, không cần gọi mỗi lần poll dự án.

**Output HTTP 200:** ready boolean: các công cụ được kiểm tra đều có; dependencies là map tên công cụ→boolean.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/health
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{"ready": true, "dependencies": {"node": true, "npx": true, "ffmpeg": true, "ffprobe": true, "chrome": true}}
```

**Trạng thái/lỗi:** 200 kể cả khi ready=false; không phải HTTP lỗi khi thiếu công cụ.

**Tích hợp:** Không đảm bảo AI/TTS/toolchain đã hoạt động chỉ từ ready=true.

### `GET /api/projects`

**Nhóm:** Frontend. **Khi gọi:** Khi mở thư viện dự án hoặc tải lại ứng dụng.

**Output HTTP 200:** Wrapper projects: array Project (mục 3.2), sắp updatedAt giảm dần.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/projects
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "projects": [
    {
      "id": "demo",
      "title": "Vì sao có mưa?",
      "sourceContent": "Giải thích vì sao có mưa.",
      "categoryId": "all_styles",
      "styleId": "character-cartoon",
      "scenes": [
        {
          "id": "1",
          "name": "Mây chuyển động",
          "narration": "Không khí ẩm tạo thành mây.",
          "description": "Mây trôi qua bầu trời.",
          "duration": 7.25,
          "voiceover": "Không khí ẩm tạo thành mây.",
          "annotations": [],
          "duration_status": "estimated",
          "illustrationNumbers": []
        }
      ],
      "messages": [],
      "updatedAt": "2026-12-16T03:00:00+00:00",
      "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }
  ]
}
```

**Trạng thái/lỗi:** 200; một số record JSON hỏng bị bỏ qua. Lỗi filesystem/metadata không được xử lý hết có thể thành 500.

**Tích hợp:** Không có POST/PATCH/DELETE dự án. Frontend tạo projectId và lưu bản nháp local trước; server khôi phục từ kết quả đã lưu.

### `GET /api/projects/{project_id}/state`

**Nhóm:** Frontend. **Khi gọi:** Đọc lại khi mở dự án, khôi phục sau mất kết nối hoặc dùng làm dự phòng nếu SSE không hoạt động.

**Output HTTP 200:** ProjectState, giải thích từng trường tại mục 3.2. Bao gồm cả export riêng và bản sửa phase.

**Path/query:** project_id: string theo quy tắc projectId, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/projects/demo/state
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "projectId": "demo",
  "activeTask": {
    "id": "dddddddddddddddddddddddddddddddd",
    "type": "video",
    "status": "queued",
    "stage": "script",
    "progress": null,
    "error": null
  },
  "activeTasks": [
    {
      "id": "dddddddddddddddddddddddddddddddd",
      "type": "video",
      "status": "queued",
      "stage": "script",
      "progress": null,
      "error": null
    }
  ],
  "video": {
    "id": "dddddddddddddddddddddddddddddddd",
    "projectId": "demo",
    "categoryId": "all_styles",
    "styleId": "character-cartoon",
    "status": "queued",
    "stage": "script",
    "error": null,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "updatedAt": "2026-12-16T03:00:00+00:00"
  },
  "script": null,
  "graphics": null,
  "preview": null,
  "export": null,
  "lastSuccessfulExport": null,
  "phaseEdit": null,
  "error": null
}
```

**Trạng thái/lỗi:** 404: ID không hợp lệ hoặc chưa có dữ liệu server; 503: lỗi đọc filesystem.

**Tích hợp:** Frontend mới nên nhận tiến độ dự án qua `/events`; chỉ poll khoảng 1,5 giây khi dùng cách dự phòng. Không gom chat kit, draft phong cách, cải tiến Skill. Giữ lastSuccessfulExport nếu export mới lỗi. Kiểm tra scriptId/snapshotId/revision để biết các kết quả có cùng phiên bản không.

### `GET /api/projects/{project_id}/events`

**Nhóm:** Frontend, SSE. **Khi gọi:** Sau khi tạo tác vụ hoặc mở lại dự án có tác vụ đang chạy.

**Output HTTP 200:** `text/event-stream`. Sự kiện `state` đầu tiên chứa toàn bộ ProjectState hiện tại; sự kiện `state` tiếp theo chứa bản mới nhất khi worker ghi thay đổi. Các cập nhật nhanh có thể gộp lại. Comment `: ping` giữ kết nối khi không có cập nhật. Khi dự án bị xóa trong lúc đang kết nối, backend gửi sự kiện `missing` và đóng luồng.

**Trạng thái/lỗi:** 404 nếu dự án chưa có dữ liệu server; 503 nếu không đọc được trạng thái trước khi mở luồng. Trình duyệt tự nối lại khi mất kết nối; mỗi lần nối lại nhận bản trạng thái đầy đủ. Xem ví dụ frontend và giới hạn nhiều tiến trình trong [VIDEO_FLOW_EVENTS.md](VIDEO_FLOW_EVENTS.md).

### `POST /api/images`

**Nhóm:** Frontend. **Khi gọi:** Khi người dùng chọn ảnh, trước khi gửi binding vào scripts/videos.

**Output HTTP 201:** id: mã ảnh server; number/kind: vai trò; sha256: hash nội dung. Không trả URL ảnh gốc qua API này.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `number` | integer | Có | Số thứ tự ảnh 1–10000; dùng để nhắc @image_1, @image_2… |
| `kind` | string | Có | Loại ảnh: reference (tham khảo) hoặc illustration (minh họa dùng trong cảnh). |
| `filename` | string | Có | Tên file gốc khi upload; 1–255 ký tự. Trong ExportConfig: tên MP4 1–120 ký tự, tự thêm .mp4. |
| `dataUrl` | string | Có | Chuỗi `data:<MIME>;base64,<nội dung file>`. Gửi dữ liệu ảnh, không gửi đường dẫn trên máy người dùng. |

**Ví dụ request:**

```http
POST /api/images
Content-Type: application/json
```

```json
{
  "projectId": "demo",
  "number": 1,
  "kind": "illustration",
  "filename": "anh-mau.png",
  "dataUrl": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMwTpv5HwAENAIyWy0K4AAAAABJRU5ErkJggg=="
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "44444444444444444444444444444444",
  "number": 1,
  "kind": "illustration",
  "sha256": "1432c6765dea9d78715445ac73e83e158cfc3fce8e9d94db16228c933ef7440b"
}
```

**Trạng thái/lỗi:** 422: sai kind, MIME/base64, ảnh rỗng/hỏng hoặc >5 MiB; 503: không lưu được ảnh.

**Tích hợp:** Đổi id nhận được thành images[].imageId. @image_1 tương ứng number=1; tải nhiều ảnh bằng nhiều request. Chưa có API upload batch hoặc xóa ảnh upload.

## 5. Video, kịch bản và đồ họa

### `POST /api/videos`

**Nhóm:** Frontend. **Khi gọi:** Nút Tạo video; backend điều phối từ nội dung đến MP4.

**Output HTTP 202:** VideoJob. Lưu id để cancel hoặc GET chính xác pipeline; theo dõi màn hình qua /state.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `content` | string | Có | Nội dung người dùng nhập; không chỉ chứa khoảng trắng; tối đa 5 × 1024 × 1024 ký tự. |
| `images` | array (ImageBinding) | Không | Danh sách ảnh. Cấu trúc phần tử được giải thích ngay dưới bảng hoặc trong phần dữ liệu chung. Tối đa 100 ImageBinding. |
| `styleId` | string | Có | Mã phong cách lấy từ style-config; phải thuộc allowed_styles của nhóm đã chọn. |
| `categoryId` | string | Có | Mã nhóm chủ đề lấy từ style-config. |
| `scriptId` | string / null | Không | Mã kịch bản đã tạo thành công, thuộc cùng dự án. Trong VideoRequest: bỏ để backend tự tạo. |

**Ví dụ request:**

```http
POST /api/videos
Content-Type: application/json
```

```json
{
  "projectId": "demo",
  "content": "Giải thích vì sao có mưa.",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "images": []
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "dddddddddddddddddddddddddddddddd",
  "projectId": "demo",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "status": "queued",
  "stage": "script",
  "error": null
}
```

**Trạng thái/lỗi:** 422: input/style không hợp lệ; 404: scriptId không tồn tại; 409: đang sửa kịch bản, kịch bản chưa thành công/khác project; 503: không khởi tạo/lưu được.

**Tích hợp:** images là ImageBinding (mục 2.2). content vẫn bắt buộc khi gửi scriptId. Cùng project đang queued/running thì trả job đang chạy dù payload mới khác; UI nên khóa nút hoặc cancel trước khi tạo lại. Sau lỗi, cùng input/style có thể tiếp tục ID pipeline cũ và tái dùng các bước đã thành công. Lần tạo đầu tự xuất MP4, không cần POST exports thêm.

### `GET /api/videos/{video_id}`

**Nhóm:** Frontend / theo dõi riêng. **Khi gọi:** Khi cần trạng thái chính xác của ID pipeline vừa nhận.

**Output HTTP 200:** VideoJob có thể nhúng script, graphics, export theo các child ID đã có (mục 3.1).

**Path/query:** video_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/videos/dddddddddddddddddddddddddddddddd
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "dddddddddddddddddddddddddddddddd",
  "projectId": "demo",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "status": "running",
  "stage": "graphics",
  "error": null,
  "scriptJobId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "graphicsJobId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "script": {
    "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "projectId": "demo",
    "status": "succeeded",
    "stage": "completed",
    "createdAt": "2026-12-16T03:00:00+00:00",
    "updatedAt": "2026-12-16T03:00:00+00:00",
    "error": null,
    "result": {
      "title": "Vì sao có mưa?",
      "scenes": [
        {
          "id": "1",
          "name": "Mây chuyển động",
          "narration": "Không khí ẩm tạo thành mây.",
          "description": "Mây trôi qua bầu trời.",
          "duration": 7.25,
          "voiceover": "Không khí ẩm tạo thành mây.",
          "annotations": [],
          "duration_status": "estimated",
          "illustrationNumbers": []
        }
      ]
    }
  },
  "graphics": {
    "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "projectId": "demo",
    "config": {
      "projectId": "demo",
      "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "categoryId": "all_styles",
      "styleId": "character-cartoon"
    },
    "status": "queued",
    "stage": "queued",
    "completed": 0,
    "total": 0,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "updatedAt": "2026-12-16T03:00:00+00:00",
    "attempt": 1,
    "result": null,
    "error": null,
    "workflow": "assets-v1",
    "confirmed": false,
    "previews": [{"id": "1", "name": "Mây chuyển động", "complete": false, "assets": []}]
  }
}
```

**Trạng thái/lỗi:** 404: ID sai hoặc không có job.

**Tích hợp:** Có thể dùng /state thay cho GET này để gom màn hình. Dừng polling khi succeeded/failed/cancelled; status failed có thể giữ stage cũ.

### `POST /api/videos/{video_id}/cancel`

**Nhóm:** Frontend. **Khi gọi:** Nút Dừng khi pipeline đang queued/running.

**Output HTTP 200:** VideoJob sau yêu cầu dừng, kèm trạng thái con. Job đã kết thúc thì giữ nguyên.

**Path/query:** video_id: hex32, bắt buộc.

**Body:** không có; có thể gửi `{}`.

**Ví dụ request:**

```http
POST /api/videos/dddddddddddddddddddddddddddddddd/cancel
```

```json
{}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "dddddddddddddddddddddddddddddddd",
  "projectId": "demo",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "status": "cancelled",
  "stage": "cancelled",
  "error": null
}
```

**Trạng thái/lỗi:** 404: ID sai hoặc không có job.

**Tích hợp:** Dừng cả script/graphics/export đang hoạt động của pipeline. Không xóa kết quả trước đó. Không có route cancel riêng cho job thành phần, kit, draft, phase hoặc Skill.

### `POST /api/scripts`

**Nhóm:** Thành phần. **Khi gọi:** Khi giao diện cho tạo/duyệt kịch bản riêng trước khi dựng video.

**Output HTTP 202:** ScriptJob ban đầu, result=null; khi thành công nhận title/scenes qua GET hoặc /state.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `content` | string | Có | Nội dung người dùng nhập; không chỉ chứa khoảng trắng; tối đa 5 × 1024 × 1024 ký tự. |
| `images` | array (ImageBinding) | Không | Danh sách ảnh. Cấu trúc phần tử được giải thích ngay dưới bảng hoặc trong phần dữ liệu chung. Tối đa 100 ImageBinding. |
| `styleId` | string / null | Không | Mã phong cách lấy từ style-config; phải thuộc allowed_styles của nhóm đã chọn. |

**Ví dụ request:**

```http
POST /api/scripts
Content-Type: application/json
```

```json
{"projectId": "demo", "content": "Giải thích vì sao có mưa.", "images": [], "styleId": "character-cartoon"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "projectId": "demo",
  "status": "queued",
  "stage": "queued",
  "error": null,
  "result": null
}
```

**Trạng thái/lỗi:** 422: nội dung/ảnh liên kết không hợp lệ; 503: không khởi tạo/lưu được. Lỗi AI sau khi đã nhận thể hiện bằng rejected/failed khi GET.

**Tích hợp:** Tối đa 100 ImageBinding; cùng project đang có script job active sẽ trả job đó. Có thể tạo visual_script không lời đọc. API này không tự tạo video; dùng scriptId kết quả trong POST videos.

### `GET /api/scripts/{script_id}`

**Nhóm:** Thành phần / theo dõi riêng. **Khi gọi:** Poll ID tạo hoặc sửa kịch bản nếu không dùng /state.

**Output HTTP 200:** ScriptJob với result title/scenes/research/warnings và sourceContent khi sửa thành công.

**Path/query:** script_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/scripts/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "projectId": "demo",
  "status": "succeeded",
  "stage": "completed",
  "error": null,
  "result": {
    "title": "Vì sao có mưa?",
    "scenes": [
      {
        "id": "1",
        "name": "Mây chuyển động",
        "narration": "Không khí ẩm tạo thành mây.",
        "description": "Mây trôi qua bầu trời.",
        "duration": 7.25,
        "voiceover": "Không khí ẩm tạo thành mây.",
        "annotations": [],
        "duration_status": "estimated",
        "illustrationNumbers": []
      }
    ]
  }
}
```

**Trạng thái/lỗi:** 404: ID không hợp lệ hoặc không tìm thấy job.

**Tích hợp:** Dừng polling ở succeeded/rejected/failed/cancelled. Không có GET JSON kịch bản canonical hoặc endpoint tải JSON riêng; scenes là bản hiển thị cho UI.

### `POST /api/script-revisions`

**Nhóm:** Frontend. **Khi gọi:** Nút Sửa kịch bản, Sửa cảnh hoặc Hoàn tác kịch bản.

**Output HTTP 202:** ScriptJob mới có baseScriptId và payload yêu cầu; theo dõi bằng id trả về hoặc /state.script.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `baseScriptId` | string | Có | Mã phiên bản kịch bản thành công mới nhất đang muốn sửa. |
| `requestId` | string | Có | Mã yêu cầu 32 ký tự hex thường; giữ nguyên ID và payload khi retry do mất kết nối. |
| `instruction` | string | Không | Nội dung cần sửa, tối đa 10000 ký tự; bắt buộc có chữ khi operation=edit. Mặc định: `""`. |
| `scope` | `all` / `scene` | Không | all: toàn bộ kịch bản; scene: chỉ một cảnh. Mặc định: `"all"`. |
| `sceneId` | string / null | Không | Mã cảnh dạng chuỗi, 1–100 ký tự; bắt buộc khi scope=scene; không gửi khi scope=all. |
| `operation` | `edit` / `undo` | Không | edit: tạo bản sửa; undo: hoàn tác phiên bản, chỉ dùng scope=all. Mặc định: `"edit"`. |

**Ví dụ request:**

```http
POST /api/script-revisions
Content-Type: application/json
```

```json
{
  "projectId": "demo",
  "baseScriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "requestId": "33333333333333333333333333333333",
  "instruction": "Rút gọn lời đọc của cảnh 1.",
  "scope": "scene",
  "sceneId": "1",
  "operation": "edit"
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "66666666666666666666666666666666",
  "projectId": "demo",
  "status": "queued",
  "stage": "queued",
  "error": null,
  "result": null,
  "baseScriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "requestId": "33333333333333333333333333333333",
  "instruction": "Rút gọn lời đọc của cảnh 1.",
  "scope": "scene",
  "sceneId": "1",
  "operation": "edit"
}
```

**Trạng thái/lỗi:** 404: không có kịch bản gốc; 409: base không phải bản thành công mới nhất/khác project, có script/video/phase đang chạy, requestId trùng khác payload; 422: scope/scene/operation không phù hợp; 503: lỗi khởi tạo/lưu.

**Tích hợp:** scope=scene phải có sceneId; scope=all phải bỏ/null sceneId. operation=undo chỉ scope=all, instruction được bỏ; baseScriptId là bản sửa hiện tại có parent. Undo cũng tạo ID mới. Backend giữ số lượng/thứ tự/ID cảnh, kể cả scope=all. Cập nhật content từ result.sourceContent, rồi POST videos với scriptId mới để dựng lại; exports chỉ render preview cũ, không áp dụng bản sửa kịch bản.

### `POST /api/graphics`

**Nhóm:** Thành phần. **Khi gọi:** Khi muốn chạy đồ họa từ kịch bản đã có và có màn hình duyệt PNG riêng.

**Output HTTP 202:** GraphicsJob (mục 3.1), previews và result xuất hiện dần.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `scriptId` | string | Có | Mã kịch bản đã tạo thành công, thuộc cùng dự án. Trong VideoRequest: bỏ để backend tự tạo. |
| `categoryId` | string | Có | Mã nhóm chủ đề lấy từ style-config. |
| `styleId` | string | Có | Mã phong cách lấy từ style-config; phải thuộc allowed_styles của nhóm đã chọn. |
| `previewOnly` | boolean | Không | true: ưu tiên dừng duyệt ảnh; false: dựng preview đầy đủ. Có thể tự bỏ bước duyệt nếu không cần PNG. Mặc định: `true`. |

**Ví dụ request:**

```http
POST /api/graphics
Content-Type: application/json
```

```json
{
  "projectId": "demo",
  "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "previewOnly": true
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "projectId": "demo",
  "config": {
    "projectId": "demo",
    "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "categoryId": "all_styles",
    "styleId": "character-cartoon"
  },
  "status": "queued",
  "stage": "queued",
  "completed": 0,
  "total": 0,
  "attempt": 1,
  "result": null,
  "error": null,
  "workflow": "assets-v1",
  "confirmed": false,
  "previews": [{"id": "1", "name": "Mây chuyển động", "complete": false, "assets": []}]
}
```

**Trạng thái/lỗi:** 409: kịch bản chưa thành công/khác dự án/thiếu JSON hợp lệ hoặc ảnh nguồn lỗi; 422: input/style không hợp lệ; 503: không khởi tạo được.

**Tích hợp:** previewOnly mặc định true; nếu không cần PNG backend tự chuyển sang dựng đầy đủ và không dừng xác nhận. API videos đã điều phối bước này. Có thể trả job active hiện có, chờ duyệt cùng cấu hình hoặc retry ID lỗi phù hợp.

### `POST /api/previews`

**Nhóm:** Cũ — deprecated. **Khi gọi:** Chỉ duy trì client cũ tạo đồ họa qua tên previews.

**Output HTTP 202:** Giống POST graphics vì cùng hàm xử lý.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `scriptId` | string | Có | Mã kịch bản đã tạo thành công, thuộc cùng dự án. Trong VideoRequest: bỏ để backend tự tạo. |
| `categoryId` | string | Có | Mã nhóm chủ đề lấy từ style-config. |
| `styleId` | string | Có | Mã phong cách lấy từ style-config; phải thuộc allowed_styles của nhóm đã chọn. |
| `previewOnly` | boolean | Không | true: ưu tiên dừng duyệt ảnh; false: dựng preview đầy đủ. Có thể tự bỏ bước duyệt nếu không cần PNG. Mặc định: `true`. |

**Ví dụ request:**

```http
POST /api/previews
Content-Type: application/json
```

```json
{
  "projectId": "demo",
  "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "previewOnly": true
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "projectId": "demo",
  "config": {
    "projectId": "demo",
    "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "categoryId": "all_styles",
    "styleId": "character-cartoon"
  },
  "status": "queued",
  "stage": "queued",
  "completed": 0,
  "total": 0,
  "attempt": 1,
  "result": null,
  "error": null,
  "workflow": "assets-v1",
  "confirmed": false,
  "previews": [{"id": "1", "name": "Mây chuyển động", "complete": false, "assets": []}]
}
```

**Trạng thái/lỗi:** Giống POST /api/graphics: 409/422/503.

**Tích hợp:** Frontend mới dùng POST /api/graphics hoặc luồng đầy đủ POST /api/videos. Không nhầm POST alias với GET snapshot.

### `GET /api/graphics/{graphics_id}`

**Nhóm:** Thành phần / theo dõi riêng. **Khi gọi:** Poll bước đồ họa hoặc mở màn hình duyệt ảnh.

**Output HTTP 200:** GraphicsJob; result có thể là snapshot từng phần ngay khi job còn running.

**Path/query:** graphics_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/graphics/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "projectId": "demo",
  "config": {
    "projectId": "demo",
    "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "categoryId": "all_styles",
    "styleId": "character-cartoon"
  },
  "status": "awaiting_confirmation",
  "stage": "awaiting_confirmation",
  "completed": 1,
  "total": 1,
  "attempt": 1,
  "result": null,
  "error": null,
  "workflow": "assets-v1",
  "confirmed": false,
  "previews": [
    {
      "id": "1",
      "name": "Mây chuyển động",
      "complete": true,
      "assets": [
        {
          "id": "CLOUD",
          "assetId": "CLOUD",
          "name": "Mây",
          "category": "object",
          "pose": "Mây trắng",
          "transparent": true,
          "width": 1024,
          "height": 1024,
          "sha256": "9999999999999999999999999999999999999999999999999999999999999999",
          "url": "/api/graphics/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/previews/9999999999999999999999999999999999999999999999999999999999999999.png"
        }
      ]
    }
  ]
}
```

**Trạng thái/lỗi:** 404: ID sai/không có tác vụ.

**Tích hợp:** awaiting_confirmation: chờ POST confirm. Không export khi result.complete=false. Có thể dùng /state.graphics để gom trạng thái.

### `POST /api/graphics/{graphics_id}/confirm`

**Nhóm:** Thành phần. **Khi gọi:** Người dùng xác nhận các PNG đã sẵn sàng để dựng animation.

**Output HTTP 202:** GraphicsJob confirmed=true, quay lại queued để dựng tiếp.

**Path/query:** graphics_id: hex32, bắt buộc.

**Body:** không có; có thể gửi `{}`.

**Ví dụ request:**

```http
POST /api/graphics/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/confirm
```

```json
{}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "projectId": "demo",
  "config": {
    "projectId": "demo",
    "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "categoryId": "all_styles",
    "styleId": "character-cartoon"
  },
  "status": "queued",
  "stage": "queued",
  "completed": 0,
  "total": 0,
  "attempt": 1,
  "result": null,
  "error": null,
  "workflow": "assets-v1",
  "confirmed": true,
  "previews": [
    {
      "id": "1",
      "name": "Mây chuyển động",
      "complete": true,
      "assets": [
        {
          "id": "CLOUD",
          "assetId": "CLOUD",
          "name": "Mây",
          "category": "object",
          "pose": "Mây trắng",
          "transparent": true,
          "width": 1024,
          "height": 1024,
          "sha256": "9999999999999999999999999999999999999999999999999999999999999999",
          "url": "/api/graphics/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/previews/9999999999999999999999999999999999999999999999999999999999999999.png"
        }
      ]
    }
  ]
}
```

**Trạng thái/lỗi:** 404: không có job; 409: không phải luồng assets-v1, chưa chờ duyệt/ảnh thiếu, hoặc project có job đồ họa khác đang chạy; 503: không khởi chạy được.

**Tích hợp:** Không gửi danh sách ảnh hoặc chỉnh sửa ảnh qua endpoint này. Nếu đã confirmed và active/succeeded thì trả lại job; /videos tự xác nhận khi cần.

### `GET /api/graphics/{graphics_id}/previews/{filename}`

**Nhóm:** Tài nguyên. **Khi gọi:** Hiển thị ảnh thành phần từ graphics.previews[].assets[].url.

**Output HTTP 200:** PNG thật, Cache-Control no-store.

**Path/query:** graphics_id: hex32; filename: SHA-256 64 ký tự hex + .png, đều bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/graphics/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/previews/9999999999999999999999999999999999999999999999999999999999999999.png
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: no-store

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy PNG thành phần."}
```

**Trạng thái/lỗi:** 404: ID/tên file sai, ảnh chưa sẵn sàng hoặc hash đã đổi.

**Tích hợp:** Dùng URL từ response, không dùng assetId làm filename.

## 6. Preview và xuất MP4

### `GET /api/previews/{snapshot_id}`

**Nhóm:** Frontend / đọc riêng. **Khi gọi:** Mở lại preview hoặc lấy snapshot theo ID cụ thể.

**Output HTTP 200:** PreviewSnapshot (mục 3.2), có thể mới có một phần phase.

**Path/query:** snapshot_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "revision": "9999999999999999999999999999999999999999999999999999999999999999",
  "projectId": "demo",
  "scriptId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "renderer": "motion-canvas-v1",
  "complete": true,
  "totalPhases": 1,
  "styleRevision": 1,
  "assetMode": "mixed",
  "duration": 7.25,
  "width": 1920,
  "height": 1080,
  "phases": [
    {
      "id": "1",
      "name": "Mây chuyển động",
      "duration": 7.25,
      "url": "/api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/phase_1.html"
    }
  ]
}
```

**Trạng thái/lỗi:** 404: ID sai hoặc không còn snapshot.json/preview.json; metadata hỏng không được route xử lý hết có thể thành 500.

**Tích hợp:** Nếu đã dùng /state.preview thì không cần GET thêm mỗi vòng poll. URL public vẫn dùng ID ngay cả khi thư mục lưu có tên dễ đọc.

### `GET /api/previews/{snapshot_id}/index.html`

**Nhóm:** Tài nguyên. **Khi gọi:** Muốn nhúng trình phát toàn bộ playlist có sẵn.

**Output HTTP 200:** HTML playlist chỉ có sau khi preview hoàn chỉnh.

**Path/query:** snapshot_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/index.html
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Cache-Control: no-store

<html>...</html>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy trình phát preview."}
```

**Trạng thái/lỗi:** 404: preview không có snapshot hoàn chỉnh hoặc thiếu index.html.

**Tích hợp:** UI hiện tại xem theo từng phase; index.html là lựa chọn khác nếu cần cả playlist.

### `GET /api/previews/{snapshot_id}/{filename}`

**Nhóm:** Tài nguyên. **Khi gọi:** Hiển thị từng cảnh trong iframe.

**Output HTTP 200:** HTML animation của phase đã được công bố.

**Path/query:** snapshot_id: hex32; filename chỉ nhận phase_N.html với N>=1; đều bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/phase_1.html
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
Cache-Control: no-store

<html>...</html>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy phase."}
```

**Trạng thái/lỗi:** 404: phase chưa công bố, tên sai, file mất hoặc URL không có trong phases.

**Tích hợp:** Dùng phases[].url. Không tự đoán phase kế tiếp khi preview.complete=false. Xem giao thức iframe/audio ở mục 11.5.

### `GET /api/previews/{snapshot_id}/assets/{asset_path:path}`

**Nhóm:** Tài nguyên. **Khi gọi:** Trình duyệt tải tài nguyên HTML preview hoặc audio của phase.

**Output HTTP 200:** File .js/.css/font/.mp3/.wav/.png/.gif/.jpeg/.jpg/.webp; MIME theo loại file.

**Path/query:** snapshot_id: hex32; asset_path: đường dẫn tương đối bên trong assets, có thể có thư mục con; bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/assets/audio/narration.wav
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: audio/x-wav
Cache-Control: public, max-age=31536000, immutable

<binary WAV>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy tài nguyên preview."}
```

**Trạng thái/lỗi:** 404: preview/file mất, đuôi không được phép hoặc đường dẫn ra ngoài assets.

**Tích hợp:** Không tải .tsx, prompt, log hoặc tùy ý đọc filesystem qua route này. Dùng URL audio thực tế; MIME WAV có thể phụ thuộc hệ thống.

### `POST /api/exports`

**Nhóm:** Frontend / thành phần. **Khi gọi:** Nút Xuất lại từ preview hoàn chỉnh, đặc biệt sau sửa phase.

**Output HTTP 202:** ExportJob; khi kết thúc result có videoUrl/downloadUrl/bytes.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `snapshotId` | string | Có | Mã preview đã hoàn tất; lấy từ preview.id. Không phải mã video hoặc mã tác vụ xuất. |
| `config` | ExportConfig | Có | Object cấu hình xuất; bắt buộc có, có thể gửi {} để dùng mặc định. |

**Ví dụ request:**

```http
POST /api/exports
Content-Type: application/json
```

```json
{
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "config": {"filename": "vi-sao-co-mua", "fps": 30, "quality": "delivery"}
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "cccccccccccccccccccccccccccccccc",
  "projectId": "demo",
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "revision": "9999999999999999999999999999999999999999999999999999999999999999",
  "status": "queued",
  "stage": "queued",
  "config": {"filename": "vi-sao-co-mua.mp4", "fps": 30, "quality": "delivery"},
  "duration": 7.25,
  "width": 1920,
  "height": 1080,
  "error": null,
  "progress": null,
  "result": null
}
```

**Trạng thái/lỗi:** 404: preview nguồn không còn hoặc chỉ là preview từng phần; 409: snapshot thiếu dữ liệu/hỏng; 422: cấu hình sai; 503: không tạo/lưu được tác vụ.

**Tích hợp:** config bắt buộc là object; {} dùng filename="video-cua-toi.mp4", fps=30, quality=delivery. Chỉ nhận fps=30 và quality=delivery; tên không chứa /, backslash, NUL, xuống dòng; không nhận tên chỉ là "." hoặc "..". Cùng snapshot+cấu hình đang chạy thì trả cùng job. Không gọi thêm ở lần tạo video đầy đủ đầu tiên.

### `GET /api/exports/{job_id}`

**Nhóm:** Frontend / theo dõi riêng. **Khi gọi:** Poll riêng tác vụ xuất nếu không dùng /state.

**Output HTTP 200:** ExportJob, progress có thể null, result chỉ có khi thành công.

**Path/query:** job_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/exports/cccccccccccccccccccccccccccccccc
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "cccccccccccccccccccccccccccccccc",
  "projectId": "demo",
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "revision": "9999999999999999999999999999999999999999999999999999999999999999",
  "status": "succeeded",
  "stage": "complete",
  "config": {"filename": "vi-sao-co-mua.mp4", "fps": 30, "quality": "delivery"},
  "duration": 7.25,
  "width": 1920,
  "height": 1080,
  "error": null,
  "progress": 100,
  "result": {
    "videoUrl": "/api/exports/cccccccccccccccccccccccccccccccc/file",
    "downloadUrl": "/api/exports/cccccccccccccccccccccccccccccccc/file?download=true",
    "bytes": 123456
  }
}
```

**Trạng thái/lỗi:** 404: ID sai hoặc không có tác vụ.

**Tích hợp:** Dừng polling ở succeeded/failed/cancelled. Giữ MP4 thành công trước đó nếu xuất lại lỗi; /state đã có lastSuccessfulExport để hỗ trợ việc này.

### `GET /api/exports/{job_id}/file`

**Nhóm:** Tài nguyên — đường dẫn MP4 chính. **Khi gọi:** Dùng cho thẻ video hoặc nút Tải MP4 sau khi xuất thành công.

**Output HTTP 200:** File video/mp4; download=false là inline, true là attachment với tên config.filename.

**Path/query:** job_id: hex32 bắt buộc. Query download: boolean tùy chọn, mặc định false; nên gửi true/false.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/exports/cccccccccccccccccccccccccccccccc/file
Range: bytes=0-9
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 206 Partial Content
Content-Type: video/mp4
Content-Disposition: inline; filename="video.mp4"
Content-Range: bytes 0-9/123456

<10 bytes MP4>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Video chưa xuất xong."}
```

**Trạng thái/lỗi:** 409: status chưa succeeded; 404: ID/file không có; 422: query boolean sai. HTTP Range hợp lệ có thể trả 206, khoảng không phù hợp có thể trả 416.

**Tích hợp:** Phát: result.videoUrl. Tải: result.downloadUrl thường thêm ?download=true. Không fetch JSON cho file. Hỗ trợ Range để tua; proxy cần chuyển tiếp Range và các header phản hồi.

### `GET /api/exports/{job_id}/video`

**Nhóm:** Cũ — deprecated / tài nguyên. **Khi gọi:** Chỉ phục vụ URL đã lưu hoặc client cũ.

**Output HTTP 200:** Cùng MP4, inline.

**Path/query:** job_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/exports/cccccccccccccccccccccccccccccccc/video
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: video/mp4
Content-Disposition: inline; filename="video.mp4"

<binary MP4>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Video chưa xuất xong."}
```

**Trạng thái/lỗi:** 404/409 như /file; hỗ trợ Range khi phát/tải.

**Tích hợp:** Thay bằng /api/exports/{job_id}/file. URL cũ vẫn hoạt động, không phải redirect.

### `GET /api/exports/{job_id}/download`

**Nhóm:** Cũ — deprecated / tài nguyên. **Khi gọi:** Chỉ phục vụ URL đã lưu hoặc client cũ.

**Output HTTP 200:** Cùng MP4, attachment.

**Path/query:** job_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/exports/cccccccccccccccccccccccccccccccc/download
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: video/mp4
Content-Disposition: attachment; filename="video.mp4"

<binary MP4>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Video chưa xuất xong."}
```

**Trạng thái/lỗi:** 404/409 như /file; hỗ trợ Range khi phát/tải.

**Tích hợp:** Thay bằng /api/exports/{job_id}/file?download=true. URL cũ vẫn hoạt động, không phải redirect.

## 7. Nhân vật và thư viện

Các route giữ style_id để tương thích nhưng dùng thư viện chung. Frontend mới dùng `style_id=shared`. Tạo mới từ ảnh nguồn rồi chat trực tiếp, không có API tạo nhân vật chỉ từ một prompt trống ảnh. Pipeline nội bộ được giải thích ở mục 12.

### `POST /api/styles/{style_id}/kit-references`

**Nhóm:** Frontend. **Khi gọi:** Người dùng tải ảnh nguồn để đăng ký nhân vật và bắt đầu chat.

**Output HTTP 201:** KitImage origin=reference, id để gọi GET/chat; imageUrl là ảnh nguồn chuẩn hóa PNG.

**Path/query:** style_id: string, khuyến nghị shared.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `filename` | string | Có | Tên file gốc khi upload; 1–255 ký tự. Trong ExportConfig: tên MP4 1–120 ký tự, tự thêm .mp4. |
| `dataUrl` | string | Có | Chuỗi `data:<MIME>;base64,<nội dung file>`. Gửi dữ liệu ảnh, không gửi đường dẫn trên máy người dùng. |

**Ví dụ request:**

```http
POST /api/styles/shared/kit-references
Content-Type: application/json
```

```json
{
  "filename": "Xeko.png",
  "dataUrl": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMwTpv5HwAENAIyWy0K4AAAAABJRU5ErkJggg=="
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "styleId": "shared",
  "origin": "reference",
  "name": "Xeko",
  "filename": "Xeko.png",
  "folder": "xeko",
  "format": "png",
  "size": 70,
  "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
}
```

**Trạng thái/lỗi:** 404: style/thư viện sai; 422: ảnh sai/tĩnh không hợp lệ, SVG, quá dung lượng/pixel hoặc hoàn toàn trong suốt; 503: không ghi được/đang dừng.

**Tích hợp:** Upload là JSON, không multipart. Nhân vật được đăng ký vào thư viện dùng @tên ngay; ảnh nguồn giữ riêng sau khi AI sinh kết quả. Chưa tự sinh tư thế hay GIF chỉ từ thao tác upload.

### `POST /api/styles/{style_id}/kits`

**Nhóm:** Frontend / upload kit có sẵn. **Khi gọi:** Tab tải kit có sẵn: giữ nguyên ảnh PNG/JPG/WEBP hoặc SVG tĩnh.

**Output HTTP 201:** KitImage của ảnh tải lên; id dùng mở chi tiết/đổi tên/xóa.

**Path/query:** style_id: string, khuyến nghị shared.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `filename` | string | Có | Tên file gốc khi upload; 1–255 ký tự. Trong ExportConfig: tên MP4 1–120 ký tự, tự thêm .mp4. |
| `dataUrl` | string | Có | Chuỗi `data:<MIME>;base64,<nội dung file>`. Gửi dữ liệu ảnh, không gửi đường dẫn trên máy người dùng. |

**Ví dụ request:**

```http
POST /api/styles/shared/kits
Content-Type: application/json
```

```json
{
  "filename": "Xeko.png",
  "dataUrl": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMwTpv5HwAENAIyWy0K4AAAAABJRU5ErkJggg=="
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "styleId": "shared",
  "name": "Xeko",
  "filename": "Xeko.png",
  "folder": "xeko",
  "format": "png",
  "size": 70,
  "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/image"
}
```

**Trạng thái/lỗi:** 404: style sai; 422: ảnh/SVG không hợp lệ, SVG có mã thực thi/liên kết ngoài, quá 5 MiB hoặc raster quá 32 triệu pixel; 503: ghi lỗi.

**Tích hợp:** Khác kit-references: đây là ảnh tải sẵn; SVG xem được nhưng không chat AI. Không tự tách ảnh thành bộ phận nhân vật.

### `GET /api/styles/{style_id}/kits`

**Nhóm:** Frontend. **Khi gọi:** Mở thư viện; chọn upload hoặc AI bằng query.

**Output HTTP 200:** {kits: KitImage[]}; origin=ai thường có outputs array trong từng nhân vật.

**Path/query:** style_id: string bắt buộc. origin: upload hoặc ai, tùy chọn, mặc định upload. Ví dụ thư viện AI: /api/styles/shared/kits?origin=ai.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/shared/kits?origin=ai
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "kits": [
    {
      "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
      "styleId": "shared",
      "origin": "reference",
      "name": "Xeko",
      "filename": "Xeko.png",
      "folder": "xeko",
      "format": "png",
      "size": 70,
      "createdAt": "2026-12-16T03:00:00+00:00",
      "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png",
      "outputs": [
        {
          "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
          "styleId": "shared",
          "origin": "reference",
          "name": "Xeko - ảnh gốc",
          "filename": "source.png",
          "folder": "xeko",
          "format": "png",
          "size": 70,
          "createdAt": "2026-12-16T03:00:00+00:00",
          "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png",
          "outputId": "original",
          "preview": "source.png",
          "framing": {"width": 1, "height": 1, "bounds": [0, 0, 1, 1]}
        }
      ]
    }
  ]
}
```

**Trạng thái/lỗi:** 404: style sai; 422: origin sai; 503: không đọc/ghi được thư viện.

**Tích hợp:** Ví dụ response là origin=ai. Mặc định upload chỉ liệt kê image.json của kit tải sẵn, không dùng để tìm mọi phiên tham chiếu. AI có thể bao gồm ảnh nguồn chưa có kết quả mới; đọc kits[].outputs để vẽ các thẻ. Sắp theo createdAt/id tăng dần, không phân trang. Một số GET kit có dựng lại index/publication từ dữ liệu lưu.

### `GET /api/styles/{style_id}/kit-sessions`

**Nhóm:** Frontend. **Khi gọi:** Hiển thị danh sách nhân vật/phiên đã chat để mở lại, kể cả tham chiếu chưa sinh kết quả.

**Output HTTP 200:** {sessions:[{id,name,createdAt,status}]} sắp mới trước.

**Path/query:** style_id: string bắt buộc, khuyến nghị shared.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/shared/kit-sessions
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "sessions": [
    {
      "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
      "name": "Xeko",
      "createdAt": "2026-12-16T03:00:00+00:00",
      "status": "uploaded"
    }
  ]
}
```

**Trạng thái/lỗi:** 404: style sai; 503: lỗi đọc/lưu.

**Tích hợp:** Không phải cùng tập kết quả với kits?origin=ai. Không poll toàn thư viện thay cho GET chi tiết khi chỉ theo dõi một nhân vật.

### `GET /api/styles/{style_id}/characters`

**Nhóm:** Frontend. **Khi gọi:** Gợi ý @tên trong ô nội dung tạo/sửa video.

**Output HTTP 200:** {characters:[{id,name}]}: tên để người dùng chọn, id để đối chiếu.

**Path/query:** style_id: string bắt buộc; dùng shared.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/shared/characters
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{"characters": [{"id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee", "name": "Xeko"}]}
```

**Trạng thái/lỗi:** 404: style sai; 503: đọc/dựng lại catalog lỗi.

**Tích hợp:** Tên có dấu/gạch dưới được xử lý ở thư viện; frontend nên dùng đúng name trả về, không tự suy tên từ folder.

### `GET /api/styles/{style_id}/kits/{kit_id}`

**Nhóm:** Frontend. **Khi gọi:** Mở chat nhân vật hoặc poll lượt tạo tư thế/chuyển động.

**Output HTTP 200:** KitDetail, ý nghĩa đầy đủ ở mục 3.3.

**Path/query:** style_id: string; kit_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "kit": {
    "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    "styleId": "shared",
    "origin": "reference",
    "name": "Xeko",
    "filename": "Xeko.png",
    "folder": "xeko",
    "format": "png",
    "size": 70,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
  },
  "reference": {
    "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    "styleId": "shared",
    "origin": "reference",
    "name": "Xeko",
    "filename": "Xeko.png",
    "folder": "xeko",
    "format": "png",
    "size": 70,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
  },
  "status": "uploaded",
  "error": null,
  "events": [],
  "chat": [],
  "presets": [],
  "animations": [],
  "canChat": true,
  "canResume": false,
  "configUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/character_presets.json"
}
```

**Trạng thái/lỗi:** 404: style/kit không có; 422/503: lỗi kiểm tra hoặc đọc/lưu thư viện.

**Tích hợp:** Poll khi status queued/running; dừng ở trạng thái khác. canResume chỉ đúng với lượt chat failed/interrupted. canChat=true không có nghĩa kit đang rảnh.

### `POST /api/styles/{style_id}/kits/{kit_id}/chat`

**Nhóm:** Frontend. **Khi gọi:** Gửi yêu cầu tạo/chỉnh tư thế hoặc chuyển động từ ảnh nguồn hay preset.

**Output HTTP 202:** KitDetail với lượt chat mới; kết quả sau có PNG/GIF, review và preset/animation.

**Path/query:** style_id: string; kit_id: hex32, bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `text` | string | Có | Nội dung chat tối đa 4000 ký tự. KitChat bắt buộc có chữ; phase/style cho phép chỉ gửi ảnh. 1–4000 ký tự. |
| `basePresetId` | string / null | Không | Mã tư thế dùng làm tham chiếu; lấy từ presets[].id hoặc output.presetId. Bỏ/null để dùng ảnh nguồn. |

**Ví dụ request:**

```http
POST /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/chat
Content-Type: application/json
```

```json
{"text": "Cho Xeko vẫy tay.", "basePresetId": null}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "kit": {
    "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    "styleId": "shared",
    "origin": "reference",
    "name": "Xeko",
    "filename": "Xeko.png",
    "folder": "xeko",
    "format": "png",
    "size": 70,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
  },
  "reference": {
    "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    "styleId": "shared",
    "origin": "reference",
    "name": "Xeko",
    "filename": "Xeko.png",
    "folder": "xeko",
    "format": "png",
    "size": 70,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
  },
  "status": "queued",
  "error": null,
  "events": [],
  "chat": [
    {
      "id": "user-33333333333333333333333333333333",
      "role": "user",
      "text": "Cho Xeko vẫy tay.",
      "createdAt": "2026-12-16T03:00:00+00:00"
    },
    {
      "id": "assistant-33333333333333333333333333333333",
      "role": "assistant",
      "text": "Đang chờ xử lý…",
      "status": "queued",
      "turnId": "33333333333333333333333333333333",
      "createdAt": "2026-12-16T03:00:00+00:00"
    }
  ],
  "presets": [],
  "animations": [],
  "canChat": true,
  "canResume": false,
  "configUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/character_presets.json"
}
```

**Trạng thái/lỗi:** 404: kit/style không có; 409: đang xử lý hoặc ảnh không hỗ trợ chat; 422: text rỗng/quá dài, preset không tồn tại hoặc gửi trường ngoài schema; 503: đang dừng/ghi lỗi.

**Tích hợp:** basePresetId là presetId, không phải outputId hay kitId. Bỏ/null để dùng nguồn. Một lượt có thể chỉ trả lời mà không tạo ảnh. Không có requestId từ client trong API này: mất kết nối sau POST thì GET kiểm tra chat trước khi gửi lại, tránh tạo trùng lượt. Hàng đợi xử lý tuần tự, đóng trang không hủy.

### `POST /api/styles/{style_id}/kits/{kit_id}/resume`

**Nhóm:** Frontend. **Khi gọi:** Nút Chạy tiếp khi lượt chat failed/interrupted.

**Output HTTP 202:** KitDetail sau khi xếp hàng lại cùng lượt đã lưu.

**Path/query:** style_id: string; kit_id: hex32, bắt buộc.

**Body:** không có; có thể gửi `{}`.

**Ví dụ request:**

```http
POST /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/resume
```

```json
{}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "kit": {
    "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    "styleId": "shared",
    "origin": "reference",
    "name": "Xeko",
    "filename": "Xeko.png",
    "folder": "xeko",
    "format": "png",
    "size": 70,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
  },
  "reference": {
    "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    "styleId": "shared",
    "origin": "reference",
    "name": "Xeko",
    "filename": "Xeko.png",
    "folder": "xeko",
    "format": "png",
    "size": 70,
    "createdAt": "2026-12-16T03:00:00+00:00",
    "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
  },
  "status": "queued",
  "error": null,
  "events": [],
  "chat": [
    {
      "id": "user-33333333333333333333333333333333",
      "role": "user",
      "text": "Cho Xeko vẫy tay.",
      "createdAt": "2026-12-16T03:00:00+00:00"
    },
    {
      "id": "assistant-33333333333333333333333333333333",
      "role": "assistant",
      "text": "Đang chờ xử lý…",
      "status": "queued",
      "turnId": "33333333333333333333333333333333",
      "createdAt": "2026-12-16T03:00:00+00:00"
    }
  ],
  "presets": [],
  "animations": [],
  "canChat": true,
  "canResume": false,
  "configUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/character_presets.json"
}
```

**Trạng thái/lỗi:** 404: kit mất; 409: đang bận, không phải lượt chat hoặc status không failed/interrupted; 503: đang dừng/lưu lỗi.

**Tích hợp:** Giữ nguyên turn ID và cache; không dùng resume cho needs_revision. Với needs_revision, gửi mô tả sửa tiếp qua chat.

### `POST /api/styles/{style_id}/kits/{kit_id}/name`

**Nhóm:** Frontend. **Khi gọi:** Đổi tên nhân vật, áp dụng cho mọi phong cách.

**Output HTTP 200:** KitImage cập nhật name; đồng bộ tên config và catalog.

**Path/query:** style_id: string; kit_id: hex32, bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `name` | string | Có | Tên hiển thị. KitName/SaveRequest: 1–80 ký tự và không chỉ có khoảng trắng; NameRequest: tối đa 80, cho phép rỗng. |

**Ví dụ request:**

```http
POST /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/name
Content-Type: application/json
```

```json
{"name": "Xeko mới"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "styleId": "shared",
  "origin": "reference",
  "name": "Xeko mới",
  "filename": "Xeko.png",
  "folder": "xeko",
  "format": "png",
  "size": 70,
  "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png"
}
```

**Trạng thái/lỗi:** 404: kit/style không có; 409: kit đang xử lý; 422: tên rỗng/quá 80 ký tự; 503: ghi lỗi.

**Tích hợp:** Tên thư mục folder không đổi; các URL dùng id không đổi. Gợi ý @tên nên tải lại sau đổi tên.

### `POST /api/styles/{style_id}/kits/{kit_id}/delete`

**Nhóm:** Frontend. **Khi gọi:** Xóa toàn bộ nhân vật khỏi thư viện và workspace xử lý.

**Output HTTP 200:** {id}: mã nhân vật đã xóa.

**Path/query:** style_id: string; kit_id: hex32, bắt buộc.

**Body:** không có; có thể gửi `{}`.

**Ví dụ request:**

```http
POST /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/delete
```

```json
{}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{"id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"}
```

**Trạng thái/lỗi:** 404: không còn kit/style sai; 409: đang xử lý; 503: không xóa được file.

**Tích hợp:** Xóa ảnh nguồn, kết quả và lịch sử chat liên quan. Không đồng nghĩa xóa các bản sao đã chép vào preview/video cũ. Không có API xóa riêng lịch sử chat.

### `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/name`

**Nhóm:** Frontend. **Khi gọi:** Đổi tên một thẻ kết quả PNG/GIF hoặc thẻ ảnh gốc.

**Output HTTP 200:** Output card cập nhật name, không đổi tên toàn bộ nhân vật.

**Path/query:** style_id: string; kit_id: hex32; output_id: lấy từ outputs[].outputId (kể cả original); bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `name` | string | Có | Tên hiển thị. KitName/SaveRequest: 1–80 ký tự và không chỉ có khoảng trắng; NameRequest: tối đa 80, cho phép rỗng. |

**Ví dụ request:**

```http
POST /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/outputs/55555555555555555555555555555555/name
Content-Type: application/json
```

```json
{"name": "Xeko chào"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "styleId": "shared",
  "origin": "ai",
  "name": "Xeko chào",
  "filename": "pose.png",
  "folder": "xeko",
  "format": "png",
  "size": 70,
  "imageUrl": "/api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/previews/pose.png",
  "outputId": "55555555555555555555555555555555",
  "presetId": "custom_55555555555555555555555555555555",
  "preview": "previews/pose.png"
}
```

**Trạng thái/lỗi:** 404: kit/thẻ không có; 409: kit đang chạy; 422: tên không hợp lệ; 503: ghi lỗi.

### `POST /api/styles/{style_id}/kits/{kit_id}/outputs/{output_id}/delete`

**Nhóm:** Frontend. **Khi gọi:** Gỡ một kết quả khỏi thư viện dùng chung.

**Output HTTP 200:** {id,outputId}: nhân vật và thẻ đã gỡ.

**Path/query:** style_id: string; kit_id: hex32; output_id: lấy từ outputs[].outputId; bắt buộc.

**Body:** không có; có thể gửi `{}`.

**Ví dụ request:**

```http
POST /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/outputs/55555555555555555555555555555555/delete
```

```json
{}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{"id": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee", "outputId": "55555555555555555555555555555555"}
```

**Trạng thái/lỗi:** 404: kit/thẻ không có; 409: kit đang chạy; 503: ghi/xóa publication lỗi.

**Tích hợp:** Ẩn/gỡ khỏi cấu hình và file public; dữ liệu xử lý riêng, ảnh nguồn tham chiếu và lịch sử chat vẫn được giữ. URL ảnh trong lịch sử vẫn có thể đọc để chat tiếp. Xóa original chỉ gỡ thẻ/ảnh gốc public, không xóa nguồn xử lý. Không có API unhide. Khi gỡ hết thẻ, nhân vật có thể biến mất khỏi characters nhưng phiên chat vẫn còn.

### `GET /api/styles/{style_id}/kits/{kit_id}/image`

**Nhóm:** Tài nguyên. **Khi gọi:** Hiển thị ảnh đại diện qua imageUrl nếu backend trả route này.

**Output HTTP 200:** PNG/JPEG/WEBP/SVG/GIF theo format; SVG bị giới hạn CSP.

**Path/query:** style_id: string; kit_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/image
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: no-store
X-Content-Type-Options: nosniff

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy ảnh bộ kit."}
```

**Trạng thái/lỗi:** 404: kit/ảnh không có hoặc format không hỗ trợ; 503: đọc lỗi.

**Tích hợp:** Ảnh đại diện có thể là kết quả mới nhất. Dùng reference.imageUrl nếu cần giữ ảnh nguồn trong chat.

### `GET /api/styles/{style_id}/kits/{kit_id}/files/{relative:path}`

**Nhóm:** Tài nguyên. **Khi gọi:** Tải ảnh nguồn, kết quả hoặc config theo URL backend trả.

**Output HTTP 200:** File được phép; JSON khi relative là character_presets.json/report.json/animation.json, PNG/GIF khi là ảnh.

**Path/query:** style_id: string; kit_id: hex32; relative: đường dẫn tương đối trong kit, có thư mục con; bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/shared/kits/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee/files/source.png
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: no-store
X-Content-Type-Options: nosniff

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy ảnh bộ kit."}
```

**Trạng thái/lỗi:** 404: path ngoài danh sách cho phép, file không có/chưa công bố; 503: đọc lỗi.

**Tích hợp:** Cho phép source.png/master.png/character_presets.json/report.json và một số previews/*.png, previews/animations/<hex32>/{sprites.png,contact_sheet.png,animation.json,animation.gif}. Chỉ preview công bố hoặc được tham chiếu trong chat mới đọc được. Không phục vụ prompt/cache/_internal. JSON config là dữ liệu file, không có wrapper API.

Ví dụ JSON tối thiểu của file `character_presets.json` sau đăng ký ảnh nguồn (không có tư thế sinh thêm):

```json
{
  "version": 1,
  "character": {"id": "kit-eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee", "name": "Xeko", "description": ""},
  "presets": {},
  "animations": {}
}
```

## 8. Tạo và sửa phong cách

### `GET /api/style-config`

**Nhóm:** Frontend. **Khi gọi:** Khởi tạo lựa chọn phong cách; tải lại sau khi save style hoặc cập nhật Skill.

**Output HTTP 200:** StyleConfig gồm version, default_category/default_style, categories và styles (mục 3.4).

**Body:** không có.

**Ví dụ request:**

```http
GET /api/style-config
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "version": 1,
  "default_category": "all_styles",
  "default_style": "character-cartoon",
  "categories": [
    {
      "id": "all_styles",
      "label": "Tất cả",
      "allowed_styles": ["character-cartoon", "art-svg", "data-visualization", "nguoi-que"]
    },
    {
      "id": "education_entertainment",
      "label": "Giáo dục & giải trí",
      "allowed_styles": ["character-cartoon", "art-svg", "data-visualization"]
    }
  ],
  "styles": [
    {
      "id": "character-cartoon",
      "name": "Character Cartoon",
      "description": "Hoạt hình 2D, màu sắc tươi sáng",
      "preview_path": "skills/styles/character-cartoon/preview_cartoon.png",
      "skill_path": "skills/styles/character-cartoon/SKILL.md",
      "style_path": "skills/styles/character-cartoon/style.json",
      "render_engine": "motion-canvas"
    },
    {
      "id": "art-svg",
      "name": "Art Line",
      "description": "Line art nét mảnh trên nền giấy",
      "asset_mode": "mixed",
      "preview_path": "skills/styles/art-svg/preview_svg.png",
      "skill_path": "skills/styles/art-svg/SKILL.md",
      "style_path": "skills/styles/art-svg/style.json",
      "render_engine": "motion-canvas"
    },
    {
      "id": "data-visualization",
      "name": "Data Visualization",
      "description": "Biểu đồ động cao cấp với minh họa phù hợp nội dung",
      "asset_mode": "mixed",
      "render_engine": "motion-canvas",
      "preview_path": "skills/styles/data-visualization/preview_data.png",
      "skill_path": "skills/styles/data-visualization/SKILL.md",
      "style_path": "skills/styles/data-visualization/style.json"
    },
    {
      "id": "nguoi-que",
      "name": "Người que",
      "description": "Phong cách minh họa hoạt hình người que với nhân vật, động vật và đồ vật được vẽ bằng nét mực đậm, biểu cảm phóng đại, màu sắc tươi ấm và bố cục kể chuyện trực quan.",
      "asset_mode": "mixed",
      "render_engine": "motion-canvas",
      "skill_path": "skills/styles/nguoi-que/SKILL.md",
      "style_path": "skills/styles/nguoi-que/style.json",
      "preview_path": "skills/styles/nguoi-que/preview_style.png",
      "user_created": true,
      "revision": 1,
      "publication": "a9041a5156384e3a9ae67d5d90832914",
      "saved_draft_id": "42a7a7b00608437ebb8850add94fe291",
      "saved_draft_revision": 1
    }
  ]
}
```

**Trạng thái/lỗi:** 422: cấu hình không hợp lệ; 503: không đọc được file catalog.

**Tích hợp:** Ví dụ là catalog đọc từ source tại thời điểm viết, có thể thay đổi do người dùng thêm style. Luôn lấy ID động từ response; art-svg là ID tương thích của Art Line, engine hiện là Motion Canvas.

### `GET /api/styles/{style_id}/preview`

**Nhóm:** Tài nguyên. **Khi gọi:** Ảnh trên thẻ chọn phong cách.

**Output HTTP 200:** Ảnh mẫu PNG của style.

**Path/query:** style_id: mã trong catalog, bắt buộc. Query revision có thể thêm để tránh cache nhưng backend không dùng để chọn phiên bản cũ.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/styles/character-cartoon/preview
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: no-store

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy ảnh phong cách."}
```

**Trạng thái/lỗi:** 404: style không tồn tại hoặc ảnh/path không hợp lệ.

**Tích hợp:** Không gọi preview_path như URL public; dùng route này.

### `POST /api/style-drafts`

**Nhóm:** Frontend. **Khi gọi:** Mở chat tạo phong cách mới hoặc sửa style do người dùng tạo.

**Output HTTP 201:** StyleDraft: id/revision để chat, design và preview có thể null.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `categoryId` | string | Có | Mã nhóm chủ đề lấy từ style-config. |
| `sourceStyleId` | string / null | Không | Chỉ gửi khi mở lại phong cách do người dùng tạo (user_created=true) để chỉnh. |
| `fresh` | boolean | Không | true: tạo bản nháp khác; false: có thể lấy lại bản nháp phù hợp đã có. Mặc định: `false`. |

**Ví dụ request:**

```http
POST /api/style-drafts
Content-Type: application/json
```

```json
{"projectId": "demo", "categoryId": "all_styles", "sourceStyleId": null, "fresh": false}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "ffffffffffffffffffffffffffffffff",
  "projectId": "demo",
  "categoryId": "all_styles",
  "sourceStyleId": null,
  "baseStyleRevision": null,
  "revision": 0,
  "status": "idle",
  "stage": "idle",
  "error": null,
  "messages": [
    {
      "role": "assistant",
      "text": "Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo.",
      "images": []
    }
  ],
  "design": null,
  "preview": null,
  "displayName": ""
}
```

**Trạng thái/lỗi:** 409: draft phù hợp đang chạy khi yêu cầu mở bản khác; 422: category không có hoặc sourceStyleId không phải user_created; 404: file nguồn đã mất; 503: đọc/ghi lỗi.

**Tích hợp:** HTTP 201 cũng có thể trả draft đã có. fresh=false tìm bản nháp phù hợp theo project/source; fresh=true tạo phiên mới và archive bản trước. Không có GET danh sách draft; frontend lưu id hoặc mở lại bằng POST này.

### `GET /api/style-drafts/{draft_id}`

**Nhóm:** Frontend. **Khi gọi:** Poll tạo ảnh mẫu hoặc khôi phục hội thoại phong cách.

**Output HTTP 200:** StyleDraft với design, messages và preview của phiên đã kiểm tra.

**Path/query:** draft_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/style-drafts/ffffffffffffffffffffffffffffffff
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "ffffffffffffffffffffffffffffffff",
  "projectId": "demo",
  "categoryId": "all_styles",
  "sourceStyleId": null,
  "baseStyleRevision": null,
  "revision": 1,
  "status": "succeeded",
  "stage": "completed",
  "error": null,
  "messages": [
    {
      "role": "assistant",
      "text": "Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo.",
      "images": []
    },
    {"role": "user", "text": "Tạo phong cách nét mực tím, nền sáng.", "images": []},
    {"role": "assistant", "text": "Đã tạo ảnh mẫu phong cách.", "images": []}
  ],
  "design": {
    "name": "Nét tím",
    "description": "Nét mực tím trên nền sáng.",
    "asset_mode": "mixed",
    "reason": "Nét mực và bảng màu dùng chung cho các cảnh.",
    "background": "#ffffff",
    "palette": [{"name": "Mực", "hex": "#8065cb"}],
    "traits": {"Nét vẽ": "Mảnh"},
    "visual": {"outline": "thin violet lines"},
    "composition": {"readability": "high"},
    "animation": {"motion": "gentle finite motion"},
    "positive": ["thin lines"],
    "negative": ["watermark"],
    "sample_scene": "Một cây nhỏ dưới đám mây.",
    "assistant_message": "Đã tạo ảnh mẫu phong cách."
  },
  "preview": {
    "revision": 1,
    "imageUrl": "/api/style-drafts/ffffffffffffffffffffffffffffffff/versions/1/preview_style.png"
  },
  "displayName": "Nét tím"
}
```

**Trạng thái/lỗi:** 404: ID sai/draft mất; 422/503: dữ liệu đọc/ghi không hợp lệ/lỗi.

**Tích hợp:** Poll khi queued/running; dừng ở idle/succeeded/failed. Khi failed có thể vẫn giữ preview revision cũ; không coi ảnh cũ là ảnh của lượt mới.

### `POST /api/style-drafts/{draft_id}/messages`

**Nhóm:** Frontend. **Khi gọi:** Gửi mô tả/ảnh tham khảo để tạo hoặc sửa thiết kế phong cách.

**Output HTTP 202:** StyleDraft tăng revision và xếp hàng; GET draft để nhận design/ảnh mẫu khi xong.

**Path/query:** draft_id: hex32, bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `text` | string | Không | Nội dung chat tối đa 4000 ký tự. KitChat bắt buộc có chữ; phase/style cho phép chỉ gửi ảnh. Mặc định: `""`. |
| `images` | array (ReferenceUpload) | Không | Danh sách ảnh. Cấu trúc phần tử được giải thích ngay dưới bảng hoặc trong phần dữ liệu chung. Tối đa 5 ảnh mỗi lượt. |

**Ví dụ request:**

```http
POST /api/style-drafts/ffffffffffffffffffffffffffffffff/messages
Content-Type: application/json
```

```json
{"revision": 0, "text": "Tạo phong cách nét mực tím, nền sáng.", "images": []}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "ffffffffffffffffffffffffffffffff",
  "projectId": "demo",
  "categoryId": "all_styles",
  "sourceStyleId": null,
  "baseStyleRevision": null,
  "revision": 1,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "messages": [
    {
      "role": "assistant",
      "text": "Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo.",
      "images": []
    },
    {"role": "user", "text": "Tạo phong cách nét mực tím, nền sáng.", "images": []}
  ],
  "design": null,
  "preview": null,
  "displayName": "",
  "saved": null
}
```

**Trạng thái/lỗi:** 404: draft không có; 409: đang bận/revision cũ; 422: không có text lẫn ảnh, ảnh sai/quá giới hạn; 503: ghi lỗi.

**Tích hợp:** images là ReferenceUpload. Không upload qua /api/images cho chat style. Tối đa 5 ảnh tổng cả draft; không có API xóa riêng ảnh reference. POST không có requestId, mất phản hồi phải GET kiểm tra revision/messages trước khi gửi lại.

### `POST /api/style-drafts/{draft_id}/regenerate`

**Nhóm:** Frontend. **Khi gọi:** Nút Tạo lại ảnh mẫu, giữ định hướng thiết kế.

**Output HTTP 202:** StyleDraft mới tăng revision và queued; có thể còn preview cũ trong lúc chờ.

**Path/query:** draft_id: hex32 bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |

**Ví dụ request:**

```http
POST /api/style-drafts/ffffffffffffffffffffffffffffffff/regenerate
Content-Type: application/json
```

```json
{"revision": 1}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "ffffffffffffffffffffffffffffffff",
  "projectId": "demo",
  "categoryId": "all_styles",
  "sourceStyleId": null,
  "baseStyleRevision": null,
  "revision": 2,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "messages": [
    {
      "role": "assistant",
      "text": "Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo.",
      "images": []
    },
    {"role": "user", "text": "Tạo phong cách nét mực tím, nền sáng.", "images": []},
    {"role": "assistant", "text": "Đã tạo ảnh mẫu phong cách.", "images": []}
  ],
  "design": {
    "name": "Nét tím",
    "description": "Nét mực tím trên nền sáng.",
    "asset_mode": "mixed",
    "reason": "Nét mực và bảng màu dùng chung cho các cảnh.",
    "background": "#ffffff",
    "palette": [{"name": "Mực", "hex": "#8065cb"}],
    "traits": {"Nét vẽ": "Mảnh"},
    "visual": {"outline": "thin violet lines"},
    "composition": {"readability": "high"},
    "animation": {"motion": "gentle finite motion"},
    "positive": ["thin lines"],
    "negative": ["watermark"],
    "sample_scene": "Một cây nhỏ dưới đám mây.",
    "assistant_message": "Đã tạo ảnh mẫu phong cách."
  },
  "preview": {
    "revision": 1,
    "imageUrl": "/api/style-drafts/ffffffffffffffffffffffffffffffff/versions/1/preview_style.png"
  },
  "displayName": "Nét tím",
  "saved": null
}
```

**Trạng thái/lỗi:** 404: draft mất; 409: bận/revision cũ; 422: chưa có design; 503: ghi lỗi.

**Tích hợp:** Chỉ dùng khi đã có design. Tiếp tục poll GET draft; ảnh mới sẽ có URL versions/<revision mới>.

### `POST /api/style-drafts/{draft_id}/name`

**Nhóm:** Frontend. **Khi gọi:** Đổi tên hiển thị của draft trước khi lưu.

**Output HTTP 200:** StyleDraft với displayName cập nhật; thao tác này không tự tăng revision.

**Path/query:** draft_id: hex32 bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `name` | string | Có | Tên hiển thị. KitName/SaveRequest: 1–80 ký tự và không chỉ có khoảng trắng; NameRequest: tối đa 80, cho phép rỗng. |

**Ví dụ request:**

```http
POST /api/style-drafts/ffffffffffffffffffffffffffffffff/name
Content-Type: application/json
```

```json
{"revision": 1, "name": "Nét tím"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "ffffffffffffffffffffffffffffffff",
  "projectId": "demo",
  "categoryId": "all_styles",
  "sourceStyleId": null,
  "baseStyleRevision": null,
  "revision": 1,
  "status": "succeeded",
  "stage": "completed",
  "error": null,
  "messages": [
    {
      "role": "assistant",
      "text": "Xin chào! Bạn muốn tạo phong cách đồ họa như thế nào? Hãy mô tả ý tưởng hoặc gửi cho tôi một hình ảnh tham khảo.",
      "images": []
    },
    {"role": "user", "text": "Tạo phong cách nét mực tím, nền sáng.", "images": []},
    {"role": "assistant", "text": "Đã tạo ảnh mẫu phong cách.", "images": []}
  ],
  "design": {
    "name": "Nét tím",
    "description": "Nét mực tím trên nền sáng.",
    "asset_mode": "mixed",
    "reason": "Nét mực và bảng màu dùng chung cho các cảnh.",
    "background": "#ffffff",
    "palette": [{"name": "Mực", "hex": "#8065cb"}],
    "traits": {"Nét vẽ": "Mảnh"},
    "visual": {"outline": "thin violet lines"},
    "composition": {"readability": "high"},
    "animation": {"motion": "gentle finite motion"},
    "positive": ["thin lines"],
    "negative": ["watermark"],
    "sample_scene": "Một cây nhỏ dưới đám mây.",
    "assistant_message": "Đã tạo ảnh mẫu phong cách."
  },
  "preview": {
    "revision": 1,
    "imageUrl": "/api/style-drafts/ffffffffffffffffffffffffffffffff/versions/1/preview_style.png"
  },
  "displayName": "Nét tím"
}
```

**Trạng thái/lỗi:** 404: draft mất; 409: bận/revision khác; 422: kiểu/tên quá dài; 503: ghi lỗi.

**Tích hợp:** NameRequest cho phép chuỗi rỗng (khác tên lưu chính thức). Để lưu vào catalog vẫn gọi /save với name.

### `POST /api/style-drafts/{draft_id}/save`

**Nhóm:** Frontend. **Khi gọi:** Lưu style thành lựa chọn dùng được khi tạo video.

**Output HTTP 200:** {style: StyleEntry, config: StyleConfig}; config là catalog mới.

**Path/query:** draft_id: hex32, bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `baseStyleRevision` | integer / null | Không | Phiên bản phong cách gốc; gửi đúng draft.baseStyleRevision, null cho phong cách mới. |
| `name` | string | Có | Tên hiển thị. KitName/SaveRequest: 1–80 ký tự và không chỉ có khoảng trắng; NameRequest: tối đa 80, cho phép rỗng. |

**Ví dụ request:**

```http
POST /api/style-drafts/ffffffffffffffffffffffffffffffff/save
Content-Type: application/json
```

```json
{"revision": 1, "baseStyleRevision": null, "name": "Nét tím"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "style": {
    "id": "net-tim",
    "name": "Nét tím",
    "description": "Nét mực tím trên nền sáng.",
    "asset_mode": "mixed",
    "render_engine": "motion-canvas",
    "skill_path": "skills/styles/net-tim/SKILL.md",
    "style_path": "skills/styles/net-tim/style.json",
    "preview_path": "skills/styles/net-tim/preview_style.png",
    "user_created": true,
    "revision": 1,
    "publication": "33333333333333333333333333333333",
    "saved_draft_id": "ffffffffffffffffffffffffffffffff",
    "saved_draft_revision": 1
  },
  "config": {
    "version": 1,
    "default_category": "all_styles",
    "default_style": "character-cartoon",
    "categories": [
      {
        "id": "all_styles",
        "label": "Tất cả",
        "allowed_styles": ["character-cartoon", "art-svg", "data-visualization", "nguoi-que", "net-tim"]
      },
      {
        "id": "education_entertainment",
        "label": "Giáo dục & giải trí",
        "allowed_styles": ["character-cartoon", "art-svg", "data-visualization"]
      }
    ],
    "styles": [
      {"id": "character-cartoon", "name": "Character Cartoon"},
      {"id": "art-svg", "name": "Art Line"},
      {"id": "data-visualization", "name": "Data Visualization"},
      {"id": "nguoi-que", "name": "Người que", "revision": 1, "user_created": true},
      {"id": "net-tim", "name": "Nét tím", "revision": 1, "user_created": true}
    ]
  }
}
```

**Trạng thái/lỗi:** 404: nguồn/file mất; 409: chưa succeeded/preview không cùng revision, category/style đã đổi hoặc baseStyleRevision không khớp; 422: tên/ảnh mẫu/đường dẫn không hợp lệ; 503: ghi lỗi.

**Tích hợp:** Ví dụ tạo style mới net-tim; server tự chọn ID và tránh trùng, frontend luôn lấy style.id. Sửa style có sẵn phải gửi draft.baseStyleRevision. Retry đúng draft/revision/name đã lưu có thể trả style cũ, không tạo trùng. Sau save thay catalog bằng response.config hoặc GET style-config lại.

### `GET /api/style-drafts/{draft_id}/references/{image_id}.png`

**Nhóm:** Tài nguyên. **Khi gọi:** Hiển thị ảnh reference đã lưu trong messages[].images.

**Output HTTP 200:** PNG ảnh tham khảo đã chuẩn hóa.

**Path/query:** draft_id và image_id: hex32 bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/style-drafts/ffffffffffffffffffffffffffffffff/references/44444444444444444444444444444444.png
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: no-store

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy ảnh tham khảo."}
```

**Trạng thái/lỗi:** 404: ID sai hoặc ảnh không có.

**Tích hợp:** Ghép URL bằng đúng image.id và draft.id; đây là ID riêng, không phải imageId của upload dự án.

### `GET /api/style-drafts/{draft_id}/versions/{revision}/{filename:path}`

**Nhóm:** Tài nguyên. **Khi gọi:** Xem ảnh mẫu bằng draft.preview.imageUrl.

**Output HTTP 200:** PNG ảnh mẫu đã có design.json đi kèm.

**Path/query:** draft_id: hex32; revision: integer >=1; filename chỉ cho preview_style.png; bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/style-drafts/ffffffffffffffffffffffffffffffff/versions/1/preview_style.png
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: no-store

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Preview phong cách chưa sẵn sàng."}
```

**Trạng thái/lỗi:** 404: phiên bản chưa hoàn thành/file không hợp lệ; 422: revision không phải integer.

**Tích hợp:** Không dùng route để đọc source/prompt. URL trả về đã có revision, thuận tiện thay ảnh sau lượt tạo mới.

## 9. Sửa phase

Sửa phần nhìn của một phase, giữ lời đọc/audio/thời lượng/ID và thứ tự phase. Câu hỏi giải thích có thể chỉ thêm tin nhắn, không tạo snapshot mới. Gửi ảnh trực tiếp trong messages, không dùng /api/images.

### `POST /api/phase-edits`

**Nhóm:** Frontend. **Khi gọi:** Mở khung Sửa phase sau khi đã xuất MP4 thành công lần đầu.

**Output HTTP 200:** PhaseSession: id, revision, threads, snapshot hiện tại và trạng thái (mục 3.5).

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `snapshotId` | string | Có | Mã preview đã hoàn tất; lấy từ preview.id. Không phải mã video hoặc mã tác vụ xuất. |

**Ví dụ request:**

```http
POST /api/phase-edits
Content-Type: application/json
```

```json
{"projectId": "demo", "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "11111111111111111111111111111111",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshot": {
    "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "revision": "9999999999999999999999999999999999999999999999999999999999999999",
    "complete": true,
    "phases": [
      {
        "id": "1",
        "name": "Mây chuyển động",
        "duration": 7.25,
        "url": "/api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/phase_1.html"
      }
    ]
  },
  "revision": 0,
  "status": "idle",
  "stage": "idle",
  "error": null,
  "threads": {"1": {"messages": [], "history": []}},
  "operation": null
}
```

**Trạng thái/lỗi:** 404: snapshot nguồn mất; 409: khác dự án, chưa có lần xuất succeeded hoặc thiếu source/asset hợp lệ để sửa; 422: input sai; 503: lỗi đọc/ghi.

**Tích hợp:** Nếu snapshot nằm trong phiên đã có thì trả lại phiên đó; chỉ kiểm tra lần xuất thành công khi mở phiên mới. Chọn phase bằng snapshot.phases[].id và đọc thread theo mã này.

### `GET /api/phase-edits/{session_id}`

**Nhóm:** Frontend. **Khi gọi:** Poll sửa phase và tải hội thoại đầy đủ.

**Output HTTP 200:** PhaseSession; threads[phase_id].messages để vẽ chat, snapshot là preview đã chấp nhận gần nhất.

**Path/query:** session_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/phase-edits/11111111111111111111111111111111
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "11111111111111111111111111111111",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshot": {
    "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "revision": "9999999999999999999999999999999999999999999999999999999999999999",
    "complete": true,
    "phases": [
      {
        "id": "1",
        "name": "Mây chuyển động",
        "duration": 7.25,
        "url": "/api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/phase_1.html"
      }
    ]
  },
  "revision": 0,
  "status": "idle",
  "stage": "idle",
  "error": null,
  "threads": {"1": {"messages": [], "history": []}},
  "operation": null
}
```

**Trạng thái/lỗi:** 404: phiên không có/ID sai; 422/503: dữ liệu hoặc đọc/ghi lỗi.

**Tích hợp:** Poll queued/running. Dừng lượt ở succeeded/failed, lấy lại revision cho lần gửi tiếp. /state.phaseEdit chỉ là tóm tắt, không thay GET này khi đang mở chat.

### `POST /api/phase-edits/{session_id}/phases/{phase_id}/messages`

**Nhóm:** Frontend. **Khi gọi:** Gửi yêu cầu chỉnh bố cục/chữ/nhân vật/chuyển động hoặc hỏi giải thích.

**Output HTTP 202:** PhaseSession tăng revision, operation mới queued; preview cũ vẫn giữ cho đến khi kết quả mới được chấp nhận.

**Path/query:** session_id: hex32; phase_id: string lấy từ snapshot.phases[].id; bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `requestId` | string | Có | Mã yêu cầu 32 ký tự hex thường; giữ nguyên ID và payload khi retry do mất kết nối. |
| `text` | string | Không | Nội dung chat tối đa 4000 ký tự. KitChat bắt buộc có chữ; phase/style cho phép chỉ gửi ảnh. Mặc định: `""`. |
| `images` | array (EditImage) | Không | Danh sách ảnh. Cấu trúc phần tử được giải thích ngay dưới bảng hoặc trong phần dữ liệu chung. Tối đa 5 ảnh mỗi lượt. |
| `time` | number | Không | Thời điểm đang xem trong phase, đơn vị giây; từ 0 đến duration của phase. Mặc định: `0`. |

**Ví dụ request:**

```http
POST /api/phase-edits/11111111111111111111111111111111/phases/1/messages
Content-Type: application/json
```

```json
{
  "revision": 0,
  "requestId": "33333333333333333333333333333333",
  "text": "Đưa tiêu đề lên trên.",
  "time": 2,
  "images": []
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "11111111111111111111111111111111",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshot": {
    "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "revision": "9999999999999999999999999999999999999999999999999999999999999999",
    "complete": true,
    "phases": [
      {
        "id": "1",
        "name": "Mây chuyển động",
        "duration": 7.25,
        "url": "/api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/phase_1.html"
      }
    ]
  },
  "revision": 1,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "threads": {
    "1": {
      "messages": [
        {
          "id": "33333333333333333333333333333333",
          "role": "user",
          "text": "Đưa tiêu đề lên trên.",
          "images": [],
          "time": 2
        }
      ],
      "history": []
    }
  },
  "operation": {
    "id": "33333333333333333333333333333333",
    "phaseId": "1",
    "undo": false,
    "baseSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  }
}
```

**Trạng thái/lỗi:** 404: phiên/phase không có; 409: phiên bận/revision cũ/requestId khác payload; 422: rỗng cả text/ảnh, time ngoài phase hoặc ảnh lỗi/quá giới hạn; 503: lỗi tạo/ghi.

**Tích hợp:** time là giây trong phase, không phải toàn video. EditImage.useAs=asset để dùng ảnh trực tiếp, reference để tham khảo. Lấy revision integer của phiên, không dùng snapshot.revision. Retry cùng requestId phải giữ nguyên toàn bộ payload, gồm revision, time và ảnh.

### `POST /api/phase-edits/{session_id}/phases/{phase_id}/undo`

**Nhóm:** Frontend. **Khi gọi:** Hoàn tác lần sửa gần nhất của phase được chọn.

**Output HTTP 202:** PhaseSession với operation.undo=true; backend tạo snapshot mới khi hoàn tất.

**Path/query:** session_id: hex32; phase_id: string; bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `requestId` | string | Có | Mã yêu cầu 32 ký tự hex thường; giữ nguyên ID và payload khi retry do mất kết nối. |

**Ví dụ request:**

```http
POST /api/phase-edits/11111111111111111111111111111111/phases/1/undo
Content-Type: application/json
```

```json
{"revision": 1, "requestId": "66666666666666666666666666666666"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "11111111111111111111111111111111",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshot": {
    "id": "88888888888888888888888888888888",
    "revision": "9999999999999999999999999999999999999999999999999999999999999999",
    "complete": true,
    "phases": [
      {
        "id": "1",
        "name": "Mây chuyển động",
        "duration": 7.25,
        "url": "/api/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/phase_1.html"
      }
    ]
  },
  "revision": 2,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "threads": {
    "1": {
      "messages": [
        {
          "id": "33333333333333333333333333333333",
          "role": "user",
          "text": "Đưa tiêu đề lên trên.",
          "images": [],
          "time": 2
        }
      ],
      "history": ["bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"]
    }
  },
  "operation": {
    "id": "66666666666666666666666666666666",
    "phaseId": "1",
    "undo": true,
    "baseSnapshotId": "88888888888888888888888888888888"
  }
}
```

**Trạng thái/lỗi:** 404: phiên/phase không có; 409: không có history để undo, bận/revision sai/requestId trùng khác nội dung; 422: input sai; 503: ghi lỗi.

**Tích hợp:** Undo riêng phase, giữ các phase khác và MP4 đã xuất. Kiểm tra threads[phase_id].history.length trước khi cho phép bấm; snapshot ID sau undo vẫn có thể là ID mới. Sau sửa/undo muốn MP4 mới phải gọi exports.

### `GET /api/phase-edits/{session_id}/images/{image_id}`

**Nhóm:** Tài nguyên. **Khi gọi:** Hiển thị ảnh đính kèm trong chat sửa phase.

**Output HTTP 200:** File ảnh gốc, MIME theo extension metadata.

**Path/query:** session_id và image_id: hex32 bắt buộc; dùng images[].url.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/phase-edits/11111111111111111111111111111111/images/44444444444444444444444444444444
```

**Ví dụ response tài nguyên:**

```http
HTTP/1.1 200 OK
Content-Type: image/png
Cache-Control: private, max-age=31536000, immutable

<binary PNG>
```

Response thành công là file theo MIME, không có wrapper JSON. Ví dụ lỗi JSON từ route:

```json
{"detail": "Không tìm thấy phiên sửa hoặc tài nguyên."}
```

**Trạng thái/lỗi:** 404: phiên/ảnh không có; 422/503: metadata hoặc đọc lỗi.

**Tích hợp:** private ở Cache-Control là chính sách cache, không phải cơ chế xác thực tài khoản.

## 10. Cải tiến Skill

Phân tích khác biệt sau sửa phase để cập nhật quy tắc phong cách cho các lần tạo video sau. Không sửa video hiện tại. Chỉ hỗ trợ character-cartoon, art-svg và data-visualization dùng Motion Canvas; style tùy chỉnh không tự được hỗ trợ.

### `POST /api/skill-improvements`

**Nhóm:** Frontend. **Khi gọi:** Mở khung Cải tiến Skill từ preview hoàn chỉnh.

**Output HTTP 202:** ImprovementSession, tự xếp hàng phân tích khi tạo mới; có thể trả phiên đang tồn tại.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `projectId` | string | Có | Mã dự án do frontend tạo và giữ ổn định; 1–100 ký tự chữ ASCII, số, `_`, `-`. |
| `snapshotId` | string | Có | Mã preview đã hoàn tất; lấy từ preview.id. Không phải mã video hoặc mã tác vụ xuất. |

**Ví dụ request:**

```http
POST /api/skill-improvements
Content-Type: application/json
```

```json
{"projectId": "demo", "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "22222222222222222222222222222222",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "editSessionId": "11111111111111111111111111111111",
  "styleId": "character-cartoon",
  "styleName": "Character Cartoon",
  "styleRevision": 1,
  "revision": 1,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "messages": [],
  "analysis": null,
  "receipts": [],
  "operation": {"id": "33333333333333333333333333333333", "kind": "analyze", "text": null, "analysisId": null},
  "outdated": false,
  "latestSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}
```

**Trạng thái/lỗi:** 404: snapshot/style file mất; 409: khác project, preview chưa hoàn chỉnh, đang tạo video/graphics hoặc sửa phase; 422: style/renderer không hỗ trợ; 503: đọc/ghi lỗi.

**Tích hợp:** Không có điều kiện riêng bắt buộc MP4 succeeded ở route này; cần snapshot hoàn chỉnh. Thiếu lịch sử sửa có thể trả phân tích items=[] với lời giải thích, không phải lỗi.

### `GET /api/skill-improvements/{session_id}`

**Nhóm:** Frontend. **Khi gọi:** Poll phân tích/chat/cập nhật Skill; kiểm tra phân tích còn mới.

**Output HTTP 200:** ImprovementSession có analysis, messages, outdated, latestSnapshotId, receipts và publication khi đã lưu.

**Path/query:** session_id: hex32, bắt buộc.

**Body:** không có.

**Ví dụ request:**

```http
GET /api/skill-improvements/22222222222222222222222222222222
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "22222222222222222222222222222222",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "editSessionId": "11111111111111111111111111111111",
  "styleId": "character-cartoon",
  "styleName": "Character Cartoon",
  "styleRevision": 1,
  "revision": 1,
  "status": "succeeded",
  "stage": "completed",
  "error": null,
  "messages": [
    {
      "id": "33333333333333333333333333333333",
      "role": "assistant",
      "text": "Phát hiện 1 thay đổi có thể tái sử dụng.",
      "analysisId": "77777777777777777777777777777777"
    }
  ],
  "analysis": {
    "id": "77777777777777777777777777777777",
    "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "editRevision": 1,
    "items": [
      {
        "id": "88888888888888888888888888888888",
        "number": 1,
        "title": "Ưu tiên nền trắng",
        "before": "Nền vàng.",
        "after": "Nền trắng.",
        "phaseIds": ["1"],
        "evidence": ["Source nền đã đổi từ yellow sang white."],
        "rule": "Ưu tiên nền trắng để dễ đọc.",
        "verification": "source",
        "applied": false
      }
    ],
    "warnings": [],
    "createdAt": "2026-12-16T03:00:00+00:00"
  },
  "receipts": [],
  "operation": {"id": "33333333333333333333333333333333", "kind": "analyze", "text": null, "analysisId": null},
  "outdated": false,
  "latestSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}
```

**Trạng thái/lỗi:** 404: phiên không có; 422/503: dữ liệu/lỗi đọc.

**Tích hợp:** Poll queued/running. Khi nghỉ có thể dừng và kiểm tra lại trước lần gửi mới; UI hiện tại kiểm tra chậm khoảng 4 giây để cập nhật outdated. Không nằm trong /state.activeTasks.

### `POST /api/skill-improvements/{session_id}/messages`

**Nhóm:** Frontend. **Khi gọi:** Hỏi về phân tích hoặc yêu cầu cập nhật các mục đã chọn vào Skill.

**Output HTTP 202:** ImprovementSession với yêu cầu queued; sau commit analysis.items[].applied, styleRevision, receipts/publication cập nhật.

**Path/query:** session_id: hex32, bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `requestId` | string | Có | Mã yêu cầu 32 ký tự hex thường; giữ nguyên ID và payload khi retry do mất kết nối. |
| `analysisId` | string / null | Không | Mã analysis hiện tại. Schema cho phép null nhưng gửi messages thực tế phải khớp analysis.id. |
| `text` | string | Có | Nội dung chat tối đa 4000 ký tự. KitChat bắt buộc có chữ; phase/style cho phép chỉ gửi ảnh. |

**Ví dụ request:**

```http
POST /api/skill-improvements/22222222222222222222222222222222/messages
Content-Type: application/json
```

```json
{
  "revision": 1,
  "requestId": "33333333333333333333333333333333",
  "analysisId": "77777777777777777777777777777777",
  "text": "Giải thích các thay đổi vừa phân tích."
}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "22222222222222222222222222222222",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "editSessionId": "11111111111111111111111111111111",
  "styleId": "character-cartoon",
  "styleName": "Character Cartoon",
  "styleRevision": 1,
  "revision": 2,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "messages": [],
  "analysis": {
    "id": "77777777777777777777777777777777",
    "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "editRevision": 1,
    "items": [
      {
        "id": "88888888888888888888888888888888",
        "number": 1,
        "title": "Ưu tiên nền trắng",
        "before": "Nền vàng.",
        "after": "Nền trắng.",
        "phaseIds": ["1"],
        "evidence": ["Source nền đã đổi từ yellow sang white."],
        "rule": "Ưu tiên nền trắng để dễ đọc.",
        "verification": "source",
        "applied": false
      }
    ],
    "warnings": [],
    "createdAt": "2026-12-16T03:00:00+00:00"
  },
  "receipts": [],
  "operation": {
    "id": "33333333333333333333333333333333",
    "kind": "chat",
    "text": "Giải thích các thay đổi vừa phân tích.",
    "analysisId": "77777777777777777777777777777777"
  },
  "outdated": false,
  "latestSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}
```

**Trạng thái/lỗi:** 404: phiên/snapshot/file mất; 409: bận/revision sai, requestId trùng khác payload, analysisId không khớp, phân tích đã cũ; 422: text trống/không hợp lệ; 503: lỗi lưu.

**Tích hợp:** Dù schema cho phép thiếu analysisId, thực tế phải gửi đúng analysis.id và có analysis. Chọn mục bằng text, ví dụ “Cập nhật mục 1 và 2”; không có endpoint apply với itemIds do frontend gửi. Câu hỏi giải thích không ghi Skill. Sau publication mới, refresh style-config. Retry do mất kết nối giữ requestId/payload.

### `POST /api/skill-improvements/{session_id}/reanalyze`

**Nhóm:** Frontend. **Khi gọi:** Nút Phân tích lại khi video hoặc lịch sử sửa đã thay đổi.

**Output HTTP 202:** ImprovementSession tăng revision, tạo lượt phân tích mới; analysis mới sẽ có ID khác.

**Path/query:** session_id: hex32, bắt buộc.

| Trường body | Kiểu | Bắt buộc | Ý nghĩa / mặc định |
| --- | --- | --- | --- |
| `revision` | integer | Có | Số nguyên JSON >= 0, không gửi chuỗi; lấy từ revision của phiên/draft mới nhất. |
| `requestId` | string | Có | Mã yêu cầu 32 ký tự hex thường; giữ nguyên ID và payload khi retry do mất kết nối. |

**Ví dụ request:**

```http
POST /api/skill-improvements/22222222222222222222222222222222/reanalyze
Content-Type: application/json
```

```json
{"revision": 1, "requestId": "66666666666666666666666666666666"}
```

**Ví dụ response JSON (các trường được chọn để minh họa):**

```json
{
  "id": "22222222222222222222222222222222",
  "projectId": "demo",
  "rootSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "snapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "editSessionId": "11111111111111111111111111111111",
  "styleId": "character-cartoon",
  "styleName": "Character Cartoon",
  "styleRevision": 1,
  "revision": 2,
  "status": "queued",
  "stage": "queued",
  "error": null,
  "messages": [],
  "analysis": null,
  "receipts": [],
  "operation": {"id": "66666666666666666666666666666666", "kind": "analyze", "text": null, "analysisId": null},
  "outdated": false,
  "latestSnapshotId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
}
```

**Trạng thái/lỗi:** 404: phiên/snapshot mất; 409: đang bận/revision sai/requestId trùng hoặc snapshot chưa phù hợp; 422: input sai; 503: lỗi đọc/ghi.

**Tích hợp:** Không cần analysisId cho reanalyze. Sau khi xong, bỏ lựa chọn dựa trên analysis cũ, dùng ID mới.

## 11. Thứ tự gọi và theo dõi

### 11.1. Tạo và quản lý dự án

1. GET style-config, dựng nhóm/phong cách và dùng default_category/default_style nếu có trong danh sách.
2. GET projects để khôi phục dự án đã có kết quả trên server.
3. Khi người dùng bấm Tạo dự án, frontend tự sinh projectId, quản lý title/content/bản nháp trong state/local storage hoặc dịch vụ riêng của team. **Không có POST /api/projects**.
4. Khi người dùng tạo script/video hoặc upload ảnh, gửi cùng projectId để liên kết dữ liệu. GET projects chỉ là thư viện khôi phục, không phải nơi lưu toàn bộ bản nháp.
5. Khi mở lại một dự án đã có job, GET projects/{id}/state. Dự án local chưa có job/snapshot/export (kể cả chỉ upload ảnh) có thể trả 404; không coi là backend mất kết nối.

Đổi tên/xóa project ở UI hiện tại chủ yếu là thao tác local; không có API server tương ứng. Chưa có API phân trang, tìm kiếm hay lưu một Scene chỉnh tay trực tiếp. Nếu cần những chức năng này trên nhiều thiết bị, xem mục 14.

### 11.2. Upload ảnh và nhập tài liệu

1. Đọc file bằng FileReader thành data URL; kiểm tra định dạng và dung lượng trước khi gửi.
2. POST images cho từng ảnh: number giữ ổn định trong dự án, kind chọn reference hoặc illustration.
3. Lưu response.id thành imageId của binding; khi tạo script/video gửi `images:[{number,kind,imageId}]`, không gửi dataUrl lại trong VideoRequest.
4. Nội dung nhắc `@image_1` cần binding number=1. Ví dụ ảnh nền: `Ảnh @image_1 dùng làm nền.` và kind=illustration.
5. Upload lại có thể tạo ID mới; API upload không chống trùng theo requestId. Không có API đọc/xóa ảnh upload dự án riêng, nên UI giữ thumbnail/bản nháp cần thiết.

Nhập .txt/.docx hiện được frontend đọc/chuyển thành text (docx qua mammoth); backend scripts/videos chỉ nhận content string. Không có endpoint upload tài liệu để backend tự trích xuất.

### 11.3. Tạo video đầy đủ

1. Chọn categoryId/styleId hợp lệ và upload ảnh trước nếu cần.
2. POST videos với projectId/content/categoryId/styleId/images. Lưu id trả về thành videoId.
3. Backend tự chạy script → graphics (ảnh, TTS, animation, biên dịch/kiểm tra) → export. Không POST scripts, graphics, confirm hoặc exports đồng thời cho cùng lần tạo.
4. Mở SSE GET projects/{projectId}/events. Mỗi sự kiện `state` chứa trạng thái đầy đủ: dùng video.status để biết pipeline đã xong, đọc script.result khi có, graphics.completed/total cho bước đồ họa, export.progress cho xuất MP4. Nếu SSE không dùng được, poll GET projects/{projectId}/state khoảng 1,5 giây.
5. Có thể xem preview từng phần khi preview.phases có dữ liệu; không cho xuất lại khi complete=false.
6. Khi video.status=succeeded, dùng lastSuccessfulExport.result.videoUrl/downloadUrl (hoặc result của export succeeded).
7. Khi failed/cancelled, đóng kết nối SSE của lượt đó hoặc dừng polling dự phòng, hiển thị error và giữ kết quả cũ. Nếu retry sau failed, POST lại cùng payload có thể tiếp tục pipeline cũ; không đoán ID mới.
8. Khi người dùng dừng, POST videos/{videoId}/cancel; hủy fetch hoặc đóng trang chỉ dừng theo dõi, không hủy worker.

Sau tải lại trang, lưu/khôi phục projectId và videoId để tiếp tục theo dõi; không POST tạo mới chỉ vì UI vừa mount. Backend restart thường đánh dấu tác vụ đang chạy thành failed để thử lại; riêng kit là interrupted và dùng resume.

### 11.4. Luồng duyệt kịch bản / PNG riêng

1. POST scripts → poll GET scripts/{id} hoặc /state đến succeeded; rejected/failed/cancelled thì dừng.
2. Nếu chỉ muốn dựng video từ kịch bản này, POST videos với scriptId vừa nhận (content vẫn phải gửi).
3. Nếu muốn duyệt PNG riêng, POST graphics với previewOnly=true. Poll GET graphics/{id} đến awaiting_confirmation.
4. Hiển thị previews[].assets[].url. Xác nhận bằng POST graphics/{id}/confirm rồi poll tiếp đến succeeded.
5. Nếu không cần PNG, backend có thể dựng thẳng và bỏ awaiting_confirmation; không đợi trạng thái chờ duyệt vô thời hạn.
6. Sau snapshot hoàn chỉnh, POST exports → poll /state hoặc GET exports/{id} đến succeeded/failed/cancelled.

Đây là hai cách tổ chức màn hình; không tự trộn thao tác duyệt từng bước với pipeline tự động đang chạy trên cùng dự án.

### 11.5. Xem preview, audio, tải MP4 và xuất lại

- Lấy snapshot từ /state.preview hoặc GET previews/{snapshotId}; hiển thị danh sách phases theo thứ tự array.
- iframe dùng đúng phase.url với `sandbox="allow-scripts"`, ví dụ `<iframe src="..." sandbox="allow-scripts"></iframe>`.
- Runtime Motion Canvas phát `postMessage` `{type:"preview-ready"}` khi sẵn sàng, hoặc `{type:"preview-error",message:"..."}` khi lỗi. Frontend kiểm tra event.source là contentWindow của iframe đang xem để tránh nhận nhầm cảnh.
- Khi iframe load, gửi `{type:"preview-probe"}` để hỏi trạng thái. Sau ready, gửi `{t: seconds}` để tua/vẽ tại thời điểm trong phase. UI hiện tại điều khiển t bằng requestAnimationFrame khi phát; iframe không thay thế đồng hồ phát của giao diện.
- Nếu phase.audio có, dùng audio.url trong thẻ audio, đồng bộ currentTime khi phát/tua và dừng khi đổi phase. Không có audio thì dùng đồng hồ UI. Chờ cả iframe và audio sẵn sàng trước khi bấm phát; không áp ready protocol này cho file MP4 trong thẻ video.
- Khi muốn cả playlist do backend tạo, có thể nhúng `/api/previews/{id}/index.html` sau khi hoàn chỉnh.
- MP4 dùng `<video controls src="videoUrl">`; nút tải dùng downloadUrl từ backend. download=true đặt header attachment; không chỉ dựa vào thuộc tính HTML download khi khác origin.
- Muốn xuất lại: POST exports với snapshotId hiện tại. Trong khi chạy hoặc lỗi, dùng lastSuccessfulExport cho video đang xem. Khi xong đổi sang URL MP4 mới.
- Kiểm tra script.id so với preview.scriptId, và preview.id/revision so với export.snapshotId/revision trước khi ghi nhãn “kết quả hiện tại”; preview/video cũ có thể được giữ để tiếp tục xem.

### 11.6. Sửa kịch bản

1. Lấy kịch bản thành công mới nhất và mã cảnh từ /state.script hoặc GET scripts/{id}.
2. POST script-revisions với baseScriptId hiện tại, requestId mới và instruction. scope=scene cần sceneId; scope=all không nhận sceneId.
3. Nhận /events và đọc state.script, hoặc GET scripts/{id mới} nếu cần theo dõi đúng tác vụ vừa gửi. Không dùng baseScriptId để poll bản sửa.
4. Khi succeeded, cập nhật nội dung bằng result.sourceContent và danh sách cảnh bằng result.scenes; lưu script.id mới. Không dùng content cũ ghi đè sourceContent mới.
5. POST videos với scriptId mới để dựng ảnh/audio/animation/MP4 phù hợp. **POST exports đơn thuần chỉ render preview cũ**, không tự đọc bản sửa script.
6. Undo: cùng endpoint, baseScriptId là bản sửa hiện tại, operation=undo, scope=all, requestId mới; không cần instruction. Undo cũng phải poll và tạo video từ scriptId mới nếu muốn thay video.

Mỗi lần sửa giữ số lượng/thứ tự/ID phase; không phải API thêm/xóa cảnh tự do. Giữ bản gốc và video cũ khi sửa thất bại. Chờ hoặc dừng pipeline video trước khi sửa; không sửa đồng thời với tác vụ phase đang chạy.

### 11.7. Tạo, chat và quản lý nhân vật

1. POST styles/shared/kit-references với ảnh nguồn. Lưu response.id thành kitId; nhân vật có thể được tham chiếu bằng @name ngay cả trước lần sinh tư thế đầu tiên.
2. Đổi tên bằng POST kits/{kitId}/name nếu cần; tải lại characters để gợi ý @tên mới.
3. Mở GET kits/{kitId}, dùng reference.imageUrl để giữ ảnh nguồn trong chat.
4. POST chat với text; bỏ basePresetId cho ảnh nguồn, hoặc chọn presetId của kết quả có sẵn để chỉnh tiếp.
5. Poll GET chi tiết kit khoảng 1,5 giây khi queued/running; dừng ở trạng thái khác. Hiển thị events, chat[].image (PNG/GIF), review và kết quả. Không coi needs_revision là đang chạy: hiển thị và cho người dùng sửa tiếp.
6. Nếu canResume=true, bấm Chạy tiếp gọi resume và poll lại cùng kit. Không gửi một chat mới để retry cùng lượt lỗi.
7. Thư viện kết quả lấy kits?origin=ai; dựng nhóm theo kit, các thẻ theo outputs[]. Một GIF là một thẻ, không tách mỗi frame thành thẻ.
8. Mở lại hội thoại bằng kit-sessions và GET kit chi tiết. Danh sách characters là gợi ý @tên, không thay danh sách phiên.
9. Đổi tên thẻ dùng outputs/{outputId}/name; gỡ thẻ dùng outputs/{outputId}/delete; xóa toàn nhân vật dùng kits/{kitId}/delete. Chờ kit xử lý xong trước các thao tác này.

Gỡ thẻ kết quả không xóa lịch sử chat, không có API xóa lịch sử riêng. Các thao tác áp dụng thư viện shared, không chỉ một style. Nhân vật PNG/GIF đã chép vào preview cũ vẫn độc lập. API chính không có endpoint chỉ nhận prompt để tạo ảnh nguồn nhân vật mới từ đầu.

### 11.8. Tạo/chỉnh phong cách

1. POST style-drafts với projectId/categoryId; bỏ sourceStyleId khi tạo mới. Muốn sửa style đã lưu thì dùng sourceStyleId của user_created=true và giữ baseStyleRevision trả về.
2. POST messages với revision mới nhất và text/ReferenceUpload. Mỗi draft nhận tối đa 5 ảnh tổng cộng.
3. Poll GET draft khi queued/running. Khi succeeded hiển thị design và preview.imageUrl; failed có thể vẫn giữ ảnh cũ.
4. Nếu muốn ảnh khác cùng định hướng, POST regenerate với revision mới nhất rồi poll lại.
5. Đặt displayName bằng /name nếu cần, sau đó POST /save với name, revision và baseStyleRevision hiện tại (null nếu mới).
6. Nhận style/config, cập nhật danh mục. Chỉ cho chọn style mới ở những category có ID đó trong allowed_styles.

Ảnh mẫu là tĩnh; không có API render video mẫu style riêng. Không có requestId ở messages/regenerate: sau mất kết nối hãy GET xem revision và messages trước khi gửi lại, vì retry có thể gây lượt mới hoặc 409.

### 11.9. Sửa phase

1. Tạo video và có lần export thành công; lấy snapshotId hoàn chỉnh.
2. POST phase-edits để mở/lấy phiên; chọn phase theo snapshot.phases[].id.
3. POST phases/{phaseId}/messages với revision của phiên, requestId mới, text/time và ảnh nếu có.
4. Poll GET phase-edits/{sessionId} để cập nhật hội thoại; dùng /state nếu cần gom thông tin màn hình ngoài khung chat.
5. Khi succeeded, lấy session.snapshot. Câu hỏi giải thích có thể không đổi snapshot ID. Nếu failed, tiếp tục xem snapshot tốt trước đó và đọc error.
6. Undo dùng cùng session và phase, revision mới nhất, requestId mới; chỉ bật khi thread.history còn phần tử.
7. Sau sửa/undo, POST exports với snapshot.id mới để lấy MP4 mới. Không POST videos từ content gốc để “xuất lại bản sửa phase”, vì đó là yêu cầu tạo video khác.

Không thay lời đọc, audio, thời lượng, thứ tự phase qua chat này. Một phiên chỉ xử lý một yêu cầu tại một thời điểm. Retry do mất kết nối giữ nguyên requestId + payload; 409 thì đọc phiên mới nhất và hiển thị lý do trước khi người dùng gửi tiếp.

### 11.10. Cải tiến Skill

1. Sau các bản sửa phase, POST skill-improvements với projectId/snapshotId hoàn chỉnh của một trong ba style được hỗ trợ.
2. Poll GET session đến succeeded/failed; đọc analysis.items và warnings. items=[] là kết quả hợp lệ nếu không có bằng chứng thay đổi.
3. Gửi messages với revision/requestId/analysisId và text để hỏi hoặc yêu cầu cập nhật các mục cụ thể. Chỉ yêu cầu cập nhật rõ ràng mới có thể ghi Skill.
4. Khi outdated=true hoặc video vừa sửa thêm, POST reanalyze, đợi xong rồi dùng analysis.id mới.
5. Khi server trả publication/receipts và applied cập nhật, refresh style-config. Video hiện tại không thay đổi; lần tạo mới đọc quy tắc mới.

Không có API rollback phiên bản Skill, tải bằng chứng/receipt bằng file, hoặc sửa Skill trực tiếp từ frontend. Các file archive/journal là nội bộ.

### 11.11. Quy tắc SSE, polling dự phòng và retry chung

- Luồng dự án mới dùng SSE; mỗi lần kết nối nhận bản trạng thái đầy đủ. 1,5 giây là nhịp polling dự phòng hoặc theo UI hiện tại, không phải yêu cầu bắt buộc của backend. Dùng setTimeout sau mỗi request để tránh chồng GET nếu phản hồi chậm.
- Với /state, activeTasks rỗng thì dừng poll nhanh; mở lại/focus màn hình hoặc sau một POST mới thì đọc lại. Nếu có nhiều client cùng thao tác, có thể refresh chậm khi nghỉ.
- GET từng job dừng theo bảng trạng thái mục 2.3. Riêng awaiting_confirmation phải chờ thao tác xác nhận; không poll vô hạn để mong tự chuyển trạng thái.
- Lỗi mạng/503 không có nghĩa tác vụ đã thất bại; giữ dữ liệu tốt và retry GET có khoảng nghỉ. HTTP 404 ở ID đã lưu cần hiển thị tài nguyên không còn; không tự POST tạo mới để “sửa kết nối”.
- Với phase/script-revision/Skill có requestId: khi retry do chưa biết server đã nhận hay chưa, giữ đúng ID và payload cũ. Khi người dùng gửi yêu cầu mới, tạo requestId mới. Sau 409 không tự đổi revision của payload cũ rồi gửi lại dưới cùng ID.
- Với API không có requestId (chat kit/style, upload), đọc lại trạng thái/hội thoại trước khi POST lại. POST videos/scripts có cơ chế trả job active hiện có nhưng không phải bảo đảm exactly-once cho mọi payload.
- Bỏ qua response đến muộn của project/job cũ khi người dùng đổi màn hình; với phiên chat không ghi đè revision mới bằng response revision thấp hơn. Không cộng dồn tokenUsage mỗi lần GET.

## 12. Phạm vi pipeline nhân vật

Source mới đặt pipeline nhân vật tại `backend/character_kit/` (chat, catalog, pipeline ảnh, motion grid, prompt, model và file lock). Đây là module Python được CharacterKitStudio gọi, **không phải ứng dụng HTTP khác**.

Các route `/api/jobs`, `/api/jobs/{id}/chat`, `/resume`, `/source` của web thử nghiệm cũ không còn được khai báo trong source hiện tại. Frontend dùng các route `/api/styles/shared/...` ở mục 7, không thêm base URL hay cổng của Lab cũ vào cấu hình.

Các tệp config/manifest xuất hiện qua URL được cho phép vẫn là tài nguyên đầu ra, không phải endpoint yêu cầu frontend tự lập kế hoạch khung hình hay chạy model. Chuyển động GIF được tạo từ các khung đã kiểm tra; preview GIF phát lặp, còn animation.loop giữ ý nghĩa hành động lặp hay một lần cho pipeline dựng video.

## 13. Tài liệu tự sinh và dịch vụ nội bộ

### 13.1. Các route hạ tầng ngoài 58 endpoint

| Method + URL | Khi dùng / input | Output / lỗi |
| --- | --- | --- |
| `GET /openapi.json` | Xem schema request của backend đang chạy; không body | JSON OpenAPI gồm info, paths, components. Nhiều output chưa có model chặt, xem thêm mục 3. |
| `GET /docs` | Mở Swagger UI; không body | HTML giao diện thử API của FastAPI; không phải JSON. |
| `GET /redoc` | Đọc ReDoc; không body | HTML tài liệu tự sinh. |
| `GET /docs/oauth2-redirect` | Route hỗ trợ Swagger được FastAPI tạo mặc định; không body | HTML callback. Sự tồn tại của route không có nghĩa backend đang dùng OAuth2. |
| `GET /` | Mở UI cũ cùng backend | Nếu frontend/dist có sẵn: static HTML. Nếu chưa build: JSON message hướng dẫn build. Không dùng để health-check. |
| `GET/POST/PUT/DELETE /api/{path:path}` | Đường dẫn API không khớp các route khai báo; không có contract input nghiệp vụ | HTTP 404 với detail="API không tồn tại.". PATCH/OPTIONS không được catch-all này nhận, có thể 405. |

Ví dụ đọc schema:

```http
GET /openapi.json
```

```json
{"info":{"title":"AI Video Studio","version":"0.1.0"}}
```

Đây là trích một phần response OpenAPI; paths/components chứa các route/model. Ví dụ JSON của GET / khi chưa có bản build:

```json
{"message":"Chạy npm install && npm run build trong frontend/, hoặc dùng Vite ở cổng 5173."}
```

Ví dụ API không tồn tại:

```http
GET /api/khong-ton-tai
```

```json
{"detail":"API không tồn tại."}
```

Mount static `/` nếu có frontend/dist cũng phục vụ JS/CSS của giao diện cũ. Những URL này không phải API dữ liệu để team frontend mới tích hợp. Các route API được đăng ký trước static, nên API GET chưa có không trả nhầm index.html.

### 13.2. Lời gọi AI từ backend, không gọi từ trình duyệt

Các endpoint dưới do dịch vụ khác cung cấp; repository này chứa **client gọi đi**, không có handler cung cấp chúng. Chỉ mô tả phần request/response mà client hiện sử dụng, không suy ra toàn bộ API của dịch vụ đó.

| Method + URL | Mục đích / khi gọi | Input thực tế của backend | Output mà backend đọc |
| --- | --- | --- | --- |
| `POST <CODEX_API_URL>` (ví dụ cấu hình `/generate`) | Xử lý văn bản, kế hoạch, code và hội thoại AI | Header x-api-key; JSON prompt:string, model:string, reference_images?:string[] | JSON success phải true; result phải là string không rỗng. JSON có cấu trúc từ AI nằm bên trong chuỗi result và được parse/kiểm tra tiếp. |
| `POST <IMAGE_API_BASE_URL>` (path `/generate-image`) | Sinh PNG/ảnh mẫu/sprite khi cần | Header x-api-key; prompt:string, model:string, size:[integer,integer], quality:string, transparent:boolean, reference_images?:PNG data URL[] tối đa 5 ảnh | data[0].b64_json là PNG base64; success=false bị coi là lỗi. Backend giải mã, kiểm tra PNG và alpha/kích thước trước khi lưu. |

Ví dụ request văn bản từ backend (khóa chỉ là placeholder, không phải khóa của frontend):

```http
POST /generate
Content-Type: application/json
x-api-key: <server-secret>
```

```json
{"prompt":"Trả lời ngắn bằng tiếng Việt.","model":"<model cấu hình trên server>"}
```

```json
{"success":true,"result":"Nội dung trả lời."}
```

Ví dụ request sinh ảnh:

```http
POST /generate-image
Content-Type: application/json
x-api-key: <server-secret>
```

```json
{"prompt":"Một đám mây trắng.","model":"<model cấu hình trên server>","size":[1024,1024],"quality":"medium","transparent":true}
```

```json
{
  "success": true,
  "data": [
    {
      "b64_json": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMwTpv5HwAENAIyWy0K4AAAAABJRU5ErkJggg=="
    }
  ]
}
```

PNG 1×1 trong response ví dụ chỉ minh họa base64 hợp lệ; ảnh thật phải đạt kích thước/alpha được pipeline yêu cầu. HTTP lỗi hoặc payload không đạt được backend chuyển thành lỗi của job; frontend xem status/error của job, không gọi retry trực tiếp dịch vụ AI. Timeout văn bản mặc định 600 giây, có SCRIPT_API_TIMEOUT_SECONDS; một tác vụ có thể gồm nhiều lượt AI.

VieNeu là thư viện Python TTS local (`backend/narration.py`), không có endpoint TTS công khai riêng. Worker Python, giao thức JSON lines trên stdout, compiler/Chrome, FFmpeg/HyperFrames, cache và file trong storage là nội bộ. Không có API frontend gọi `prepare_narration`, `build_preview`, `render`, `run_chat`, đọc log hoặc prompt tùy ý.

## 14. Vấn đề và giới hạn cần thống nhất

1. **Thiếu CRUD dự án phía server.** Không có POST/PATCH/DELETE project, lưu bản nháp, đổi tên project hoặc xóa lịch sử project qua API. GET projects khôi phục từ kết quả nên xóa project local có thể không xóa khỏi danh sách khôi phục server. Dự án chỉ có job đang tạo đầu tiên hoặc chỉ upload ảnh có thể chưa có trong GET projects; dùng ID đã lưu và /state để theo dõi job.
2. **Chưa có xác thực và CORS.** Không có tài khoản, phân quyền tenant, quota hoặc rate limit trong source API. Kiểm tra project sở hữu script/snapshot là so ID dữ liệu, không xác thực người dùng. Các kiểm soát triển khai cần được team thống nhất trước khi mở qua Internet; tài liệu không giả định đã có gateway bảo vệ.
3. **Không có xóa riêng lịch sử chat nhân vật.** Xóa nhân vật xóa cả workspace/lịch sử; gỡ output chỉ xóa publication/thẻ, dữ liệu chat riêng vẫn giữ để tiếp tục làm tham chiếu. Không có API sửa ảnh nguồn tại chỗ, unhide output hoặc tạo ảnh nguồn từ prompt không có ảnh.
4. **SSE chưa được tích hợp vào frontend hiện có.** Backend đã có /events và /state, nhưng các hook cũ vẫn GET theo ID tác vụ. Frontend mới có thể dùng /events cho màn hình dự án, /state để khôi phục; chat kit/style/Skill và hội thoại phase vẫn cần các GET riêng. Kênh phát sự kiện hiện chỉ dùng trong một tiến trình backend; triển khai nhiều tiến trình cần pub/sub chung. Dữ liệu được đọc từ nhiều file, không phải transaction snapshot đồng thời của mọi job.
5. **Tài liệu tự sinh chưa đầy đủ response.** Nhiều handler trả dict/FileResponse không có response_model; /openapi.json không mô tả chặt mọi output. Chỉ ProjectState có model response riêng trong nhóm mới. Catch-all nhiều method còn có thể gây cảnh báo duplicate operation ID khi sinh OpenAPI. Phân loại “thành phần/nội bộ” trong tài liệu không được thực thi bằng quyền truy cập route.
6. **Một số lỗi metadata không được bắt hết.** Route trả JSON đọc trực tiếp từ file; record hỏng/thiếu khóa hoặc file biến mất khi đang đọc có thể dẫn tới 500, không luôn là detail string đẹp. Cần giữ kết quả tốt gần nhất và xử lý response không phải JSON. /health chỉ kiểm tra công cụ cơ bản, không xác nhận AI/TTS sẵn sàng.
7. **Không có cập nhật Scene tự do hoặc xóa phase.** script-revisions giữ số lượng/thứ tự/ID cảnh; sửa phase giữ audio/thời lượng. Có nút UI bị vô hiệu hóa không có nghĩa đã có API xóa phase. Chưa có endpoint upload DOCX/TXT, chọn giọng theo từng request, tùy biến FPS/chất lượng ngoài 30/delivery, hoặc cấu hình kích thước video qua VideoRequest.
8. **Dữ liệu cũ và bản khôi phục có thể thiếu metadata.** lastSuccessfulExport trong /state kiểm tra file khác rỗng; GET projects dùng logic khôi phục cũ, không kiểm tra giống hệt và chưa tận dụng mọi projectId mới lưu trực tiếp trong export. Khi source/pipeline mất hoàn toàn, hai màn hình có thể phân loại dự án khác nhau. `scriptRevision.sourceSignature`/pendingScriptRevision khôi phục trong projects dùng images=[], không bảo đảm khôi phục đầy đủ binding ảnh của bản nháp. Một số dữ liệu lịch sử thiếu createdAt, styleRevision hoặc usage; frontend cho phép thiếu trường.
9. **Chưa có hủy tác vụ riêng cho mọi tính năng.** API cancel hiện chỉ cho video pipeline. Đóng tab không dừng worker; kit có resume cho failed/interrupted, phase/style/Skill phải gửi lượt hợp lệ mới sau lỗi. Sau server restart, đa số job active thành failed; kit active thành interrupted. Không triển khai hủy bằng AbortController thay cho cancel API.
10. **Nội dung AI và nguồn tham khảo chưa được xác minh độc lập.** research.sources, review và kiểm tra chuyển động có phạm vi riêng; chúng không bảo đảm toàn bộ nội dung hoặc thẩm mỹ. UI nên hiển thị warnings/needs_revision đúng nghĩa thay vì coi mọi ảnh có URL là đã đạt.
11. **Web thử nghiệm nhân vật đã gỡ.** Pipeline nhân vật hiện nằm trong backend/character_kit. Bản bàn giao chỉ liệt kê 58 endpoint hiện còn trong app chính; các route của experiments/character_kit_lab cũ không còn tồn tại. Một số câu README cũ còn nhắc experiments, không dùng làm hợp đồng API hiện tại.

### Nguồn đối chiếu trong repository

Route và schema: backend/app.py, models.py, style_routes.py, style_kits.py, phase_edit_routes.py, skill_improvement_routes.py. Logic/output: projects.py, project_state.py, scripts.py, script_revisions.py, videos.py, graphics.py, jobs.py, image_store.py, style_studio.py, character_kit_studio.py, phase_edits.py, skill_improvements.py và các worker/helper tương ứng, cùng backend/character_kit. Đối chiếu các tình huống thành công/lỗi với test_api, test_projects, test_project_state, test_scripts, test_script_revisions, test_videos, test_graphics, test_style_kits, test_character_kit_studio, test_style_studio, test_phase_edits, test_skill_improvements. Preview/audio protocol và cách gọi hiện tại được đối chiếu thêm frontend/src/services.ts, types.ts, characterKitApi.ts, styleStudioApi.ts, các hook và PreviewPanel.tsx. Dịch vụ gọi đi đối chiếu plant_kurzge.py, image_asset_generator.py, token_usage.py; catalog và proxy lấy từ config/style_config.json, frontend/vite.config.ts.
