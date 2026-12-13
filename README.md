# HTML preview → HyperFrames MP4

Nhánh `characer-assembly` giữ giao diện React/TypeScript, backend FastAPI và luồng
xuất video từ preview HTML có sẵn. Bố cục giao diện vẫn giữ nguyên.

Frontend đọc nhóm chủ đề và phong cách từ `config/style_config.json`, mặc định
chọn **Tất cả → Character Cartoon**, hiển thị các thẻ phong cách kèm ảnh xem trước. Luồng nhập văn
bản → tạo kịch bản đã được chuyển từ `main`, dùng chung logic cho web và CLI.
Studio dùng một nút **Tạo** để chạy liền mạch: kịch bản → ảnh AI → audio và HTML animation → MP4.
Video hoàn chỉnh hiển thị trực tiếp cùng nút tải về; kịch bản và ảnh mặc định thu gọn, người dùng có thể tự mở xem.
Nút **Xuất video** ở mục 3 xuất lại MP4 từ preview đã hoàn tất, dùng cấu hình xuất gần nhất
(mặc định 30 FPS, chất lượng delivery). Sau khi đổi kịch bản hoặc phong cách, bấm **Tạo**
để cập nhật preview trước khi xuất lại. Tiến độ xuất tiếp tục được theo dõi khi tải lại trang hoặc chuyển dự án.
Frontend lưu bản nháp,
nhập tài liệu/ảnh, xem preview đã lưu và theo dõi/tải MP4. Metadata phong cách của
bản nháp cũ được giữ để không làm mất liên kết với preview; các ID không có trong
config không xuất hiện trong lựa chọn mới. Trong `skills/templates/` chỉ còn nguyên bộ asset `character_rig`.
Dữ liệu preview và video đã sinh trong các thư mục local không bị xóa.

## Three.js: video kỹ thuật 3D

Phong cách **3D Technical Animation** (revision 4) dùng `three-motion-v2` cho video
mới. Nhập chủ đề hoặc kịch bản từng cảnh, chọn phong cách và bấm **Tạo**: nghiên
cứu → thiết kế mô hình và kịch bản → tạo GLB cục bộ → audio → preview → MP4.
Không cần thêm mô hình vào thư viện cho từng chủ đề. Bộ dựng nhận dữ liệu hình
học có giới hạn, không thực thi mã do AI sinh và không sinh PNG cho bộ phận.

Tất cả mô hình dùng **studio trắng** dựng sẵn, ánh sáng mềm, vật liệu kim loại,
sơn, đồng và bóng đổ. Không tạo ray, cây, cỏ, nhà hoặc phong cảnh. Bộ phận được
nhắc trong lời đọc phát sáng vàng rõ bằng emissive và bloom rồi trở lại vật liệu
gốc. Highlight có cue nguyên văn; nhãn và tên gọi trong `speech_names` giúp bổ sung
những lượt nhắc bị thiếu. VieNeu ghép audio ở các ranh giới cue để có mốc chính xác.
Khi câu giống nhau lặp lại, `cue_offset` giữ mốc ngay tại tên bộ phận bên trong
cụm từ đã phân biệt. Runtime tạm làm trong những lớp chắn giữa camera và bộ
phận đang highlight, rồi trả lại trạng thái gốc khi hết lượt nhắc.

AI nghiên cứu cấu tạo, bộ phận và nguyên lý cho cả chủ đề ngắn và kịch bản chi
tiết. Công cụ web phụ thuộc dịch vụ văn bản đã cấu hình: có tra cứu thì lưu nguồn;
không có thì đánh dấu `unverified`, không coi là dữ kiện đã được kiểm chứng.
Kịch bản chi tiết giữ nguyên số cảnh, tên và lời đọc gốc.

