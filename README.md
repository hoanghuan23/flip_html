# Flip HTML

Ứng dụng tạo video từ văn bản hoặc tài liệu. Backend FastAPI điều phối toàn bộ
pipeline:

`nội dung → kịch bản → ảnh/nhân vật → audio → HTML animation → MP4`

Frontend React/TypeScript cung cấp Studio để tạo, xem trước, chỉnh sửa và tải
video. Renderer dùng Motion Canvas, PNG và HyperFrames. API cũng có thể được
dùng bởi giao diện khác.

## Tính năng chính

- Tạo kịch bản và video bằng một nút **Tạo**.
- Theo dõi tiến độ khi tải lại trang hoặc chuyển dự án.
- Xem preview theo cảnh, xuất lại MP4 và tải video.
- Sửa kịch bản, chỉnh animation và cải tiến style.
- Tạo style riêng, dùng thư viện nhân vật/đồ vật chung và nhắc nhân vật bằng
  `@tên`.
- Lưu trạng thái bằng file hoặc PostgreSQL.

## Yêu cầu

- Python 3.10+
- Node.js 22+
- Chrome hoặc Chromium
- FFmpeg và `ffprobe`
- Dịch vụ AI tương thích với các endpoint được cấu hình trong `.env`

## Chạy local

```bash
python3 -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python3 -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
```

Mở <http://127.0.0.1:8001>. Khi phát triển frontend, chạy thêm:

```bash
cd frontend
npm run dev
```

Vite chuyển tiếp `/api` tới backend ở cổng `8001`.

## Cấu hình tối thiểu

Đặt trong `.env` hoặc biến môi trường. Có thể bỏ `AGENT_DATABASE_URL` để dùng
lưu trữ file mặc định trong `storage/`.

### Codex CLI trên Windows

Cài Codex CLI và chạy `codex login` bằng tài khoản Windows chạy backend. Sau đó
đặt cấu hình sau trong `.env` và khởi động lại FastAPI:

```dotenv
VIDEO_AI_BACKEND=codex-cli
CODEX_REASONING_EFFORT=medium
# CODEX_MODEL= tên model mà tài khoản Codex cho phép, hoặc để trống
# CODEX_CLI_PATH= đường dẫn codex.exe nếu chưa có trong PATH
```

Kịch bản dùng một tác vụ Codex riêng, gộp đánh giá đầu vào, sinh bản nháp và sửa lỗi.
Agent chỉ có công cụ đọc dữ liệu của job, sửa JSON và gọi validator Python; không có
shell hoặc plugin kế thừa. Python tiếp tục chuẩn hóa, tính thời lượng, tìm/lọc preset,
kiểm tra phong cách và quyết định kết quả hợp lệ. Các bước ảnh và animation nhận
kịch bản đã duyệt và tiếp tục dùng phiên dựng video hiện có. Luồng tạo ảnh dùng công
cụ tích hợp của Codex. FFmpeg, VieNeu, renderer và API Studio tiếp tục chạy ở backend `8001`.
Chế độ này dùng phiên đăng nhập local, hỗ trợ `low`, `medium`, `high` và không cần key cổng
`8000`. Khi để trống model hoặc effort, CLI lấy mặc định từ tài khoản và cấu hình Codex.
Khi chạy bộ kiểm thử dùng gateway HTTP giả lập, đặt `VIDEO_AI_BACKEND=http` trong môi trường lệnh kiểm thử.

Tác vụ **nghiên cứu nguồn** của Codex có hai công cụ host riêng: `research_search`
(tìm kiếm web qua Bing RSS) và `research_read` (đọc trang văn bản công khai, có phân trang).
Thread vẫn dùng `isolatedDynamicTools`, không kế thừa shell, filesystem hay plugin.
Chỉ URL đã đọc thành công mới được trả với `sources_reported`; lời trích đã đối chiếu
được chuyển sang planner, toàn bộ trang lưu trong `research_evidence.json` của tác vụ.
Mỗi lượt nghiên cứu giới hạn 24 lần gọi công cụ và 180 giây. URL nội bộ, URL kèm thông
tin đăng nhập và tài nguyên vượt 3 MiB bị từ chối; PDF cần bản HTML hoặc nguồn tương
đương đọc được. Bước ảnh, review, lookup và animation không nhận công cụ web này.
Backend HTTP giữ hợp đồng dịch vụ hiện có; khả năng tra cứu của backend đó do provider
HTTP cung cấp. Yêu cầu chỉ dùng nội dung đã cung cấp vẫn bỏ qua nghiên cứu ngoài.

