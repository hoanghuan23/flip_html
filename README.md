# HTML preview → HyperFrames MP4

Tài liệu bàn giao endpoint luồng tạo video và tiến độ SSE cho frontend khác: [docs/VIDEO_FLOW_EVENTS.md](docs/VIDEO_FLOW_EVENTS.md).

Nhánh `characer-assembly` giữ giao diện React/TypeScript, backend FastAPI và luồng
xuất video từ preview HTML có sẵn. Bố cục giao diện vẫn giữ nguyên.

Frontend đọc nhóm chủ đề và phong cách từ `config/style_config.json`, mặc định
chọn **Tất cả → Character Cartoon**, hiển thị các thẻ phong cách kèm ảnh xem trước. Luồng nhập văn
bản → tạo kịch bản đã được chuyển từ `main`, dùng chung logic cho web và CLI.
Studio dùng một nút **Tạo** để chạy liền mạch: kịch bản → ảnh AI → audio và HTML animation → MP4.
Video hoàn chỉnh hiển thị trực tiếp cùng nút tải về; kịch bản và ảnh mặc định thu gọn, người dùng có thể tự mở xem.
Nút **Xuất video** ở mục 3 xuất lại MP4 từ preview đã hoàn tất, luôn dùng
30 FPS, chất lượng delivery. Sau khi đổi kịch bản hoặc phong cách, bấm **Tạo**
để cập nhật preview trước khi xuất lại. Tiến độ xuất tiếp tục được theo dõi khi tải lại trang hoặc chuyển dự án.
Frontend lưu bản nháp,
nhập tài liệu/ảnh, xem preview đã lưu và theo dõi/tải MP4. Metadata phong cách của
bản nháp cũ được giữ để không làm mất liên kết với preview; các ID không có trong
config không xuất hiện trong lựa chọn mới. Mã tạo kit nhân vật từ bộ phận đã được gỡ.
Dữ liệu preview và video đã sinh trong các thư mục local không bị xóa.

## Lưu trữ video

Đặt `AGENT_DATABASE_URL` để lưu job, hội thoại, phiên bản, lựa chọn và usage vào PostgreSQL.
Media và tài liệu dựng hình nằm trong thư mục dữ liệu. Xem [hướng dẫn cấu hình và kiểm kê database](docs/DATABASE.md).

## Motion Canvas + PNG

### Sửa đổi kịch bản

Sau khi có kịch bản, bấm **Sửa đổi kịch bản** để yêu cầu AI sửa toàn bộ, hoặc bấm
bút chì của một cảnh để chỉ sửa cảnh đó. Ví dụ “Thay con chó thành con mèo,
giữ nguyên bối cảnh và diễn biến”. Backend sửa JSON chi tiết gồm tài nguyên,
hành động, lời đọc và nguồn của từng cảnh rồi kiểm tra trước khi cập nhật bảng.
Sửa một cảnh giữ nguyên các cảnh khác và các asset gốc; phần thay thế dùng ID
asset mới để không làm đổi nhân vật dùng chung. Hiện chưa hỗ trợ thêm/xóa cảnh.

Mỗi lần sửa tạo một `scriptId` mới trong `storage/scripts/`, lưu `baseScriptId`,
yêu cầu và bản nguồn để truy vết. **Hoàn tác lần sửa gần nhất** tạo một phiên bản
khôi phục từ bản trước, không gọi AI. Bản gốc và các MP4 cũ được giữ nguyên.
Tải lại trang hoặc chuyển dự án vẫn tiếp tục theo dõi tác vụ. Yêu cầu có
`requestId` chống gửi trùng và `baseScriptId` để từ chối sửa trên phiên bản cũ.

Sau khi sửa, bấm **Tạo video từ kịch bản đã sửa** hoặc **Tạo** ở mục 2. Pipeline
dùng trực tiếp JSON đã sửa để dựng lại ảnh/audio/animation/MP4, không sinh lại
kịch bản từ văn bản cũ. Nếu người dùng thay văn bản hoặc ảnh đầu vào sau đó,
nút Tạo sẽ tạo kịch bản từ đầu vào mới. Preview/MP4 cũ vẫn xem và tải được,
được đánh dấu thuộc phiên bản trước trong lúc chờ bản mới.

API `POST /api/script-revisions` nhận `{projectId, baseScriptId, requestId,
instruction, scope: "all" | "scene", sceneId?, operation: "edit" | "undo"}`,
trả tác vụ theo dõi qua `GET /api/scripts/<id>`. `POST /api/videos` nhận thêm
`scriptId` tùy chọn để dựng từ kịch bản đã lưu thuộc đúng dự án.

Kiểm thử bằng AI giả lập, không tốn token:

```bash
python3 -m unittest backend.test_script_revisions backend.test_scripts backend.test_videos backend.test_projects
cd frontend
npm test
npm run build
npm run test:script-revisions
```

### Sửa từng phase bằng chat

Sau lần xuất MP4 thành công đầu tiên, mở **Xem HTML animation theo cảnh**, chọn
phase rồi bấm **Sửa phase này**. Mỗi phase có hội thoại riêng, nhận yêu cầu
bằng chữ, không hỗ trợ đính kèm ảnh. AI nhận ảnh chụp preview tại thời điểm
đang xem. Dịch vụ văn bản phải hỗ trợ `reference_images`. Dịch vụ ảnh hiện tại
được gọi khi cần tạo ảnh mới từ mô tả, có thể dùng tài nguyên cũ làm tham khảo.

Chỉnh sửa giữ nguyên lời đọc, audio, thời lượng và thứ tự các phase. Kết quả chỉ
được áp dụng sau khi biên dịch và kiểm tra trình duyệt thành công; lỗi có tối đa
ba lần sửa code. Mỗi bản sửa tạo snapshot mới, chỉ biên dịch phase mục tiêu và
kiểm tra lại các phase với fingerprint mới. Bundle và audio của các phase khác
được giữ nguyên. **Hoàn tác lần sửa gần nhất** chỉ khôi phục phase đang chọn.
Kịch bản gốc và các MP4 đã xuất không bị ghi đè.

Sau khi chỉnh xong, bấm **Xuất video** để lấy MP4 mới. Bản MP4 thành công gần
nhất vẫn xem/tải được khi xuất lại hoặc nếu xuất lỗi. Preview thiếu source TSX
hoặc tài nguyên hợp lệ cần bấm **Tạo** để có bản hỗ trợ sửa. Chat phong cách
vẫn giữ nguyên; hai nút cũ **Tạo lại animation** và **Chat với AI** trong preview,
cùng nút chat kịch bản, đã được thay bằng luồng sửa phase này.

Bản sửa phase là một preview đã dựng độc lập, dùng kịch bản và phong cách đã
lưu trong snapshot. Khi sửa xong, giao diện không yêu cầu tạo lại preview và
cho phép xuất lại ngay, kể cả sau khi tải lại trang hoặc danh mục phong cách
được cập nhật. Các lựa chọn ở mục tạo video không làm mất quyền xuất bản sửa
đang xem. Trong lúc worker đang sửa, nút xuất vẫn chờ đến khi sửa hoàn tất.

Ảnh và file giao việc của phase edit nằm trong `storage/phase_edits/<id>/`; các snapshot
nằm trong `storage/previews/`. Khi bật PostgreSQL, backend lưu hội thoại, tác vụ và usage
vào database. Chế độ file lưu trạng thái và hội thoại như trong các thư mục công việc.
Với Motion Canvas, kế hoạch sửa tách `sceneChanges` (thêm/xóa/thay phần tử,
sửa chữ, bố cục, màu sắc, layer, chuyển động và hiệu ứng trong source) khỏi
`actions` chuyển động của kịch bản. Phần tử viết bằng code có thể được chỉ định
bằng nội dung chữ, ref/key hoặc mô tả trực quan, không cần giả thành asset ảnh.
Một lượt có thể chứa nhiều thay đổi và giới hạn từng thay đổi bằng `start/end`.
Kế hoạch được kiểm tra và tự sửa tối đa ba lần trước khi tạo ảnh; bản kế hoạch
hợp lệ được lưu tại `operations/<requestId>/plan.json`. Ảnh mới có thể dùng
`assetId` riêng để actions tham chiếu ngay trong kế hoạch, không thay ảnh gốc.
Các `textChecks` kiểm tra chữ code cần xuất hiện/biến mất trên những khung hình
được lấy mẫu (hoặc tại `time` cụ thể), rồi đưa lỗi trở lại bước sửa code.
Kiểm tra này không đọc chữ đã nằm trong ảnh PNG và không thay thế việc xem lại
toàn bộ hình ảnh. Lời đọc, audio, thời lượng và thứ tự phase vẫn được giữ nguyên.
Tải lại trang hoặc chuyển dự án không hủy worker. Tác vụ dang dở khi server
khởi động lại được đánh dấu lỗi; preview tốt gần nhất vẫn được giữ. Mỗi phiên
chỉ xử lý một yêu cầu và dùng revision cùng `requestId` để chống xung đột/gửi trùng.