`assembly` chứa bộ phận có ID ổn định, vật liệu, phân cấp, điểm neo, trục chuyển
động và hướng tách. Bộ dựng hỗ trợ box, cylinder, cone, sphere, torus, capsule,
annular sector, tube, extrude, lathe và sao chép theo hàng/vòng. Chuyển động gồm
quay, tịnh tiến, dao động, quan hệ driver/tỷ số và hành trình piston slider-crank
(riêng hành trình, chưa giải hướng thanh truyền). AI nhận lỗi schema và lỗi biên
dịch hình học để sửa tối đa hai lần. Giới hạn: 64 bộ phận logic, 1500 mesh,
600.000 tam giác và 32 MB GLB. Đây là mô hình giáo dục, chưa phải CAD hoặc mô
phỏng lực, điện từ, lưu chất, nhiệt hay biến dạng. Những chi tiết đơn giản hóa
được lưu trong `assembly.limitations`.

Camera có tọa độ tương đối theo bán kính mô hình hoặc tọa độ tuyệt đối cho cận
cảnh. Hành động gồm `operate`, `rotate`, `translate`, `explode`, `section`,
`opacity`, `visibility`, `highlight`. Trạng thái tính từ thời gian tuyệt đối,
không phụ thuộc thứ tự render. Toàn bộ cảnh dùng chung một mô hình.

Snapshot lưu `assembly.json`, GLB, catalog, bundle và kế hoạch từng cảnh, được
kiểm tra hash. Preview và MP4 dùng cùng tài nguyên. Chỉnh cảnh cho phép đổi camera,
chuyển động, trạng thái nhìn thấy và highlight với cue audio đã có; giữ lời đọc,
audio và hình học bất biến. Muốn đổi cấu tạo thì tạo lại kịch bản bằng luồng chính.
Sửa và hoàn tác cảnh tạo snapshot mới.

Cài dependency qua `cd frontend && npm ci`. Máy chạy preview/render cần Chrome
và WebGL 2. Runtime, mô hình và font được nhúng cục bộ; preview/export không tải
CDN. Xuất Three.js dùng một worker để giảm số context WebGL đồng thời.

CLI dùng chung luồng với web:

```bash
python3 generate_kurzge.py --input noi_dung.txt --style 3d-technical-animation --output storage/previews/technical-moi
python3 render_hyperframes.py --input storage/previews/technical-moi --output videos/technical-moi.mp4
python3 -m unittest backend.test_three_v2 backend.test_three_motion
```

Preview `three-motion-v1` cũ vẫn dùng runtime và mô hình đầu máy đã lưu, bao gồm
khung cảnh đường sắt cũ. Thư viện diesel ở `assets/models/diesel-electric/` và
`diesel_demo.py` được giữ để kiểm tra tương thích; chúng không giới hạn chủ đề
của nhánh mới. Khi đổi từ kịch bản 2D/v1 sang phong cách hiện tại, bấm **Tạo** để
lập lại mô hình và kịch bản v2.

## Motion Canvas + PNG

### Sửa từng phase bằng chat

Sau lần xuất MP4 thành công đầu tiên, mở **Xem HTML animation theo cảnh**, chọn
phase rồi bấm **Sửa phase này**. Mỗi phase có hội thoại riêng, có thể gửi mô tả
và tối đa 5 ảnh JPG/PNG/WEBP mỗi lượt (5 MB và 32 triệu pixel mỗi ảnh). Ảnh mặc
định là tham khảo; chọn **Dùng ảnh này trong phase** nếu muốn dùng chính ảnh đó.
AI nhận cả ảnh chụp preview tại thời điểm đang xem. Dịch vụ văn bản phải hỗ trợ
`reference_images`, giống chat tạo phong cách. Dịch vụ ảnh hiện tại được gọi khi
cần tạo ảnh mới, có thể nhận ảnh đính kèm hoặc tài nguyên cũ làm tham khảo.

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

Hội thoại, ảnh gốc, ảnh tham khảo thu nhỏ, tác vụ và thống kê token nằm trong
`storage/phase_edits/<id>/`; các snapshot mới nằm trong `storage/previews/`.
Tải lại trang hoặc chuyển dự án không hủy worker. Tác vụ dang dở khi server
khởi động lại được đánh dấu lỗi; preview tốt gần nhất vẫn được giữ. Mỗi phiên
chỉ xử lý một yêu cầu và dùng revision cùng `requestId` để chống xung đột/gửi trùng.