Luồng kịch bản mới mặc định bật (`CODEX_SCRIPT_AGENT=1`) và kiểm tra schema CLI cục bộ
trước khi chạy. CLI phải hỗ trợ `dynamicTools` và `isolatedDynamicTools`; nếu chưa hỗ trợ,
hệ thống báo lỗi rõ ràng. Có thể đặt `CODEX_SCRIPT_AGENT=0` để chủ động dùng luồng cũ.
`SCRIPT_DETAILED_SINGLE_CALL` tiếp tục điều khiển nhánh gộp của planner cũ; luồng agent
mới gộp phân tích và tạo bản nháp trong cùng tác vụ.
`CODEX_SCRIPT_MAX_TOOL_CALLS` mặc định là 80 và `CODEX_SCRIPT_MAX_VALIDATIONS` mặc định
là 4 khi cho phép sửa lỗi. Giới hạn thời gian dùng `CODEX_CLI_TIMEOUT_SECONDS` như trước.
Đổi cấu hình cần khởi động lại backend.

Mỗi job lưu `script_agent_candidate.json`, `script_agent_report.json` và
`script_agent_events.jsonl` để xem candidate, lỗi Python, phiên bản và hoạt động công cụ.
Khi lệch thời lượng yêu cầu, report có `timing` với thời gian lời nói, đọc chữ và
mốc hình ảnh của từng cảnh để sửa đúng phần đang giữ cảnh dài. Python giữ `duration`
hiện có; rút lời thoại cần điều chỉnh cả `duration` và các mốc hình ảnh liên quan.
Thông báo hết lượt kiểm tra kèm lỗi và phiên bản đã kiểm tra gần nhất.
Log sự kiện chỉ ghi metadata/kích thước/fingerprint, không ghi suy luận nội bộ hoặc
thông tin đăng nhập. Usage phân biệt tác vụ với số vòng kiểm tra/sửa; bước model chưa
đo được vẫn để thiếu dữ liệu, không suy ra từ số thông báo token.

### Dịch vụ AI HTTP

Dùng `VIDEO_AI_BACKEND=http` cho dịch vụ AI HTTP hiện có và triển khai Docker:

```dotenv
CODEX_API_URL=http://127.0.0.1:8000/generate
CODEX_API_TOKEN=your-api-key
CODEX_MODEL=your-text-model

# Tùy chọn, mặc định suy ra từ CODEX_API_URL
IMAGE_API_BASE_URL=http://127.0.0.1:8000/generate-image
IMAGE_API_KEY=your-api-key
IMAGE_MODEL=your-image-model
VIENEU_VOICE=Hải Đăng

# Dùng PostgreSQL thay cho lưu trữ file
AGENT_DATABASE_URL=postgresql://user:password@host:5432/agent_gen_video_animation
```

`VIDEO_STORAGE_DIR` đổi thư mục lưu media. Cấu hình PostgreSQL và migration xem
[docs/DATABASE.md](docs/DATABASE.md). Cách chạy bằng Docker Compose xem
[docs/DOCKER.md](docs/DOCKER.md).

## Sử dụng Studio

1. Nhập văn bản hoặc tải `.txt`/`.md`/`.markdown`/`.docx`.
2. Chọn nhóm chủ đề và style ở mục 2.
3. Tải ảnh tham chiếu nếu cần rồi bấm **Tạo**.
4. Xem preview, chỉnh kịch bản hoặc animation nếu cần.
5. Bấm **Xuất video** để tạo MP4 và tải xuống.

Có thể nhập **tài liệu nguồn + yêu cầu chuyển thể**, ví dụ bài báo, báo cáo hoặc
tài liệu hướng dẫn, rồi thêm: `Từ nội dung trên viết kịch bản đối thoại giữa hai
nhân vật, 60 giây, chỉ dùng thông tin trong bài`. Hệ thống dùng tài liệu làm nguồn
dữ kiện và viết lại theo nhân vật, vai trò, hình thức và thời lượng được yêu cầu;
các trích dẫn trong bài không mặc định là lời đọc phải giữ nguyên. Có thể dùng
nhãn `Nội dung bài báo:` / `Tài liệu nguồn:` và `Yêu cầu:` để phân tách rõ, hoặc
đặt yêu cầu trước tài liệu nguồn. Khi chỉ định chỉ dùng nguồn đã cung cấp, bước
nghiên cứu ngoài sẽ được bỏ qua, kể cả khi bài có URL. Thời lượng video trong
yêu cầu chuyển thể được kiểm tra **sau chuẩn hóa**, với sai số 5% hoặc 2 giây
(lấy mức lớn hơn); đây vẫn là ước tính trước khi đo audio TTS.
Chỉ dẫn thời lượng rõ ở dòng đầu như `Tạo video dài khoảng 60 giây` cũng được kiểm tra,
kể cả brief không kèm một khối tài liệu nguồn riêng.

Style **Animated Map Infographics - 2D** dùng bố cục editorial kế thừa bản Hà Nội:
bảng tin navy bên trái, bản đồ sáng bên phải. Planner khai báo `map.layout="editorial"`,
`map.header` và `map_card` từng cảnh; thành phần Motion Canvas `MapStory` dựng bố cục
chung và dùng đúng dữ liệu bản đồ đã chuẩn bị.