API: `POST /api/phase-edits` nhận `{projectId, snapshotId}` để mở phiên;
`GET /api/phase-edits/<id>` lấy trạng thái, snapshot và hội thoại;
`POST /api/phase-edits/<id>/phases/<phaseId>/messages` nhận
`{revision, requestId, text, time}` với `text` bắt buộc có chữ;
`POST .../undo` nhận `{revision, requestId}`. Backend kiểm tra dự án sở hữu
snapshot và lần xuất thành công trước khi mở phiên. Token chỉnh sửa được ghi
riêng ở giai đoạn `phase_edits`, có phân bổ theo phase và tính cả lượt gọi lỗi.

Kiểm thử bằng AI giả lập, có biên dịch/Chrome thật và không tốn token:

```bash
python3 -m unittest backend.test_phase_edits
cd frontend
npm test
npm run build
npm run test:phase-edits
npm run test:exports
```

### Cải tiến Skill từ chỉnh sửa 2D

Nút **Cải tiến Skill** bên cạnh **Xuất video** hỗ trợ Character Cartoon,
Art Line và Data Visualization. Mở khung chat để AI đối chiếu snapshot gốc với
source TSX, kịch bản và tài nguyên đang sử dụng của bản hiện tại. Chọn nội dung
bằng chat, ví dụ “Cập nhật mục 1 và 2” hoặc “Cập nhật tất cả trừ mục 3”. Câu hỏi
giải thích không ghi Skill. Nếu video tiếp tục được sửa, bấm **Phân tích lại**
trước khi cập nhật. Đóng khung chat hoặc tải lại trang không hủy tác vụ.

Chức năng dùng cùng cấu hình dịch vụ AI văn bản với bước sửa phase, không sinh
ảnh hoặc dựng video mới. Các quy tắc được chọn được cập nhật từng phần vào
`SKILL.md`, `style.json` và tài liệu tham chiếu liên quan của đúng phong cách.
Video hiện tại giữ nguyên; lần tạo mới đọc phong cách mới nhất. Ảnh mẫu phong
cách chưa được tạo lại. Phong cách 3D và các phong cách khác chưa được hỗ trợ.

Phiên, bằng chứng đối chiếu và token riêng nằm trong
`storage/skill_improvements/<id>/`. Bản trước/sau, patch và biên nhận lưu nằm
trong `storage/style_versions/<styleId>/<requestId>/`; có thể dùng các tệp
`before/` cùng `catalog.before.json` làm nguồn khôi phục kỹ thuật dưới khóa
catalog. Chưa có giao diện khôi phục phiên bản. Không chép đè toàn bộ catalog
cũ nếu các phong cách khác đã thay đổi. Nhật ký các lượt sửa Motion Canvas
mới được lưu ở `phase_edits/<id>/operations/<requestId>/operation.json`.
Dữ liệu cũ vẫn được phân tích từ source/snapshot sẵn có; phần thiếu bằng chứng
được thông báo thay vì suy đoán trạng thái chỉnh sửa.

API: `POST /api/skill-improvements` nhận `{projectId, snapshotId}`;
`GET /api/skill-improvements/<id>` đọc phiên;
`POST .../messages` nhận `{revision, requestId, analysisId, text}`;
`POST .../reanalyze` nhận `{revision, requestId}`. Server kiểm tra quyền sở hữu,
danh sách phong cách cho phép, snapshot và revision/hash trước khi commit.
Lưu lỗi được rollback; journal và biên nhận hỗ trợ phục hồi sau khi server dừng.

Kiểm thử với AI giả lập: `python3 -m unittest backend.test_skill_improvements`;
trong `frontend/`, chạy `npm run build && npm run test:skill-improvements`.

### Engine Motion Canvas

Các style 2D dùng engine Motion Canvas trong `skills/render-engine/motion-canvas/`.
Art Line và Data Visualization chỉ dùng node, path và text TypeScript/TSX của
Motion Canvas cho toàn bộ nội dung, kể cả minh họa phụ; không sinh hoặc nhúng ảnh.
Character Cartoon có thể sinh PNG cho đồ họa chi tiết. Dự án không còn engine SVG,
luồng ghép PNG bằng SVG/CSS hoặc bước build runtime SVG.

Nhân vật được gọi bằng `@tên` dùng ảnh PNG/GIF hoàn chỉnh trong thư viện kit.
Các tư thế và chuyển động được chốt theo từng tác vụ để dựng preview và video.
Chuyển động dùng trực tiếp file GIF đã tạo, chép nguyên file vào
`assets/characters/media/`; không chép từng PNG chuyển động vào cảnh.
`KitMedia` phát GIF theo timeline và di chuyển cả nhân vật bằng `x/y`.
Runtime giải mã GIF trong bộ nhớ để preview, tua và xuất video dùng cùng khung hình.

Với nhân vật giữ tư thế tĩnh, bước composition có thể gộp nhân vật và các đạo cụ
cố định thành một PNG nền trong 1536×1024, giữ nền cảnh riêng. Ảnh gốc của nhân vật
là chuẩn nhận diện; không tự thêm trang phục theo bối cảnh. Cụm đã duyệt được dùng
lại khi chỉ pan/zoom camera; đổi ảnh gốc, tư thế hoặc thiết kế đạo cụ sẽ tạo ảnh mới.
Các vật đã nằm trong cụm không được gen hay vẽ thêm bản sao. Cảnh đổi tư thế, trao
đồ hoặc có chuyển động độc lập vẫn dùng các lớp riêng và quy trình PNG/GIF hiện có.

Cài toolchain: `cd skills/render-engine/motion-canvas/toolchain && npm ci`.
Scene trả JSON `{"code":"...module TSX..."}`. Runtime ứng dụng quản lý seek,
font tiếng Việt, narration, preview và export. Ví dụ code-only nằm tại
`skills/render-engine/motion-canvas/examples/adapter.tsx`.

## Chạy ứng dụng

Cần Python 3.10+, Node.js 22+, Chrome, FFmpeg/ffprobe để render.

```bash
python3 -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python3 -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
```

Mở `http://127.0.0.1:8001`. Khi phát triển, chạy `npm run dev` trong `frontend/`;
Vite chuyển `/api` tới backend ở cổng 8001. `VIDEO_STORAGE_DIR` đổi nơi lưu dữ liệu
(mặc định `storage/`). API export sử dụng các preview có `snapshot.json` và ID
32 ký tự hex đã lưu; CLI bên dưới hỗ trợ mọi thư mục/tên preview hợp lệ.

Mặc định project lưu trạng thái bằng file. Để dùng Postgres và phục vụ nhiều user, xem
[docs/DATABASE.md](docs/DATABASE.md).

## Tích hợp giao diện riêng với backend

Luồng tạo video đầy đủ dùng `POST /api/videos`: backend tự tạo kịch bản, đồ họa,
audio, HTML preview và MP4. Giao diện có thể theo dõi toàn bộ màn hình bằng
`GET /api/projects/{project_id}/state`, gồm cả sửa phase và xuất lại độc lập.
Các API thành phần vẫn hoạt động để hỗ trợ màn hình duyệt kịch bản hoặc ảnh riêng.

| API | Mục đích | Input | Output |
| --- | --- | --- | --- |
| `GET /api/style-config` | Hiển thị nhóm chủ đề và phong cách | Không có | `{categories, styles}` |
| `GET /api/projects` | Mở lại các dự án đã lưu | Không có | `{projects: [...]}` |
| `POST /api/images` | Lưu ảnh đầu vào | `{projectId, number, kind, filename, dataUrl}`; `kind` là `reference` hoặc `illustration` | `{id, number, kind, sha256}` |
| `POST /api/videos` | Chạy toàn bộ pipeline | `{projectId, content, categoryId, styleId, images?: [{number, kind, imageId}], scriptId?}` | HTTP 202, tác vụ video có `id`, `status`, `stage` và các tác vụ con khi đã có |
| `GET /api/projects/{project_id}/state` | Theo dõi tác vụ và lấy kết quả hiện tại của dự án | Path `project_id`, cùng ID đã gửi khi tạo video/kịch bản | HTTP 200, `ProjectState` bên dưới; HTTP 404 nếu dự án chưa có dữ liệu trên server |
| `POST /api/videos/{video_id}/cancel` | Dừng pipeline | Path `video_id`; body `{}` | Tác vụ video sau yêu cầu dừng |
| `POST /api/exports` | Xuất lại từ preview hoàn chỉnh | `{snapshotId, config: {filename?, fps?: 30, quality?: "delivery"}}` | HTTP 202, tác vụ xuất; theo dõi bằng API trạng thái dự án |
| `GET /api/exports/{job_id}/file` | Phát hoặc tải MP4 | Path `job_id`; query `download=false` (mặc định) hoặc `true` | MP4 inline hoặc attachment; hỗ trợ HTTP Range để tua video |