API: `POST /api/phase-edits` nhận `{projectId, snapshotId}` để mở phiên;
`GET /api/phase-edits/<id>` lấy trạng thái, snapshot và hội thoại;
`POST /api/phase-edits/<id>/phases/<phaseId>/messages` nhận
`{revision, requestId, text, time, images: [{filename, dataUrl, useAs}]}`;
`POST .../undo` nhận `{revision, requestId}`. Ảnh được phục vụ qua
`GET /api/phase-edits/<id>/images/<imageId>`. Backend kiểm tra dự án sở hữu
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

Các style 2D dùng engine Motion Canvas trong `skills/render-engine/motion-canvas/`.
Art Line và Data Visualization chỉ dùng node, path và text TypeScript/TSX của
Motion Canvas cho toàn bộ nội dung, kể cả minh họa phụ; không sinh hoặc nhúng ảnh.
Character Cartoon có thể sinh PNG cho đồ họa chi tiết. Dự án không còn engine SVG,
luồng ghép PNG bằng SVG/CSS hoặc bước build runtime SVG.

Xeko dùng trực tiếp ảnh bộ phận gốc trong `config/character_presets.json` qua
`@flip/kit` (`KitCharacter`), gồm chu kỳ chạy, nhảy, đứng và các tư thế ăn mừng.
Các ảnh trong `kits` được chốt hash theo tác vụ, không gọi AI vẽ lại nhân vật.
Kịch bản cũ ghi Xeko là `render_mode: code` được chuyển sang kit khi dựng lại;
preview cũ cần dựng lại để nhận thay đổi. Bộ kiểm tra phát hiện việc vẽ nhân vật
thay thế và cảnh ngừng chạy ở đoạn cuối. Kiểm thử: `python3 -m unittest backend.test_character_kits`.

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

## Từ văn bản đến kịch bản

Trong Studio, nhập văn bản hoặc nạp `.txt`/`.docx`, chọn phong cách đồ họa ở mục 2
rồi bấm **Tạo**. Không cần xác nhận ảnh hoặc bấm xuất video.
Backend phân loại nội dung (`general_script`, `topic`, `detailed_script`,
`legacy`), sinh các cảnh, kiểm tra và sửa JSON khi cần, sau đó lưu
`storage/scripts/<id>/input.txt`, `kich_ban.json`, `job.json` và
`token_usage.json`. Giao diện theo dõi tiến độ và hiển thị các cảnh, lời đọc,
chú giải, cảnh báo và nguồn do model trả về. Nguồn này chưa được hệ thống xác
minh độc lập. Bước tạo kịch bản vẫn dùng chung logic độc lập với phong cách; pipeline dùng phong cách đã chọn cho các bước đồ họa sau đó.

Cấu hình dịch vụ văn bản trong `.env` hoặc biến môi trường:

```dotenv
CODEX_API_URL=http://127.0.0.1:8000/generate
CODEX_API_TOKEN=your-api-key
CODEX_MODEL=your-text-model
```

Chạy cùng logic qua CLI:

```bash
python3 plant_kurzge.py --input noi_dung.txt --output storage/kich_ban.json
```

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
python3 generate_audio.py --input storage/scripts/ID_KICH_BAN/kich_ban.json --output storage/narration/ID_KICH_BAN
```

Thay `ID_KICH_BAN` bằng ID tác vụ kịch bản thực tế. Lần chạy đầu, VieNeu cần tải model.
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
  `render_engine: "motion-canvas"` dùng engine 2D; `"three-motion"` dùng mô hình
  GLB và schema 3D trong thư viện. Tên/phong cách ảnh không tự đổi engine.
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

Mỗi phong cách có một bộ kit riêng, dùng chung giữa các dự án và giữ lại sau khi tải
lại trang hoặc khởi động lại máy chủ. Người dùng có thể tải nhiều ảnh PNG, JPG, SVG,
WEBP (tối đa 5 MB/ảnh), xem ảnh và đổi tên. Hiện chỉ có mục **Tất cả**.
Ảnh tải ở tab **Tải kit có sẵn** lưu tại
`skills/templates/style_kits/<style_id>/<kit_id>/`, gồm ảnh gốc `original.<định dạng>`
và thông tin `image.json`. Vị trí này độc lập với `VIDEO_STORAGE_DIR`.
SVG được kiểm tra để loại mã thực thi và phục vụ với chính sách nội dung hạn chế.
Tab **Tạo kit bằng AI** dùng pipeline Character Kit Lab ngay trong server chính: chọn
ảnh nhân vật (hoặc tải mới) rồi gửi mô tả trong chat để tạo/chỉnh tư thế và bộ
hành động. Luồng chính không có bước tạo dáng chuẩn hoặc tải ảnh góc bổ sung.
AI nhận PNG/JPG/WEBP tĩnh; SVG và đồ vật riêng
vẫn được tải vào thư viện thông thường. Phong cách dùng để phân nhóm, nét vẽ theo
ảnh đầu vào. Chọn **Dựa trên** hoặc một khung hình đã lưu để chỉnh tiếp. Chuyển động
hỗ trợ phát/dừng, phát lại và lặp theo yêu cầu.

Ở tab AI, ảnh tham chiếu được xem trước trong trình duyệt và chỉ gửi khi bấm gửi
mô tả; chọn ảnh không tạo tài nguyên trong thư viện. Thư viện **Kit do AI tạo**
chỉ nhận kết quả đã hoàn tất kiểm tra, gồm cả bản `needs_revision`. Các ảnh/chuyển
động sinh ra và `ai.json` được lưu trong thư mục style; ảnh tải lên không được
chép vào thư viện này.

Dữ liệu phục vụ xử lý/chạy tiếp (ảnh tham chiếu, cache, `job.json`, `chat.json`,
`chat_requests/`) nằm riêng tại
`VIDEO_STORAGE_DIR/character_kit_requests/<style_id>/<kit_id>/`, được xóa cùng kit.
Kit đã lưu vẫn mở và chỉnh tiếp được khi cache xử lý bị xóa, dùng kết quả đã tạo
làm tham chiếu. `kit/character_presets.json` trong thư viện lưu ảnh tư thế hoàn chỉnh trong `presets`
và bộ hành động trong `animations`; kết quả đầu tiên làm preset mặc định.
Đường dẫn đều tương đối với `kit/`. AI viết mô tả tiếng Việt cho tư thế, toàn bộ hành động và từng khung
ngay trong lượt lập kế hoạch. Kết quả giữ `status`, kể cả `needs_revision`, để xem
và chỉnh tiếp. Lượt đầu phân tích nhận diện từ ảnh nguồn, lập kế hoạch theo mô tả,
sinh một ảnh tư thế hoặc sprite sheet rồi kiểm tra; không sinh ảnh tham chiếu
trung gian. Các lượt sau dùng lại phân tích nhận diện. Sprite và manifest được
lưu cùng kết quả; báo cáo và cache xử lý nằm riêng ngoài thư viện. Bộ kit đã tạo theo luồng cũ vẫn đọc và chỉnh tiếp được.
Trong luồng chính, mỗi kết quả chuyển động được ghép thành một GIF trong suốt
(`previews/animations/<turn>/animation.gif`) từ các khung đã kiểm tra, không gọi AI thêm.
Chat chỉ hiển thị một ảnh GIF tự phát, không có bộ phát khung hoặc bảng hành động trùng lặp;
thumbnail và đường dẫn ảnh của kit cũng dùng GIF. GIF xem trước luôn phát lặp;
cấu hình vẫn giữ loại hành động lặp hay một lần cho các bước xử lý khác.
Các ảnh khung PNG và config vẫn lưu để chỉnh tiếp.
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
Mỗi style có `index.json` tổng hợp nhân vật đã tạo, có thể dựng lại từ config.

Hàng đợi xử lý tuần tự; đóng trang không hủy công việc. Sau restart, lượt đang
chạy được đánh dấu gián đoạn và có thể **Chạy tiếp** từ cache cùng lượt. Không
đổi tên hoặc xóa nhân vật khi đang xử lý. Lựa chọn nhân vật được nhớ theo style
trên trình duyệt. **Bộ kit này chưa được dùng khi phân tích kịch bản hoặc dựng video**;
không tự nhập các lần chạy cũ trong thư mục experiments.

- `GET /api/styles/<style_id>/kits`: danh sách ảnh tải ở tab **Tải kit có sẵn**.
- `GET /api/styles/<style_id>/kits?origin=ai`: chỉ các kit do AI tạo, thumbnail là kết quả sinh ra.
- `POST /api/styles/<style_id>/kit-references`: gửi ảnh tham chiếu vào vùng xử lý riêng;
  không đăng ký vào thư viện (giao diện gọi khi gửi mô tả).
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
đổi tên, lưu lại, tách phong cách và giao diện di động: `cd frontend && npm run test:kits`
(cần build frontend và Chrome, không gọi AI).
Kiểm thử tích hợp AI giả lập: `python3 -m unittest backend.test_character_kit_studio`;
kiểm thử giao diện tải ảnh rồi chat trực tiếp, tham chiếu, chuyển động, chạy tiếp và di động:
`cd frontend && npm run test:kit-ai`.

## Từ kịch bản đến PNG thành phần và HTML animation

### Quy trình chung cho mọi style

Kịch bản → phân loại asset → sinh PNG cần thiết → ghép cảnh Motion Canvas →
kiểm tra Chrome → đồng bộ preview và xuất MP4. Luồng một lần bấm không dừng duyệt
ảnh; API đồ họa vẫn hỗ trợ duyệt PNG riêng khi yêu cầu `previewOnly`.

Mỗi asset khai báo `render_mode: "png" | "code"` và `render_reason`.
`image_size: [width,height]` tùy chọn cho ảnh, đủ độ phân giải khi zoom.
Tách các đối tượng/bộ phận cần chuyển động riêng; giữ bảng màu, độ mảnh nét,
tỷ lệ, góc nhìn và điểm neo qua các pose. Không tạo chữ hoặc biểu đồ thành ảnh.
AI chọn phương pháp riêng cho từng asset ở mọi style, gồm Art Line và Data
Visualization. Nhân vật cần diễn hoạt khớp dùng geometry có khớp trong code;
PNG nhân vật hiện chỉ dùng cho ảnh tĩnh hoặc chuyển cảnh trình bày.
Ảnh tải lên giữ vai trò đã chỉ định. Nhân vật mẫu giữ nhận diện và tham chiếu preset cho ảnh tĩnh.
Kịch bản cũ thiếu render_mode giữ mặc định code cho effect/ui, PNG cho loại khác.
Nhân vật PNG cần diễn hoạt khớp trong kịch bản đã lưu được chuyển sang code;
tạo lại kịch bản để AI đánh giá lại từng vật thể.

Hệ thống không tự sinh ảnh bộ phận nhân vật. Luồng nhập bộ kit do người dùng cung cấp
chưa được triển khai; kịch bản yêu cầu `animation_mode: "rigged_png"` được báo lỗi rõ ràng.
Phần đọc/kiểm tra rig và runtime diễn hoạt vẫn có sẵn để kết nối với bộ kit về sau.

`character_rigs.json` v2 lưu chuyển động, các vùng ảnh được gộp, ảnh/hash, quan hệ
xương, điểm neo, chiều dài và thứ tự lớp; vẫn đọc được rig v1 với 15 lớp cũ.
Compiler chỉ cho phép `RiggedCharacter` và `rig(id,view)` từ `@flip/rig`, nhúng các
PNG đã xác thực vào bundle; kịch bản chỉ có asset code không dùng rig PNG. Các hàm `walkTo`,
`poseTo`, `reachTo`, `attach`, `release` điều khiển IK và tiếp xúc. Vị trí nhân vật
là trung điểm chân trên mặt đất, `height` là chiều cao hiển thị; mục tiêu tay/ghế
dùng tọa độ Motion Canvas trong cùng node cha. Gallery hiển thị nhân vật ráp và
cho mở xem từng bộ phận, không thêm bước duyệt bắt buộc.

Rig v1 dành cho người hai chân; dùng `rig_type: "none"` cho chủ thể không phù hợp.
Mỗi góc nhìn có bộ ảnh riêng, chưa hỗ trợ chạy, quay người 3D hoặc biến dạng mesh.

Hành động có thể ghi `motion: "articulated" | "rigid" | "presentation"`:
cử động khớp/biến dạng, chuyển động nguyên khối, hoặc hiệu ứng trình bày. Nếu
không có trường này, renderer suy ra từ loại action và category. Đi bộ/cúi/ngồi
cần các bước chuẩn bị, tiếp xúc và kết thúc; `morph` là hai đầu tư thế để diễn
hoạt trung gian, không còn mặc định mờ chuyển hai ảnh toàn thân. `presentation`
dành cho chuyển cảnh, nhãn và đổi biểu cảm, không dùng để thay hành động vật lý.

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
VIENEU_VOICE=Hải Đăng
```