Với tuyến phát triển theo thời gian, `map.routes` lưu từng đoạn với `feature_id`,
`route_id`, `year`, `status`, `color`, `waypoints`, `source`, `path_quote` và `stage_quote`.
Các trích dẫn phải có trong input hoặc nguồn nghiên cứu; năm và thứ tự địa danh được
kiểm tra trước khi định vị. Python tìm địa danh qua Nominatim, cache vị trí, rồi tạo
GeoJSON sơ đồ nối các địa danh. Đây là sơ đồ minh họa, không phải hình học hướng tuyến
chính xác; không yêu cầu dữ liệu nhà ga. Mỗi phase có `map_stage`: tuyến cũ giữ nguyên,
đoạn mới reveal, tuyến tương lai chưa hiện. Các đoạn cùng tuyến giữ mã/màu nhất quán.
`city` bao trọn mạng; `center` bao trọn các đoạn đến giai đoạn hiện tại. Xe có thể chạy
theo `routePoint` bên trong `MapStory`, dùng chung phép chiếu và camera với bản đồ.

Dữ liệu chuẩn bị ở `maps/<dataset>.routes.json` và `maps/route-locations.json` cạnh
script job, được chuyển sang bước render để không tra cứu lại. Không tìm được địa danh
hoặc thiếu bằng chứng thì trả lỗi sửa có mục tiêu, không tự đặt tọa độ hay mốc năm.
Render không truy cập mạng. Kiểm thử bố cục/timeline bằng fixture, không gọi AI:

```bash
VIDEO_AI_BACKEND=http AGENT_DATABASE_URL='' python3 -m scripts.preview_map_timeline --output /tmp/map-review
```

Style được đăng ký trong [`config/style_config.json`](config/style_config.json).
Mỗi style cần có `SKILL.md` và `style.json` trong thư mục style tương ứng.

Style **Storytelling Cartoon - 2D** gán giọng VieNeu theo nhân vật trong
`style.json`: An dùng **Hải Đăng**, Bình dùng **Ngọc Huyền**. Style tự dùng kit
đã gắn ID khi An hoặc Bình xuất hiện trong kịch bản. Gõ `@tên` để gọi thêm
nhân vật trong thư viện. Kịch bản JSON dùng
`speaker` ở từng phase (tên nhân vật hoặc ID asset). Nếu có nhiều người nói trong
một cảnh, viết mỗi lượt thoại trên một dòng: `An: ...`, `Bình: ...`; tên người nói
không được đọc thành tiếng. Lời dẫn không gán nhân vật dùng `VIENEU_VOICE`.

## API cho giao diện riêng

API đầy đủ có tại `/docs` và `/openapi.json` khi backend đang chạy.

| Endpoint | Mục đích |
| --- | --- |
| `GET /api/style-config` | Lấy danh sách nhóm và style |
| `GET /api/projects` | Liệt kê dự án đã lưu |
| `POST /api/images` | Lưu ảnh đầu vào |
| `POST /api/videos` | Chạy pipeline tạo video, trả HTTP 202 |
| `GET /api/projects/{project_id}/state` | Lấy trạng thái và kết quả dự án |
| `POST /api/videos/{video_id}/cancel` | Hủy tác vụ đang chạy |
| `POST /api/exports` | Xuất lại MP4 từ preview đã hoàn tất |
| `GET /api/exports/{job_id}/file` | Phát hoặc tải MP4 |

Sau các request tạo hoặc sửa, client nên poll
`GET /api/projects/{project_id}/state` khoảng 1,5 giây một lần khi còn tác vụ
`queued` hoặc `running`. Lưu ID tác vụ do API trả về để theo dõi đúng yêu cầu.

URL media trả về có dạng `/api/...`. Giao diện chạy ở domain khác cần proxy
`/api` về backend hoặc cấu hình CORS ở lớp triển khai.

## CLI hữu ích

Tạo audio thuyết minh từ kịch bản đã lưu:

```bash
python3 generate_audio.py \
  --input storage/scripts/TEN_DU_AN--ID/kich_ban.json \
  --output storage/narration/ID
```

Render một preview HTML thành MP4:

```bash
python3 render_hyperframes.py \
  --input storage/previews/TEN_DU_AN \
  --output videos/TEN_DU_AN.mp4
```

Tạo preview trực tiếp từ kịch bản:

```bash
python3 generate_kurzge.py \
  --script storage/kich_ban.json \
  --output storage/previews/demo \
  --style character-cartoon
```

## Kiểm thử

Backend:

```bash
python3 -m unittest discover -s backend -p 'test_*.py' -v
```

Frontend:

```bash
cd frontend
npm test
npm run build
npm run test:exports
```

Các test frontend end-to-end khác có trong `frontend/package.json`, gồm
`test:analysis`, `test:graphics`, `test:styles`, `test:kits` và
`test:skill-improvements`.

## Tài liệu liên quan

- [Cấu hình và kiểm kê database](docs/DATABASE.md)
- [Chạy bằng Docker](docs/DOCKER.md)
- [Lưu trữ database và media](docs/DB_VA_STORAGE.md)
- [Engine Motion Canvas](skills/render-engine/motion-canvas/)
- [Style và skill](skills/styles/)