Ví dụ trạng thái khi đang xuất lại video:

```json
{
  "projectId": "my-project",
  "activeTask": {
    "id": "11111111111111111111111111111111",
    "type": "export",
    "status": "running",
    "stage": "rendering",
    "progress": 42,
    "error": null
  },
  "activeTasks": [
    {
      "id": "11111111111111111111111111111111",
      "type": "export",
      "status": "running",
      "stage": "rendering",
      "progress": 42,
      "error": null
    }
  ],
  "video": null,
  "script": null,
  "graphics": null,
  "preview": null,
  "export": {
    "id": "11111111111111111111111111111111",
    "projectId": "my-project",
    "status": "running",
    "stage": "rendering",
    "progress": 42,
    "fileAvailable": false,
    "result": null
  },
  "lastSuccessfulExport": {
    "id": "22222222222222222222222222222222",
    "projectId": "my-project",
    "status": "succeeded",
    "fileAvailable": true,
    "result": {
      "videoUrl": "/api/exports/22222222222222222222222222222222/file",
      "downloadUrl": "/api/exports/22222222222222222222222222222222/file?download=true",
      "bytes": 123456
    }
  },
  "phaseEdit": null,
  "error": null
}
```

Các đối tượng tác vụ trong ví dụ được rút gọn. Quy tắc đọc `ProjectState`:

- `video`, `script`, `graphics`, `export` là lần tạo gần nhất của từng loại,
  hoặc `null`. Tác vụ lỗi/hủy vẫn được trả để giao diện hiển thị trạng thái.
  Lần tạo được chọn bằng `createdAt` (dữ liệu cũ dùng `updatedAt` nếu thiếu);
  tác vụ cũ cập nhật muộn không thay thế lần tạo mới hơn.
- `preview` là snapshot được công bố gần nhất, có thể mới hoàn thành một phần
  (`complete: false`). Snapshot đang được worker sửa nhưng chưa commit vào phiên
  sửa chưa xuất hiện ở đây. `phaseEdit` tóm tắt phiên sửa của snapshot đang xem,
  gồm `id`, `revision`, `status`, `stage`, `error`, `operation`, `tokenUsage`.
  Khi cần hội thoại chi tiết, dùng `GET /api/phase-edits/{id}`.
- `activeTasks` chứa các tác vụ `queued`, `running` hoặc `awaiting_confirmation`;
  các bước con của pipeline được đại diện bằng tác vụ `video` để tránh trùng lặp.
  `type` nhận `video`, `script`, `graphics`, `export`, `phase_edit`. Danh sách
  sắp theo thời điểm cập nhật giảm dần; `activeTask` là mục đầu hoặc `null`.
  Tiến độ từng bước của video nằm trong các đối tượng `script`, `graphics`, `export`.
- `export.fileAvailable` cho biết MP4 của lần xuất gần nhất còn đọc được và khác
  rỗng hay không. `result` chỉ chứa URL khi file sẵn sàng. `lastSuccessfulExport`
  là lần xuất thành công gần nhất còn file; giữ video này khi lần xuất mới đang
  chạy hoặc lỗi. Hai trường có thể cùng trỏ một tác vụ.
- `error` là lỗi của tác vụ độc lập được cập nhật gần nhất nếu tác vụ đó
  `failed`/`rejected` và không còn tác vụ hoạt động; từng tác vụ vẫn có `error` riêng.
  Tác vụ sửa kịch bản được theo dõi như `script`. Các phiên chat phong cách,
  kit và cải tiến Skill tiếp tục dùng API riêng của chúng.

Giao diện nên poll `/api/projects/{project_id}/state` khoảng 1,5 giây khi có tác vụ
hoạt động, và gọi lại sau mỗi thao tác tạo/sửa/xuất. Lưu ID tác vụ trả về từ POST
để biết yêu cầu nào vừa được tạo. Preview và MP4 tốt gần nhất có thể thuộc phiên
bản kịch bản cũ; so sánh `preview.scriptId` với `script.id`, và
`export.snapshotId`/`revision` với `preview.id`/`revision` trước khi hiển thị là
kết quả của phiên bản hiện tại. API chỉ đọc dữ liệu đã lưu, không khởi chạy worker.
Các tác vụ cập nhật độc lập; nếu thao tác ghi trả HTTP 409, đọc lại trạng thái
và revision mới nhất trước khi gửi lại.

Dùng `preview.phases[].url` cho iframe và `preview.phases[].audio.url` cho audio.
Các URL ảnh, HTML và MP4 là đường dẫn tương đối `/api/...`: giao diện ở domain
khác cần proxy `/api` về backend hoặc cấu hình CORS và ghép URL với địa chỉ backend.
Backend hiện chưa bật CORS. API mới có schema tại `/openapi.json` và `/docs`.
Helper TypeScript `getProjectState(projectId)` cùng kiểu `ProjectState` được cung
cấp trong `frontend/src/services.ts` và `frontend/src/types.ts` để tham khảo tích hợp.

Tương thích: `POST /api/previews` vẫn là alias của `POST /api/graphics`;
`GET /api/exports/{id}/video` và `/download` vẫn hoạt động. Ba đường dẫn này được
đánh dấu deprecated trong OpenAPI. MP4 mới trả URL `/file` và
`/file?download=true`; trạng thái dự án cũng chuẩn hóa URL của MP4 cũ sang dạng
này mà không sửa dữ liệu lịch sử. Các GET trạng thái tác vụ riêng vẫn giữ nguyên.
Export mới lưu thêm `projectId` để giữ liên kết dự án khi preview nguồn bị dọn.
Dữ liệu cũ được đối chiếu qua preview hoặc pipeline; export mất mọi liên kết có
ID dự án khôi phục `recovered-{snapshotId}`, giống thư viện dự án.

Kiểm thử tích hợp không gọi AI hoặc render video:

```bash
python3 -m unittest backend.test_project_state backend.test_api backend.test_projects backend.test_videos backend.test_script_revisions
```

## Từ văn bản đến kịch bản

Trong Studio, nhập văn bản hoặc nạp `.txt`/`.docx`, chọn phong cách đồ họa ở mục 2
rồi bấm **Tạo**. Không cần xác nhận ảnh hoặc bấm xuất video.
Backend phân loại nội dung (`general_script`, `visual_script`, `topic`, `detailed_script`,
`legacy`), sinh các cảnh, kiểm tra và sửa JSON khi cần, sau đó lưu
`storage/scripts/<ten-du-an>--<id>/input.txt`, `kich_ban.json`, `job.json` và
`token_usage.json`. Tên thư mục lấy từ tiêu đề kịch bản, chuyển thành chữ thường
không dấu và phân cách bằng dấu gạch ngang; ID giữ các lần tạo cùng tên riêng biệt.
Khi chưa có tiêu đề, tác vụ kịch bản tạm dùng thư mục `<id>` rồi đổi tên sau khi
tạo thành công. Kết quả đồ họa và các bản sửa cảnh dùng cùng quy tắc tại
`storage/previews/<ten-du-an>--<id>/`. API vẫn dùng ID 32 ký tự; dữ liệu cũ trong
thư mục `<id>` tiếp tục hoạt động. Giao diện theo dõi tiến độ và hiển thị các cảnh, lời đọc,
chú giải, cảnh báo và nguồn do model trả về. Nguồn này chưa được hệ thống xác
minh độc lập. Bước tạo kịch bản vẫn dùng chung logic độc lập với phong cách; pipeline dùng phong cách đã chọn cho các bước đồ họa sau đó.

Mô tả cảnh hoặc hành động có thể tạo video không audio (`visual_script`), ví dụ
“cảnh nhân vật @xeko chạy trong rừng từ trái sang phải, phía sau là một chú gấu
đen đuổi theo”. Có thể ghi rõ “không audio/không lời đọc” để tạo video im lặng.
Kịch bản chi tiết vẫn cần mục Hoạt ảnh/Diễn biến/Mô tả cho từng cảnh; mục Audio
là tùy chọn và có thể để trống. Cảnh không có lời đọc giữ `voiceover=""`, không
tạo giọng bằng VieNeu, và tính thời lượng theo hoạt ảnh cùng chữ trên màn hình.