`IMAGE_API_KEY` phải trùng `CODEX_API_TOKEN` của `codex_server`; `IMAGE_MODEL`
là model Codex gửi cho server. Nếu bỏ các biến ảnh, backend suy ra `/generate-image` từ `CODEX_API_URL` và
dùng `CODEX_API_TOKEN`, `CODEX_MODEL`. `CODEX_IMAGE_API_URL` được hỗ trợ như tên
cũ của URL ảnh. Server ảnh nhận `{prompt, model, reference_images?, size?, quality?, transparent?}` và trả
`{success: true, data: [{b64_json: "..."}]}` với PNG thật. `reference_images`
là các PNG data URL; ghép preset nhân vật cần server hỗ trợ **5 ảnh** tham chiếu.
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
Dùng `--quality draft --fps 24` để thử nhanh, `--overwrite` để ghi đè MP4.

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

`config/character_presets.json` chọn ảnh đầu, thân, hai tay và chân cho từng tư thế.
Ảnh gốc trong `skills/templates/character_rig/` được dùng làm tham chiếu để AI
sinh nhân vật hoàn chỉnh. Preset không chứa tọa độ khớp hay thông số ghép hình.
Ảnh bộ phận nằm trực tiếp trong `HAND/`, `LEG/` và `SUIT/`, không chia thư mục con.
Ảnh chân theo động tác có tiền tố `walk_`, `run_`, `kick_`, `jump_`, `slide_`, `step_`;
ảnh trang phục có tên chung thêm tiền tố `casual_`, `school_`, `sport_`, `sleepwear_`, `formal_`, `winter_` để tránh trùng tên.

