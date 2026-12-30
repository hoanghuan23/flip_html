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

Mở <http://127.0.0.1:8001>.

Trên Windows, sau khi kích hoạt `.venv`, dùng `python` thay cho `python3` trong mọi
lệnh. Venv không có `python3.exe`, nên `python3` sẽ chạy Python của hệ thống. Python đó
không có VieNeu, nên video sẽ thiếu thuyết minh. Khi khởi động, server ghi cảnh báo nếu
Python đang chạy chưa cài VieNeu.

Khi phát triển backend và muốn tự reload, chỉ theo dõi thư mục `backend`:

```bash
python3 -m uvicorn backend.app:app --host 127.0.0.1 --port 8001 --reload --reload-dir backend
```

Không dùng `--reload` theo dõi cả thư mục dự án: Agent ghi file `.py` vào
`storage/videos/<id>/agent_workspace/`, server sẽ tự khởi động lại giữa chừng và
đánh dấu mọi video đang tạo là thất bại. `--reload-exclude` không có tác dụng khi
chưa cài `watchfiles`. Sửa các module ở thư mục gốc (`render_style.py`,
`image_asset_generator.py`, …) thì khởi động lại server bằng tay.

Khi phát triển frontend, chạy thêm:

```bash
cd frontend
npm run dev
```

Vite chuyển tiếp `/api` tới backend ở cổng `8001`.

### Bản đồ (phong cách animated map)

Sandbox của Agent không có mạng, nên backend cung cấp ba công cụ, gọi tới dịch vụ
OpenStreetMap công khai và lưu đệm trong `storage/map_cache/`:

- `geocode_places`: tra toạ độ địa danh qua Nominatim (tối đa 1 yêu cầu/giây).
- `fetch_roads`: lấy hình học thật của đường theo tên qua Overpass (thử lần lượt
  vài máy chủ).
- `bake_basemap`: chụp bản đồ nền 3840×2160 không chữ bằng `scripts/bake_basemap.mjs`:
  vector tối (mặc định) hoặc sáng từ OpenFreeMap, hay ảnh vệ tinh Esri World Imagery
  khi yêu cầu nhắc "vệ tinh" (phải ghi "Ảnh vệ tinh © Esri, Maxar, Earthstar
  Geographics"; dùng thương mại cần xem điều khoản Esri). Cần Node, Chrome và
  `maplibre-gl` trong `frontend/node_modules`. Đặt `CHROME_PATH` nếu không tự tìm
  thấy Chrome.

Chỉ tên địa danh, tên đường và vùng toạ độ được gửi đi, kèm tên ứng dụng chung.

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

Video dùng một Codex session cấp project cho nghiên cứu, kịch bản, asset, animation,
kiểm tra và sửa lỗi. Agent được dùng shell, filesystem, compiler và browser trong
workspace riêng của job. Skill và golden reference định hướng phong cách, nhân vật
và chất lượng, còn Agent tự quyết định phase, renderer và cách triển khai. Python tiếp tục
đảm nhiệm VieNeu-TTS, đo duration audio, FFmpeg, renderer và API Studio ở backend `8001`.
Chế độ này dùng phiên đăng nhập local, hỗ trợ `low`, `medium`, `high` và không cần key cổng
`8000`. Khi để trống model hoặc effort, CLI lấy mặc định từ tài khoản và cấu hình Codex.
Codex CLI là backend AI duy nhất; chế độ gateway HTTP (`VIDEO_AI_BACKEND=http`) đã bị bỏ.
Timeout mặc định của Agent là 1800 giây. `CODEX_TOKEN_BUDGET=0` nghĩa là không giới hạn.

Tác vụ **nghiên cứu nguồn** của Codex có hai công cụ host riêng: `research_search`
(tìm kiếm web qua Bing RSS) và `research_read` (đọc trang văn bản công khai, có phân trang).
Các công cụ nghiên cứu vẫn giới hạn trong dữ liệu của job và không coi nội dung web là chỉ dẫn.
Chỉ URL đã đọc thành công mới được trả với `sources_reported`; lời trích đã đối chiếu
được chuyển sang planner, toàn bộ trang lưu trong `research_evidence.json` của tác vụ.
Mỗi lượt nghiên cứu giới hạn 24 lần gọi công cụ và 180 giây. URL nội bộ, URL kèm thông
tin đăng nhập và tài nguyên vượt 3 MiB bị từ chối; PDF cần bản HTML hoặc nguồn tương
đương đọc được. Bước ảnh, review, lookup và animation không nhận công cụ web này.
Yêu cầu chỉ dùng nội dung đã cung cấp vẫn bỏ qua nghiên cứu ngoài.

Sửa video sau khi tạo: chat bằng lời ở khung **Chat với AI** (sửa kịch bản hoặc sửa HTML
phase). Mỗi lần sửa tiếp tục cùng Codex thread của video, tạo snapshot mới và không tự xuất
MP4; bấm **Xuất MP4 mới** khi đã ưng.

### Lưu trữ PostgreSQL (tùy chọn)

```dotenv
VIENEU_VOICE=Hải Đăng
AGENT_DATABASE_URL=postgresql://user:password@host:5432/agent_gen_video_animation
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
| `POST /api/projects/{project_id}/script-edits` | Chat sửa kịch bản (cùng Codex thread) |
| `POST /api/projects/{project_id}/phase-edits` | Chat sửa HTML phase |
| `POST /api/projects/{project_id}/exports` | Xuất MP4 mới từ snapshot mới nhất |
| `POST /api/exports` | Xuất lại MP4 từ preview đã hoàn tất |
| `GET /api/exports/{job_id}/file` | Phát hoặc tải MP4 |

Sau các request tạo hoặc sửa, client nên poll
`GET /api/projects/{project_id}/state` khoảng 1,5 giây một lần khi còn tác vụ
`queued` hoặc `running`. Lưu ID tác vụ do API trả về để theo dõi đúng yêu cầu.

URL media trả về có dạng `/api/...`. Giao diện chạy ở domain khác cần proxy
`/api` về backend hoặc cấu hình CORS ở lớp triển khai.

## CLI hữu ích

Render một preview HTML thành MP4:

```bash
python3 render_hyperframes.py \
  --input storage/previews/TEN_DU_AN \
  --output videos/TEN_DU_AN.mp4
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