Cấu hình dịch vụ văn bản trong `.env` hoặc biến môi trường:

```dotenv
CODEX_API_URL=http://127.0.0.1:8000/generate
CODEX_API_TOKEN=your-api-key
CODEX_MODEL=your-text-model
```

`plant_kurzge.py` cung cấp hàm `generate_script(content)` dùng chung cho backend;
module không có nội dung mẫu hoặc chế độ chạy độc lập.

Web gọi `POST /api/scripts` với `{projectId, content}` để tạo tác vụ và
`GET /api/scripts/<id>` để đọc trạng thái/kết quả. API key chỉ dùng ở backend.
Tác vụ chưa hoàn thành khi backend dừng sẽ được đánh dấu lỗi để tạo lại;
kịch bản đã lưu vẫn được giữ. API `/api/scripts` riêng vẫn kết thúc ở kịch bản JSON. Studio dùng `POST /api/videos`
với `{projectId, content, images, categoryId, styleId}` và theo dõi `GET /api/videos/<id>`
để chạy toàn bộ pipeline trên máy chủ. Metadata được lưu trong `storage/videos/<id>/`;
response gồm trạng thái pipeline và các tác vụ con `script`, `graphics`, `export`.
Tải lại trang hoặc chuyển dự án không làm gián đoạn pipeline. Bấm **Tạo** sau lỗi
sẽ tiếp tục những bước còn thiếu khi nội dung, ảnh và phong cách không đổi; lỗi ở
bước xuất MP4 không làm gọi lại AI tạo kịch bản hoặc ảnh.

Kiểm thử với dịch vụ AI giả lập (không tốn token):

```bash
python3 -m unittest backend.test_scripts backend.test_analysis
cd frontend
npm run build
npm run test:analysis
```

## Tạo audio thuyết minh bằng VieNeu

Module `backend/narration.py` được khôi phục từ `main`, dùng thư viện
`vieneu>=3.8.5,<4` chạy trên máy chủ. Sau khi cài `requirements.txt`, tạo audio
từ kịch bản có `voiceover` bằng CLI:

```bash
python3 generate_audio.py --input storage/scripts/TEN_DU_AN--ID_KICH_BAN/kich_ban.json --output storage/narration/ID_KICH_BAN
```

Thay `TEN_DU_AN--ID_KICH_BAN` bằng tên thư mục kịch bản thực tế và `ID_KICH_BAN`
bằng ID tác vụ. Lần chạy đầu, VieNeu cần tải model.
Chọn giọng bằng `VIENEU_VOICE` trong `.env` hoặc biến môi trường; mặc định là
`Hải Đăng`. Lệnh này chỉ tạo giọng đọc, không gọi dịch vụ AI văn bản hoặc ảnh.

Output gồm `assets/audio/*.wav`, metadata JSON và `kich_ban.json` đã gắn
`phase.audio`. Thời lượng cảnh và mốc hoạt ảnh được đồng bộ theo WAV thực tế;
mốc ảnh minh họa được lấy từ ranh giới các đoạn lời đọc. Kịch bản nguồn được giữ
nguyên. Dùng `--overwrite` để tạo lại trong cùng thư mục output.

Cache mặc định là `storage/audio_cache` (hoặc dưới `VIDEO_STORAGE_DIR`), có thể
đổi bằng `--cache`. Cùng lời đọc, giọng và phiên bản VieNeu sẽ dùng lại WAV;
cache lỗi sẽ được tạo lại. Module có thể gọi trực tiếp qua
`prepare_narration(script, output, cache, on_progress)` khi nối lại luồng đồ họa.
Studio tự tạo audio ở bước dựng animation sau khi hệ thống kiểm tra đủ PNG hợp lệ.
CLI trên vẫn dùng được để tạo audio riêng.

Kiểm thử audio dùng model giả và WAV cục bộ, không tải model:

```bash
python3 -m unittest backend.test_narration
```

## Cấu hình nhóm chủ đề và phong cách

Chỉnh `config/style_config.json` để thay đổi lựa chọn ở mục **Nhóm chủ đề &
phong cách đồ họa**:

- `categories`: ID, nhãn hiển thị và `allowed_styles` của từng nhóm chủ đề.
- `styles`: ID, tên, mô tả và đường dẫn tới `SKILL.md` / `style.json` của phong cách.
  `render_engine: "motion-canvas"` dùng engine 2D. Tên/phong cách ảnh không tự đổi engine.
  `preview_path` trỏ tới ảnh `preview_*.png` trong thư mục phong cách để hiển thị trên thẻ.
  Các đường dẫn tính từ thư mục gốc repository; `character-cartoon` trỏ tới
  `skills/styles/character-cartoon/`.
- `default_category`, `default_style`: lựa chọn mặc định; ID phải có trong danh sách
  tương ứng và phong cách phải được nhóm cho phép.

Khi thêm phong cách mới, đăng ký trong `styles`, thêm ID vào `allowed_styles` của
nhóm muốn hiển thị và tạo đủ hai file `SKILL.md`, `style.json` theo đường dẫn đã khai báo.
Nhóm `all_styles` (Tất cả) cần chứa mọi ID phong cách đã đăng ký.

Frontend tải catalog qua `GET /api/style-config` khi mở ứng dụng và khi quay lại cửa sổ.
Ảnh thẻ lấy qua `GET /api/styles/<id>/preview`; thêm/sửa style không cần build lại frontend.
Bản nháp trước đây chưa chọn phong cách sẽ nhận giá trị mặc định;
các ID phong cách cũ vẫn được giữ. Config đăng ký lựa chọn và đường dẫn phong cách;
Backend đọc các đường dẫn này để đưa đúng skill và preset vào prompt sinh ảnh
và animation; không dùng cấu hình template hoặc danh mục cũ của `main`.

## AI Style Studio

Bấm **Tạo phong cách mới** để chat bằng văn bản hoặc gửi ảnh JPG/PNG/WebP. Bản mới
chỉ có một lời chào và vùng preview trống. Style định nghĩa diện mạo, bảng màu và
nét vẽ. Khi lập kịch bản, AI tự chọn sinh PNG hoặc viết code cho từng vật thể
theo độ chi tiết và nhu cầu chuyển động; chữ, số và biểu đồ dùng code.

Mỗi lượt chat phân tích phong cách rồi sinh trực tiếp một **ảnh mẫu tĩnh 1920×1080**
qua `/generate-image`, có gửi kèm ảnh tham khảo. Studio không viết kịch bản mẫu,
không dựng HTML/animation và không cần biên dịch Motion Canvas hoặc Chrome.
AI giữ nội dung cảnh mẫu khi tinh chỉnh phong cách. **Tạo lại** sinh một ảnh biến thể khác.
Đóng Studio không hủy tác vụ đang chạy; mở lại
hoặc tải lại trang tiếp tục bản nháp của dự án. **Bắt đầu phong cách khác** tạo một
cuộc chat mới. Mỗi phong cách nhận tối đa 5 ảnh, 5 MB/ảnh, 20 MB tổng sau chuẩn hóa.
Ảnh tham khảo được kiểm tra, giới hạn 32 triệu pixel và thu nhỏ tối đa 2048 px/cạnh.

**Lưu phong cách** chỉ hoạt động khi revision hiện tại đã dựng và kiểm tra thành công.
Backend tạo `skills/styles/<id>/` gồm `SKILL.md`, `style.json`, `preview_style.png`,
`studio.json`, `preview/` và ảnh tham khảo nếu có. Ảnh thẻ lấy từ ảnh mẫu tĩnh.
Ảnh mẫu được kiểm tra PNG, kích thước và hash gắn với thiết kế trước khi lưu.
Các quy tắc chuyển động vẫn dùng khi tạo video; AI chọn PNG/code riêng cho từng
vật thể trong kịch bản. Ảnh mẫu luôn được sinh bằng API ảnh. Bản nháp animation cũ vẫn mở và lưu được.
Config được cập nhật cho nhóm hiện tại và “Tất cả”, frontend tự chọn style vừa lưu.
Nút **Chỉnh sửa** trên thẻ chỉ áp dụng cho style tự tạo; sửa giữ ID và tăng revision.
Style đang sửa chưa ảnh hưởng đến bản dùng chung cho tới khi lưu.