Bộ ảnh nhìn ngang từ `RUN_KIT/` đã được chuyển vào thư viện: đầu vui vẻ là
`HEAD/variant_happy_side_left.png` và `HEAD/variant_happy_side_right.png`;
biến thể tập trung khi chạy sang phải là `HEAD/variant_focus_side_right.png`. Thân áo
hoodie đỏ không dính tay là `SUIT/torso_side_left.png` và
`SUIT/torso_side_right.png`, còn bốn tư thế tay mỗi hướng nằm trong
`HAND/`. Bộ chân chạy trong `LEG/` có tiền tố `run_`; ảnh nhảy dùng dáng `02`
với tiền tố `jump_` để mũi giày luôn hướng theo chiều di chuyển. Mở
`run_kit_demo.html` trực tiếp trong trình duyệt để xem
Xeko chạy lấy đà, nhảy qua vật cản rồi tiếp đất bằng các ảnh bộ phận có sẵn.
Bộ này chưa được tích hợp vào pipeline preset sinh PNG toàn thân.

Mục `kits` trong `config/character_presets.json` khai báo hai bộ chạy `side_run_right`,
`side_run_left` và hai bộ nhảy `side_jump_right`, `side_jump_left`. Đường dẫn tính từ
`skills/templates/character_rig/`; mỗi bộ có
đầu, thân, các tư thế tay dùng cho cả hai tay và các tư thế riêng của chân trái/phải.
Các mảng `arm_poses`, `leg_L_poses`, `leg_R_poses` là danh sách ảnh có thể chọn,
không phải thứ tự phát bắt buộc. Config không cố định tọa độ khớp, tỷ lệ, thứ tự lớp
hay nhịp chạy/nhảy; AI quyết định khi dựng. Bộ nhảy có thêm `stand_legs_pair` cho
tư thế lấy đà hoặc tiếp đất. `kits` là danh mục bộ phận, còn `presets`
tiếp tục phục vụ luồng sinh PNG toàn thân. Việc chọn kit trong kịch bản và cấp các
ảnh rời cho Motion Canvas cần được tích hợp vào pipeline trước khi dùng trong Studio.