Hội thoại và mọi revision preview nằm trong `storage/style_drafts/`. Backend dùng
worker riêng cho AI, lưu lỗi nếu tiến trình bị dừng và giữ preview thành công trước đó.
Cập nhật thư mục/config dùng staging, khóa ghi và journal để khôi phục nếu bị gián đoạn.
Tác vụ video chụp context phong cách lúc nhận yêu cầu và dùng xuyên suốt pipeline;
preview cũ vẫn giữ phiên bản của nó và được đánh dấu cần cập nhật sau khi style đổi.

API chính:

- `POST /api/style-drafts`: `{projectId, categoryId, sourceStyleId?, fresh?}`; mặc định tiếp tục bản nháp.
- `GET /api/style-drafts/<id>`: hội thoại, revision, thiết kế, preview, tiến trình và lỗi.
- `POST /api/style-drafts/<id>/messages`: `{revision, text, images: [{filename, dataUrl}]}`.
- `POST /api/style-drafts/<id>/regenerate`: `{revision}`.
- `POST /api/style-drafts/<id>/name`: `{revision, name}`.
- `POST /api/style-drafts/<id>/save`: `{revision, name, baseStyleRevision}`; dùng `null` cho style mới, hoặc phiên bản gốc trả về trong bản nháp để phát hiện ghi đè từ tab khác.

Request lỗi revision hoặc hai phiên cùng lưu một style trả HTTP 409.
`codex_server /generate` cần bản hỗ trợ `reference_images?: string[]` (PNG data URL),
được chuyển thành file ảnh đính kèm thật cho Codex. Request chỉ có `{prompt, model}`
vẫn tương thích. Sau khi cập nhật `codex_server`, khởi động lại dịch vụ đó để nhận API mới.

Kiểm tra bằng AI giả lập, luồng sinh ảnh và Chrome thật:

```bash
python3 -m unittest backend.test_style_studio
cd frontend
npm test
npm run build
npm run test:styles
```

Kịch bản `test:styles` chạy backend/config/thư mục style trong vùng tạm, không ghi style
vào catalog thật và không gọi AI trả phí. Nó kiểm tra chat, đóng/mở trong lúc dựng,
playback, lưu/chọn/tải lại/chỉnh sửa, gửi ảnh, Hybrid, tạo lại và bắt đầu bản nháp mới.

### Bộ kit nhân vật & đồ vật

Mọi phong cách đồ họa dùng chung một thư viện nhân vật và đồ vật giữa các dự án,
giữ lại sau khi tải lại trang hoặc khởi động lại máy chủ. Đổi phong cách không đổi
nhân vật đang chọn, lịch sử chat hoặc danh sách gợi ý `@tên`. Người dùng có thể tải
nhiều ảnh PNG, JPG, SVG, WEBP (tối đa 5 MB/ảnh), xem ảnh và đổi tên. Hiện chỉ có mục **Tất cả**.
Ảnh tải ở tab **Tải kit có sẵn** lưu tại
`skills/templates/character_kits/<ten-anh-khong-dau>/`, gồm ảnh gốc `original.<định dạng>`
và thông tin `image.json`. Vị trí này độc lập với `VIDEO_STORAGE_DIR`.
Nhân vật tải lên mới có thư mục theo tên ảnh không dấu, viết thường và ngăn cách
bằng dấu gạch ngang, ví dụ `Gấu Nâu.png` → `gau-nau/`. Trùng tên thêm `-2`, `-3`…
API vẫn dùng ID cố định; tên thư mục không đổi khi đổi tên hiển thị. Các thư mục
ID cũ tiếp tục dùng được. Thư viện không chia theo style. Khi khởi động, hệ thống
tự chuyển thư mục `style_kits/<style_id>/<kit_id>/` và cache xử lý cũ sang cấu trúc
chung, giữ nguyên ảnh và lịch sử, cập nhật metadata rồi dựng lại chỉ mục. Trùng ID
sẽ dừng chuyển đổi trước khi di chuyển dữ liệu, không ghi đè. URL theo style cũ vẫn
đọc được nhờ danh sách alias lưu trong `character_kits/legacy_styles.json`.
API `/api/styles/<style_id>/...` vẫn tương thích và trả cùng thư viện cho mọi style, gồm cả `shared`. Đổi tên hoặc xóa một kit áp dụng cho mọi style.
SVG được kiểm tra để loại mã thực thi và phục vụ với chính sách nội dung hạn chế.
Tab **Tạo kit bằng AI** dùng pipeline `backend/character_kit/` trong server chính: chọn
ảnh nhân vật (hoặc tải mới) rồi gửi mô tả trong chat để tạo/chỉnh tư thế và bộ
hành động. Luồng chính không có bước tạo dáng chuẩn hoặc tải ảnh góc bổ sung.
AI nhận PNG/JPG/WEBP tĩnh; SVG và đồ vật riêng
vẫn được tải vào thư viện thông thường. Nhân vật giữ nét vẽ theo ảnh đầu vào khi
dùng ở bất kỳ phong cách nào. Chọn **Dựa trên** hoặc một khung hình đã lưu để chỉnh
tiếp. Chuyển động hỗ trợ phát/dừng, phát lại và lặp theo yêu cầu.

Ở tab AI, ảnh tham chiếu được lưu vào thư viện ngay khi tải lên. Khi gửi ảnh lên máy chủ,
thư viện **Kit do AI tạo** lưu ảnh gốc cùng `ai.json` và cấu hình nhân vật trong
thư mục nhân vật, đồng thời thêm tên vào danh sách gợi ý `@`. Nhân vật chỉ có ảnh gốc
vẫn gọi được bằng `@`; tư thế/hành động đầu tiên được tạo khi cần dựng video.
Các kết quả AI đã hoàn tất kiểm tra, gồm cả bản `needs_revision`, được bổ sung
vào cùng nhân vật. Nếu metadata thư viện bị thiếu, máy chủ khôi phục từ dữ liệu
tham chiếu và kết quả còn lưu trong thư mục xử lý.

Dữ liệu phục vụ xử lý/chạy tiếp (ảnh tham chiếu, cache, `job.json`, `chat.json`,
`chat_requests/`) nằm riêng tại
`VIDEO_STORAGE_DIR/character_kit_requests/<ten-anh-khong-dau>/`, được xóa cùng kit.
Kit đã lưu vẫn mở và chỉnh tiếp được khi cache xử lý bị xóa, dùng kết quả đã tạo
làm tham chiếu. `kit/character_presets.json` trong thư viện lưu ảnh tư thế hoàn chỉnh trong `presets`
và bộ hành động trong `animations`; kết quả đầu tiên làm preset mặc định.
Đường dẫn đều tương đối với `kit/`. AI viết mô tả tiếng Việt cho tư thế, toàn bộ hành động và từng khung
ngay trong lượt lập kế hoạch. Kết quả giữ `status`, kể cả `needs_revision`, để xem
và chỉnh tiếp. Lượt đầu phân tích nhận diện từ ảnh nguồn, lập kế hoạch theo mô tả,
sinh một ảnh tư thế hoặc sprite sheet rồi kiểm tra; không sinh ảnh tham chiếu
trung gian. Các lượt sau dùng lại phân tích nhận diện. Sprite và manifest được
lưu cùng kết quả; báo cáo và cache xử lý nằm riêng ngoài thư viện.
Trong luồng chính, mỗi kết quả chuyển động được ghép thành một GIF trong suốt
(`previews/animations/<turn>/animation.gif`) từ các khung đã kiểm tra, không gọi AI thêm.
Chat chỉ hiển thị một ảnh GIF tự phát, không có bộ phát khung hoặc bảng hành động trùng lặp;
thumbnail và đường dẫn ảnh của kit cũng dùng GIF. GIF xem trước luôn phát lặp;
cấu hình vẫn giữ loại hành động lặp hay một lần cho các bước xử lý khác.
Các ảnh khung PNG và config vẫn lưu để chỉnh tiếp.
Khi dựng video có nhân vật kit, `character_composition.json` lưu kế hoạch đồ vật
theo từng cue trước khi sinh PNG. Điện thoại, sách, bản đồ hoặc ô đang cầm được
vẽ cùng nhân vật; chữ, thông báo và sơ đồ thuộc lớp code riêng. Vật đỡ đã có trong
nền được dùng làm tham chiếu tiếp xúc. Cụm nhân vật cùng ghế/giường chỉ dùng khi
cố định qua cả đoạn và nền không chứa vật đỡ đó. Kịch bản gốc, lời đọc và các kết
quả kit cũ được giữ nguyên; cache chỉ tái dùng khi hợp đồng đồ vật và tư thế phù hợp.
Quyền vẽ đồ vật trong `interactions` dùng khoảng 0–1 của cue, không đổi khi căn lời
đọc. Lớp code dùng `actor().sceneOpacity("OBJECT_ID")` để tránh vẽ trùng ở mốc
nhặt, đặt hoặc cất đồ, kể cả khi tua. AI duyệt theo độ dễ hiểu của hành động;
nhịp bấm chưa rõ hoàn hảo và nhiễu alpha dưới 32/255 ở mép chỉ là cảnh báo.
Luồng xem trước riêng của experiments giữ nguyên.
Thư viện **Kit do AI tạo** hiển thị từng kết quả thành một thẻ riêng: ảnh tĩnh là
một thẻ PNG, mỗi chuyển động là một thẻ GIF; không đưa từng khung chuyển động
thành các thẻ riêng. Mở một thẻ để tiếp tục hội thoại với kết quả đó làm tham chiếu.
Tên thẻ và lựa chọn xóa khỏi thư viện được lưu riêng trong `outputs.json`;
xóa một thẻ vẫn giữ các kết quả khác và lịch sử hội thoại của nhân vật.
Ảnh mẫu trong hội thoại dùng đường dẫn ảnh nguồn riêng, giữ nguyên sau khi AI
tạo kết quả hoặc khi chọn một thẻ kết quả để chỉnh tiếp.
Thumbnail căn giữa vùng có nhân vật thay vì toàn bộ canvas trong suốt để ảnh tĩnh
và GIF có kích thước hiển thị đồng đều. GIF dùng vùng bao chung của toàn bộ chu kỳ,
giữ nguyên một mức thu phóng cho mọi khung; file kết quả và ảnh mẫu không bị thay đổi.
Giao diện thư viện nhóm các thẻ theo nhân vật; mỗi nhóm tách **Tư thế PNG** và
**Chuyển động GIF**. Có bộ lọc theo nhân vật, loại kết quả và tìm tên/hành động
không phân biệt dấu tiếng Việt. Bộ lọc thư viện không đổi nhân vật đang chat.
Thư viện có một `character_kits/index.json` chung, dựng lại được từ config.

Hàng đợi xử lý tuần tự; đóng trang không hủy công việc. Sau restart, lượt đang
chạy được đánh dấu gián đoạn và có thể bấm **Tạo lại** để dùng cache cùng lượt. Không
đổi tên hoặc xóa nhân vật khi đang xử lý. Lựa chọn nhân vật được nhớ chung
trên trình duyệt cho mọi style. Trong văn bản tạo kịch bản và yêu cầu sửa cảnh, `@tên_nhân_vật`
chọn kit trong thư viện dùng chung. Mỗi cảnh khai báo tư thế PNG hoặc hành động GIF bằng mô tả,
góc nhìn và khoảng thời gian. Hệ thống đối chiếu `presets`/`animations` theo ý nghĩa;
kết quả đạt `review_passed` được chép vào preview và phát theo timeline. Mục chưa có
được tạo từ `source.png`, kiểm tra rồi lưu về thư viện. Mục `needs_revision` và kit
thiếu ảnh gốc sẽ dừng dựng với thông báo cần sửa/bổ sung. Lượt tạo mới không ghép
ảnh bộ phận. Không tự nhập các lần chạy cũ trong thư mục
experiments.

- `GET /api/styles/<style_id>/kits`: danh sách ảnh tải ở tab **Tải kit có sẵn**.
- `GET /api/styles/<style_id>/kits?origin=ai`: chỉ các kit do AI tạo, thumbnail là kết quả sinh ra.
- `POST /api/styles/<style_id>/kit-references`: lưu ảnh tham chiếu và đăng ký
  nhân vật vào thư viện dùng chung, dùng được ngay bằng `@tên`.
- `POST /api/styles/<style_id>/kits`: tải một ảnh bằng `{filename, dataUrl}`.
- `POST /api/styles/<style_id>/kits/<kit_id>/name`: đổi tên bằng `{name}`.
- `GET /api/styles/<style_id>/kits/<kit_id>/image`: xem ảnh.
- `POST /api/styles/<style_id>/kits/<kit_id>/delete`: xóa tài nguyên cùng dữ liệu kit.
- `GET /api/styles/<style_id>/kits/<kit_id>`: trạng thái, hội thoại và kết quả.
- `POST .../<kit_id>/chat`: gửi mô tả trực tiếp sau khi tải ảnh, nhận `{text, basePresetId}`;
  `basePresetId` có thể null. Không cần khởi tạo hoặc tạo dáng chuẩn trước.
- `POST .../<kit_id>/resume`: chạy tiếp lượt lỗi hoặc gián đoạn, giữ nguyên ID lượt.
- `GET .../<kit_id>/files/<path>`: đọc ảnh/config/manifest kết quả được phép;
  cache, prompt và dữ liệu nội bộ không được phục vụ.

Kiểm thử API: `python3 -m unittest backend.test_style_kits`. Kiểm thử tải ảnh,
đổi tên, lưu lại, dùng chung giữa các phong cách và giao diện di động: `cd frontend && npm run test:kits`
(cần build frontend và Chrome, không gọi AI).
Kiểm thử giữ nhân vật, bản nháp chat và tác vụ đang chạy khi đổi style:
`cd frontend && npm run test:kit-sharing` (AI giả lập).
Kiểm thử tích hợp AI giả lập: `python3 -m unittest backend.test_character_kit_studio`;
kiểm thử pipeline tạo ảnh/chuyển động: `python3 -m unittest discover -s backend/character_kit -t . -q`;
kiểm thử giao diện tải ảnh rồi chat trực tiếp, tham chiếu, chuyển động, chạy tiếp và di động:
`cd frontend && npm run test:kit-ai`.

## Từ kịch bản đến PNG thành phần và HTML animation

### Quy trình chung cho mọi style

Kịch bản → thiết kế diễn xuất và bố cục → chia lớp → sinh PNG cần thiết → ghép cảnh Motion Canvas →
kiểm tra Chrome → đồng bộ preview và xuất MP4. Luồng một lần bấm không dừng duyệt
ảnh; API đồ họa vẫn hỗ trợ duyệt PNG riêng khi yêu cầu `previewOnly`.

Trong lượt viết kịch bản, LLM xác định diễn xuất, nhịp chuyển động, điểm tựa và
máy quay trước khi chia lớp. Các phase có cùng `scene_design.shot_id` dùng chung
bố cục và tài nguyên cố định. Đổi mã khi đổi góc nhìn hoặc cách dàn cảnh.
Nếu cue đã khai báo đủ `interactions` và `continuity`, hệ thống kiểm tra trực tiếp
quyền vẽ đạo cụ mà không cần gọi thêm AI lập kế hoạch.

Một kit giữ nguyên một tư thế có thể cùng đạo cụ và nền sinh mới tạo thành một
ảnh duy nhất. Hệ thống dùng ảnh gốc của kit, kiểm duyệt ảnh gộp và hiển thị qua
`KitMedia`. Ảnh gộp thuộc preview, không trở thành preset dùng chung. Khi kit
diễn xuất, ảnh tham chiếu điểm tựa được chọn theo phase và dùng ở bước lập
kế hoạch. Nếu bước này phát hiện chủ thể bị vẽ trùng, hệ thống thử sinh lại
ảnh tham chiếu một lần. Ảnh tải lên được giữ nguyên.

Mỗi phase có thể có `scene_design`: `camera` (framing/orientation/elevation),
`lighting`, `layout`, `contacts` và `layers`. Mỗi layer nêu `id`, `asset_ids`,
`render_mode` và `description`. Đây là dữ liệu nội bộ; cách nhập và sửa kịch bản
không đổi. Kịch bản cũ không có trường này vẫn được hỗ trợ, không gọi AI để chuyển đổi.
`camera.view` cũ được giữ; góc máy thực tế nằm trong `camera.detail`/`scene_design.camera`.
Các vùng minh họa tĩnh có thể gộp thành một PNG, kể cả toàn cảnh khi phù hợp;
phần cần điều khiển riêng, chữ, biểu đồ và ảnh tải lên giữ lớp độc lập.