Để lập kịch bản đường đua, `presets` có thêm các trạng thái nhìn ngang sang phải:
`side_run_right`, `side_takeoff_right`, `side_jump_right`, `side_land_right`,
`side_stand_right` và `side_celebrate_right`. Mô tả chạy bao gồm cả tăng tốc và
nước rút; vật cản, biển 30m/20m/10m, dây đích và hiệu ứng là các asset riêng.
Các preset này cấp ảnh tham chiếu khi Studio sinh PNG toàn thân. Bản dựng trực tiếp
từ các ảnh bộ phận nằm trong `xeko_race_video.html`; MP4 có lời thuyết minh đã xuất
ở `storage/exports/xeko_race.mp4` (22 giây, 1280×720). Nếu dịch vụ sinh kịch bản
không phản hồi, `SCRIPT_API_TIMEOUT_SECONDS` giới hạn một lần gọi (mặc định 600 giây).

Bộ ảnh `doctor_rig/` được sao chép vào thư viện theo nhóm: đầu trong `HEAD/`,
thân trong `SUIT/`, hai tay trong `HAND/` và chân trong
`LEG/` (giữ nguyên tên file `doc_*.png`). Preset `front_doctor_point`
chọn đủ năm ảnh cho Xeko mặc trang phục bác sĩ, tay trái cầm bảng hồ sơ và tay
phải giơ ngón trỏ để giải thích.

Bộ ảnh ghost được lưu theo cùng cấu trúc: đầu trong `HEAD/`, thân
trong `SUIT/`, hai tay trong `HAND/` và đuôi ma trong
`LEG/` (giữ nguyên tên file `ghost_*.png`). Preset `front_ghost` chọn
đủ năm ảnh cho Xeko cosplay ghost (hóa trang ma), với đuôi ma thay cho chân.

Bộ ảnh giáo sư nghiên cứu được lưu với đầu trong `HEAD/`, thân trong
`SUIT/`, hai tay trong `HAND/` và chân trong
`LEG/` (giữ nguyên tên file `prof_*.png`). Preset `front_prof_research`
chọn đủ năm ảnh cho nhân vật mặc trang phục giáo sư nghiên cứu, nét mặt tập
trung, tay trái cầm kính lúp và tay phải cầm sách. Hai thư mục nhập ảnh ban đầu
`ghost_rig/` và `prof_research/` đã được xóa sau khi kiểm tra bản sao trong thư viện.

Backend sinh mới PNG nhân vật cho mỗi tác vụ preview và animation. Ảnh dùng làm
tham chiếu và sprite được giữ trong `storage/previews/<graphics_id>/` để hoàn tất
tác vụ. Nếu cùng tác vụ phải thử lại, backend kiểm tra prompt, hash và PNG trong
thư mục tác vụ rồi tiếp tục từ ảnh hợp lệ; tác vụ mới không dùng ảnh của tác vụ cũ.
Metadata ảnh chỉ phục vụ kiểm tra PNG và tiếp tục tác vụ, không lưu tọa độ khớp.

Khóa `character_library` trong `render_config.json` chứa bản chụp preset và hash
của ảnh tham chiếu khi tạo tác vụ, giúp phát hiện ảnh mẫu bị thay đổi giữa chừng.

## Kiểm thử

```bash
python3 -m unittest discover -s backend -p 'test_*.py' -v
cd frontend
npm test
npm run build
npm run test:exports
```

Các lệnh `test:analysis`, `test:graphics` kiểm tra kịch bản và preview bằng fixture cục bộ.
`test:exports` kiểm tra nút xuất MP4, cấu hình xuất, tiến độ, tải lại trang và thử lại
sau lỗi bằng API giả lập; không render video hoặc gọi dịch vụ AI.
Các kiểm thử không cần backend đang chạy. Ứng dụng tự tìm Chrome hoặc
Edge trên Windows, macOS và Linux; có thể đặt `CHROME_PATH` để chỉ định trình duyệt.