Mỗi asset khai báo `render_mode: "png" | "code"` và `render_reason`.
`image_size: [width,height]` tùy chọn cho ảnh, đủ độ phân giải khi zoom.
Tách các đối tượng/bộ phận cần chuyển động riêng; giữ bảng màu, độ mảnh nét,
tỷ lệ, góc nhìn và điểm neo qua các pose. Không tạo chữ hoặc biểu đồ thành ảnh.
AI chọn phương pháp riêng cho từng asset ở mọi style, gồm Art Line và Data
Visualization. Nhân vật cần diễn hoạt khớp dùng geometry có khớp trong code;
PNG nhân vật dùng được cho ảnh tĩnh, đổi biểu cảm và chuyển cảnh trình bày.
Ảnh tải lên giữ vai trò đã chỉ định. Nhân vật mẫu giữ nhận diện và tham chiếu preset cho ảnh tĩnh.
Kịch bản cũ thiếu render_mode giữ mặc định code cho effect/ui, PNG cho loại khác.
Nhân vật PNG cần diễn hoạt khớp được chuyển sang code trong cảnh cần chuyển động;
đổi biểu cảm không ép những cảnh còn lại đổi phương pháp. `render_plan` ghi phương
pháp hiệu lực và lý do chuyển đổi theo từng cảnh. Các biến thể góc máy có ID/cache
riêng và dùng ảnh đầu của cùng asset làm tham chiếu nhận diện khi sinh biến thể;
tạo lại kịch bản để AI đánh giá lại từng vật thể.

Hành động có thể ghi `motion: "expression" | "articulated" | "rigid" | "presentation"`:
đổi biểu cảm, cử động khớp/biến dạng, chuyển động nguyên khối, hoặc hiệu ứng trình bày. Nếu
không có trường này, renderer suy ra từ loại action và category. Đi bộ/cúi/ngồi
cần các bước chuẩn bị, tiếp xúc và kết thúc; `morph` là hai đầu tư thế để diễn
hoạt trung gian, không còn mặc định mờ chuyển hai ảnh toàn thân. `presentation`
dành cho chuyển cảnh/nhãn, không dùng để thay hành động vật lý. `via: [{...}]`
tùy chọn khai báo trạng thái trung gian, cách đều trong khoảng start/end; kiểm tra
vẫn lấy mẫu trạng thái giữa khi from/to giống nhau. Cảnh đứng yên không bị ép chuyển động.

Ảnh kiểm tra trước/trong/sau hành động nằm trong `checks/phase_N/attempt_K/`;
`phase_N.check.json` có `reviewFrames`, `motionReports` và trạng thái đánh giá bằng mắt.
`phase_N.decisions.json` ghi phương pháp, fallback và trạng thái ảnh tham chiếu.
Kiểm tra chuyển động biểu cảm nhận biết ảnh đổi nội dung pixel hoặc geometry;
không thay cho kiểm tra thẩm mỹ hay chứng minh mọi tiếp xúc cơ thể chính xác.

Tùy chọn gửi ảnh tổng hợp asset có nhãn ID ngay trong lần gọi viết TSX mặc định tắt.
Nếu endpoint/model hỗ trợ ảnh trong yêu cầu văn bản, đặt cả hai biến trong `.env`
rồi khởi động lại backend:

```dotenv
CODEX_SUPPORTS_REFERENCE_IMAGES=1
MOTION_CANVAS_REFERENCE_IMAGES=1
```

Chỉ bật biến hỗ trợ sau khi xác nhận endpoint/model có nhận `reference_images`.
Ảnh tổng hợp tối đa 24 thumbnail được lưu tại `checks/phase_N_assets.png`; có thêm
chi phí input ảnh trong cùng lượt gọi, không thêm lượt AI. Khi tắt hoặc adapter
không hỗ trợ, renderer dùng metadata kích thước, alpha bounds và điểm neo.

- **Art Line** giữ nét mực mảnh, nền giấy sáng và điểm màu nhẹ. Toàn bộ
  kiến trúc, cây cối, nhân vật, đồ vật và chữ được dựng bằng Motion Canvas.
  ID `art-svg` được giữ để tương thích lựa chọn đã lưu, không chọn engine SVG.
- **Character Cartoon** tiếp tục dùng kit nhân vật và preset theo biểu cảm.
  PNG của cùng một preset dùng chung qua các phase; code dựng hiệu ứng và nhãn.
- **Data Visualization** dựng chart, nhãn, số và mọi minh họa phụ bằng Motion
  Canvas. Không gọi dịch vụ sinh ảnh.

`png_assets.json` lưu đường dẫn, SHA-256, kích thước, alpha bounds của ảnh.
`asset_previews.json` phục vụ danh sách ảnh theo phase. Scene chỉ nhận ảnh qua
`import {asset} from '@flip/assets'` và `<Img src={asset("ID")}/>`. Compiler nhúng
PNG đã kiểm tra vào bundle tự chứa; không cho scene nạp URL hoặc viết SVG.
Runtime chờ ảnh và font sẵn sàng trước `previewReady`; seek/replay dùng cùng
bundle như khi xuất video. Ảnh minh họa theo lời đọc được vẽ vào canvas đúng cue.

Mỗi phase lưu `.tsx`, `.scene.json`, `.check.json`, `.html` và bundle có hash.
Thử lại dùng PNG/cảnh hợp lệ trong tác vụ; thay source, ảnh hoặc bundle làm cache
mất hiệu lực. Wrapper HTML bị sửa được sao lưu trước khi phục hồi từ dữ liệu đã
kiểm tra. Preview SVG cũ không được dựng lại; tạo đồ họa mới để chuyển renderer.
Các chỉnh sửa danh sách ảnh trong `preview_edits.json` vẫn được giữ theo revision.

Cấu hình ảnh dùng chung `.env` với dịch vụ văn bản:

```dotenv
IMAGE_API_BASE_URL=http://127.0.0.1:8000/generate-image
IMAGE_API_KEY=your-codex-server-token
IMAGE_MODEL=your-codex-model
IMAGE_QUALITY=medium
IMAGE_MAX_WORKERS=10
VIENEU_VOICE=Hải Đăng
```

`IMAGE_MAX_WORKERS` nhận số nguyên dương, mặc định là 3 khi bỏ trống cấu hình
khỏi môi trường và `.env`. Đặt 1 để xử lý tuần tự. Với giá trị 10, mỗi lượt dựng
preview hoặc duyệt ảnh xử lý tối đa 10 ảnh PNG độc lập cùng lúc. Nếu chỉ có
4 đối tượng, hàng đợi dùng tối đa 4 luồng.

Khi API sinh ảnh trả HTTP 429, 502 hoặc 503, hàng đợi giảm một nửa số yêu cầu
đồng thời (tối thiểu 1) và thử lại ảnh lỗi tối đa 2 lần. Thời gian chờ lần lượt
là 2 và 4 giây, hoặc lâu hơn theo `Retry-After` của máy chủ. Sau mỗi 3 yêu cầu
sinh ảnh thành công liên tiếp ở mức tải mới, hàng đợi tăng thêm 1 luồng đến
giới hạn đã cấu hình.

Các tư thế và góc nhìn của cùng đối tượng chờ ảnh gốc
làm tham chiếu. Tiến độ cập nhật theo ảnh hoàn thành, thứ tự lớp theo kịch bản.
Mỗi lượt dựng mới có mã riêng trong yêu cầu sinh ảnh nền và đạo cụ để tách
cache trên máy chủ. **Thử lại** hoặc `--resume` dùng lại mã và các PNG hợp lệ
của lượt đó. Nhân vật `@` tiếp tục dùng thư viện kit đã duyệt.

`IMAGE_API_KEY` phải trùng `CODEX_API_TOKEN` của `codex_server`; `IMAGE_MODEL`
là model Codex gửi cho server. Nếu bỏ các biến ảnh, backend suy ra `/generate-image` từ `CODEX_API_URL` và
dùng `CODEX_API_TOKEN`, `CODEX_MODEL`. `CODEX_IMAGE_API_URL` được hỗ trợ như tên
cũ của URL ảnh. Server ảnh nhận `{prompt, model, reference_images?, size?, quality?, transparent?}` và trả
`{success: true, data: [{b64_json: "..."}]}` với PNG thật. `reference_images`
là các PNG data URL; một yêu cầu tạo ảnh có thể dùng tối đa **5 ảnh** tham chiếu.
Ảnh mới được kiểm tra và resize bằng Python/Pillow; chỉ lưu thêm `*.source.png`
khi việc resize tại client tạo ra bản khác với response. PNG đã thành công từ tác vụ cũ được giữ nguyên và tiếp tục
được tái sử dụng qua hash recipe cũ, dù prompt mới ngắn hơn. Backend không tự xóa nền. Sprite phải có alpha
trong suốt thật; ảnh không hợp lệ làm tác vụ báo lỗi để kiểm tra lại.

Các API thành phần bên dưới vẫn hỗ trợ luồng duyệt ảnh thủ công cho các client riêng.
Studio gọi `/api/videos` và tự điều phối chúng, không cần người dùng thao tác từng bước:

- `POST /api/graphics` với `{projectId, scriptId, categoryId, styleId, previewOnly: true}`.
  `POST /api/previews` là alias, nhận cùng payload từ kịch bản đã lưu.
- `GET /api/graphics/<id>` theo dõi tiến độ, ảnh đã có và trạng thái
  `awaiting_confirmation`; trả thêm `result` với các phase đã kiểm tra ngay khi còn đang dựng.
- `POST /api/graphics/<id>/confirm` chỉ bắt đầu animation sau khi đủ ảnh hợp lệ.
- `GET /api/previews/<id>` trả các phase đã sẵn sàng; `complete: false` và `totalPhases`
  cho biết preview chưa hoàn tất. Chỉ xuất MP4 khi có snapshot đầy đủ.

Tác vụ đang chạy không bị tạo trùng. Khi lỗi, ảnh đã duyệt, WAV và các phase hợp lệ
vẫn được giữ; lần thử lại tiếp tục từ PNG hợp lệ trong cùng thư mục tác vụ. Các phase đã kiểm tra
được lưu trong `preview.json` để tiếp tục xem; `snapshot.json` chỉ được công bố khi hoàn tất toàn bộ. Khi server
khởi động lại, tác vụ đang chạy được đánh dấu lỗi, ảnh đang chờ duyệt vẫn được giữ.

Pipeline ảnh: `flip_html` → `codex_server /generate-image` → `codex app-server`
của Codex CLI đã đăng nhập → tool sinh ảnh. Server nằm ở dự án **`../codex_server`**
(port 8000); không cần OpenAI API key riêng. Khi sửa code hoặc cấu hình dịch vụ,
cần khởi động lại dịch vụ tương ứng. Mỗi ảnh dùng thread tạm mới,
reasoning `low`, không shell/web/apps/skill
workflow; server ngắt khi đạt ngân sách mặc định 3 bước model. Resize, copy, đặt tên,
giải mã PNG, kiểm tra kích thước và alpha đều chạy bằng Python/Pillow. Server lưu
response thành công vào cache bền vững để retry không gọi sinh ảnh thêm lần nữa.

`token_usage.json` và giao diện ghi ảnh preview cùng ảnh nhân vật tham chiếu của bước duyệt
vào `graphics`; PNG dùng dựng animation nằm trong `images`, tách khỏi `animation`. Số liệu gồm input
mới, cached input, output, tổng token, số bước model và số lần sinh ảnh quan sát
được. Số liệu không có được hiển thị là chưa biết. Cached input đã nằm trong input;
không cộng thêm vào tổng lần nữa. Snapshot usage tích lũy thay thế snapshot trước,
không cộng các snapshot. Số liệu lịch sử giữ nguyên mục đã ghi nhận vì thiếu event
để phân loại lại an toàn.

Prompt dựng animation gửi định nghĩa asset, metadata PNG có bounds alpha,
code TSX đã kiểm tra của cảnh tham chiếu và timeline đã đồng bộ lời đọc. Compiler
kiểm tra kiểu TypeScript; Chrome kiểm tra nội dung hiển thị và tính xác định khi
tua ngược/reload. Với hành động vật lý, scene có root `key="subject:ASSET_ID"`;
Chrome lấy mẫu trong khoảng thời gian action, so sánh geometry của các node
hiện diện liên tục và bỏ qua đổi opacity/màu. Cảnh chỉ mờ chuyển bị từ chối;
action articulated còn cần cử động bộ phận/geometry thay vì chỉ kéo nguyên root.
Kết quả nằm trong `motionReports` của `.check.json`; lỗi quay về vòng sửa cảnh
trước khi xuất bản. Chính sách chuyển động nằm trong runtime fingerprint để
cache cảnh cũ không được tái dùng sau khi đổi logic.
Việc kiểm tra thẩm mỹ và tiếp xúc cơ thể vẫn cần xem frame thật;
không xem một lần kiểm tra kỹ thuật là chứng nhận chất lượng hình ảnh.

CLI dùng chung phần dựng HTML và VieNeu, không chạy bước xem ảnh hoặc tự xuất MP4:

```bash
python3 generate_kurzge.py --script storage/kich_ban.json --output storage/previews/demo --style character-cartoon
python3 generate_kurzge.py --output storage/previews/demo --resume
```

## Render preview HTML

`render_hyperframes.py` chỉ dùng thư viện chuẩn Python; giữ runtime và audio
đã có trong preview. Cài `npm ci` trong `frontend/` để có GSAP cục bộ.

```bash
python3 render_hyperframes.py --input storage/previews/xeko_muoi --output videos/xeko_muoi.mp4
python3 render_hyperframes.py --input storage/previews/road_trip --output videos/road_trip.mp4 --prepare-only
python3 render_hyperframes.py --input preview/phase_2.html preview/phase_1.html --output videos/selected.mp4
```

Đầu vào là thư mục preview, playlist `index.html` hoặc từng phase HTML có
`window.renderAt(time)`. Script hỗ trợ Motion Canvas, PNG/sprite và HTML đã dựng.
Project HyperFrames mặc định nằm cạnh MP4 với hậu tố `_hyperframes`; project và
MP4 phải nằm ngoài thư mục nguồn. Preview gốc được giữ nguyên.

Mặc định chạy `npx --yes hyperframes@0.9.33` (lần đầu cần mạng). Có thể dùng
`--hyperframes-command hyperframes` nếu đã cài CLI, hoặc đặt `HYPERFRAMES_COMMAND`
cho backend. Script kiểm tra project, chụp giữa cảnh, render và xác minh MP4.
Video luôn xuất ở 30 FPS, chất lượng delivery; không có tùy chọn đổi FPS/chất lượng.
Dùng `--overwrite` để ghi đè MP4.
HyperFrames mặc định chạy một worker khi xuất để giảm RAM; thời gian xuất có thể dài hơn.

## Ảnh nhân vật trong tác vụ

Upload background trong mục **Ảnh minh họa**, rồi ghi trong phần **Hoạt ảnh**
của phase: `ảnh @image_1 dùng làm nền` (thay bằng đúng mã ảnh đã upload).
Ảnh xuất hiện suốt phase, phía sau nhân vật, giữ nguyên tỷ lệ và toàn bộ nội dung;
khoảng trống ngoài ảnh là màu trắng. Ảnh được dùng trực tiếp, không gọi AI vẽ lại.
Không cần gắn câu lệnh nền với cụm lời đọc. Ví dụ:

```text
Phase 1: Bác sĩ giới thiệu
Hoạt ảnh: Ảnh @image_1 dùng làm nền. Xeko mặc trang phục bác sĩ,
nét mặt trung tính, tay trái cầm bảng hồ sơ, tay phải giơ ngón trỏ để giải thích;
đứng ở góc trái dưới, phía trước ảnh nền.
Audio: Hôm nay chúng ta cùng tìm hiểu về các dịch bệnh.
```

Mỗi phase chọn một ảnh nền; phase tiếp theo muốn dùng lại thì ghi lại câu lệnh,
hoặc chọn mã ảnh khác để đổi nền. Với nội dung không chia phase, chỉ dẫn nền
áp dụng cho mọi phase được tạo. Ảnh minh họa hiển thị theo mốc lời đọc vẫn là
thẻ ở góc phải và có thể dùng đồng thời với nền.

Nhân vật trong thư viện kit có thể dùng ảnh gốc làm tham chiếu, các ảnh PNG tư thế
hoàn chỉnh và hoạt ảnh GIF. Kịch bản nhắc đến nhân vật bằng `@tên`; mỗi phase ghi
các cue tư thế hoặc chuyển động cùng khoảng thời gian. Bộ dựng dùng ảnh đã duyệt
trong thư viện hoặc tạo đầu ra mới theo yêu cầu và lưu hash từng khung hình.

## Kiểm thử

```bash
python3 -m unittest discover -s backend -p 'test_*.py' -v
cd frontend
npm test
npm run build
npm run test:exports
```

Các lệnh `test:analysis`, `test:graphics` kiểm tra kịch bản và preview bằng fixture cục bộ.
`test:exports` kiểm tra nút xuất MP4, cấu hình mặc định cố định, tiến độ, tải lại trang và thử lại
sau lỗi bằng API giả lập; không render video hoặc gọi dịch vụ AI.
Các kiểm thử không cần backend đang chạy. Ứng dụng tự tìm Chrome hoặc
Edge trên Windows, macOS và Linux; có thể đặt `CHROME_PATH` để chỉ định trình duyệt.
