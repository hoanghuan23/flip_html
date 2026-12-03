# HTML preview → HyperFrames MP4

Nhánh `characer-assembly` giữ giao diện React/TypeScript, backend FastAPI và luồng
xuất video từ preview HTML có sẵn. Bố cục giao diện vẫn giữ nguyên.

Frontend đọc nhóm chủ đề và phong cách từ `config/style_config.json`, mặc định
chọn **Tất cả → Character Cartoon**, hiển thị các thẻ phong cách kèm ảnh xem trước. Luồng nhập văn
bản → tạo kịch bản đã được chuyển từ `main`, dùng chung logic cho web và CLI.
Studio dùng một nút **Tạo** để chạy liền mạch: kịch bản → ảnh AI → audio và HTML animation → MP4.
Video hoàn chỉnh hiển thị trực tiếp cùng nút tải về; kịch bản và ảnh mặc định thu gọn, người dùng có thể tự mở xem.
Frontend lưu bản nháp,
nhập tài liệu/ảnh, xem preview đã lưu và theo dõi/tải MP4. Metadata phong cách của
bản nháp cũ được giữ để không làm mất liên kết với preview; các ID không có trong
config không xuất hiện trong lựa chọn mới. Trong `skills/templates/` chỉ còn nguyên bộ asset `character_rig`.
Dữ liệu preview và video đã sinh trong các thư mục local không bị xóa.

## Motion Canvas: dựng đồ họa bằng code

Motion Canvas là công nghệ dựng hình, không xuất hiện trong danh sách phong cách.
Chọn một style dùng engine này, chẳng hạn **Data Visualization**, để AI viết scene
TypeScript/TSX bằng thư viện Motion Canvas 3.17.2 chính thức. Hình học, chữ,
biểu đồ và chuyển động được dựng từ code theo kịch bản và style đã chọn.
Các style dùng engine này không sinh PNG và không nhận ảnh đính kèm.

Cài toolchain riêng một lần (Vite 5, không thay đổi Vite của frontend):

```bash
npm ci --prefix skills/render-engine/motion-canvas/toolchain
```

Sau đó dùng nút **Tạo** như các style khác: kịch bản → thuyết minh → sinh/biên dịch
code → kiểm tra trình duyệt → preview và MP4. Preview hỗ trợ phát/tua và xuất
24/30/60 FPS. Khi code lỗi, hệ thống sửa tối đa ba lần mỗi phase; phase đã kiểm
tra được giữ để tiếp tục sau lỗi. Mọi bundle và font đều nằm cục bộ, không cần
chạy Vite server khi xem hoặc xuất video.

Dùng qua CLI với kịch bản JSON hiện có:

```bash
python3 generate_kurzge.py --script storage/kich_ban.json --output storage/previews/motion_demo --style data-visualization
```

Mã scene, phản hồi AI, kết quả biên dịch và báo cáo trình duyệt nằm trong thư mục
preview (`phase_N.tsx`, `phase_N.response_M.txt`, `phase_N.compile.json`,
`phase_N.check.json`); lỗi sửa code nằm trong `prompts/`. Runtime sử dụng iframe
cách ly và CSP, code AI chỉ được biên dịch ở Node rồi chạy trong trình duyệt.
Bản đầu hỗ trợ đồ họa vector 2D và giả lập chiều sâu, chưa có Three.js hoặc
trình sửa code trên giao diện.

Kiểm thử không gọi dịch vụ AI trả phí (cần toolchain, frontend dependencies và Chrome):

```bash
python3 -m unittest backend.test_motion_canvas
npm --prefix frontend test -- src/motionCanvas.test.tsx
```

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
  `render_engine: "motion-canvas"` cho phép một style riêng dùng engine Motion Canvas.
  `preview_path` trỏ tới ảnh `preview_*.png` trong thư mục phong cách để hiển thị trên thẻ.
  Các đường dẫn tính từ thư mục gốc repository; `character-cartoon` trỏ tới
  `skills/styles/character-cartoon/`.
- `default_category`, `default_style`: lựa chọn mặc định; ID phải có trong danh sách
  tương ứng và phong cách phải được nhóm cho phép.

Khi thêm phong cách mới, đăng ký trong `styles`, thêm ID vào `allowed_styles` của
nhóm muốn hiển thị và tạo đủ hai file `SKILL.md`, `style.json` theo đường dẫn đã khai báo.
Nhóm `all_styles` (Tất cả) cần chứa mọi ID phong cách đã đăng ký.

Frontend import trực tiếp file JSON này; chạy lại `npm run build` khi phục vụ
qua FastAPI. Bản nháp trước đây chưa chọn phong cách sẽ nhận giá trị mặc định;
các ID phong cách cũ vẫn được giữ. Config đăng ký lựa chọn và đường dẫn phong cách;
Backend đọc các đường dẫn này để đưa đúng skill và preset vào prompt sinh ảnh
và animation; không dùng cấu hình template hoặc danh mục cũ của `main`.

## Từ kịch bản đến PNG thành phần và HTML animation

### Art SVG: SVG animation và MP4 với một lần bấm

Chọn **Art SVG** rồi bấm **Tạo**. Pipeline `/api/videos` tự tạo kịch bản, dựng
các cảnh bằng SVG, đồng bộ thuyết minh và xuất MP4; không sinh PNG bằng AI và
không dừng để duyệt ảnh. HTML tự chạy hình ảnh, không có nút phát/tạm dừng,
thanh tua hoặc tương tác chuột. Giọng thuyết minh được ghép vào MP4 cuối cùng.

Hướng dẫn phong cách line art (nét, màu, tỷ lệ, bố cục và đánh giá hình ảnh) nằm trong
`skills/styles/art-svg/`; tên Art SVG được giữ để nhận diện phong cách dùng SVG.
Hướng dẫn viết SVG, hợp đồng JSON, animation và runtime nằm riêng trong
`skills/render-engine/svg/`. Renderer nạp cả phong cách lẫn engine.
AI trả hình học SVG và JSON actor/timeline; chỉ runtime
của chương trình thực thi. AI tự vẽ mọi chủ thể bằng SVG tùy chỉnh, gồm keyframe
hình học và rotation có pivot cho những hành động/biểu cảm riêng của kịch bản.
Không dùng danh mục nhân vật cố định. Người cần khai báo anatomy với ID đầu,
thân và các chi để kiểm tra hình học; điều này không thay cho đánh giá thẩm mỹ.
Cảnh không bị cố định vào phố Nhật của mẫu. Ảnh minh họa/nền người dùng tải lên
vẫn được giữ nguyên theo chỉ dẫn trong kịch bản.

`npm run build` biên dịch cả runtime TypeScript; `npm run build:art-svg` chỉ biên
dịch runtime vào `frontend/.art-svg/`. Backend cũng tự biên dịch khi cache thiếu
hoặc mã nguồn thay đổi, nên máy chủ cần Node.js và các dependency trong frontend.
Mỗi job giữ một bản JavaScript có hash trong thư mục `assets/`, dùng chung cho
xem HTML và xuất MP4, không tải thư viện từ CDN. Kiểm tra cảnh bằng Chrome trước
khi công bố; `renderAt(t)` nội bộ cho kết quả lặp lại được với cùng thời điểm.

Tác vụ lưu `phase_N.scene.json`, `phase_N.html`, báo cáo `phase_N.check.json`
và prompt. Khi thử lại, cảnh hợp lệ được dùng tiếp; lỗi xuất MP4 không sinh lại
kịch bản hoặc đồ họa. Mẫu offline không gọi AI nằm ở
`skills/render-engine/svg/examples/construction.json` (dựng người và khớp vai), cùng
`examples/river-street.json` (fixture tương thích cho kiểm thử trình duyệt).
Skill phong cách hướng dẫn bố cục, tỷ lệ, hình thể và nét/màu; skill engine hướng dẫn
code, chuyển động và kiểm tra kỹ thuật. Toàn bộ Motion Canvas (skill, runtime,
toolchain và ví dụ) nằm trong `skills/render-engine/motion-canvas/`, vì đây là công
nghệ dựng hình. `config/style_config.json` chỉ đăng ký các phong cách đồ họa;
metadata và preview của dự án cũ vẫn được giữ để xem và xuất video;
pipeline kiểm tra kỹ thuật chưa tự đánh giá thẩm mỹ bằng mô hình thị giác.
Giấy phép tiện ích nguồn MIT được giữ
trong `skills/render-engine/svg/LICENSE`.

Kiểm thử riêng: `python3 -m unittest backend.test_art_svg -v`.

### Data Visualization: biểu đồ động bằng Motion Canvas

Chọn **Data Visualization** để dựng biểu đồ cột, đường, donut, so sánh và số đếm
trên nền navy với xanh dương/ngọc. Style nằm trong `skills/styles/data-visualization/`;
engine và scene contract dùng chung tại `skills/render-engine/motion-canvas/`.
Pipeline tạo toàn bộ hình bằng TSX, đồng bộ lời đọc và xuất MP4, bỏ qua bước PNG.
Không đính kèm ảnh vào tác vụ này; ảnh mẫu chỉ định hướng thiết kế style.

`SKILL.md` và `style.json` định nghĩa hình ảnh; `references/charts.md` quy định
tỷ lệ, trục và chuyển động; `references/planning.md` hướng dẫn kể chuyện dữ liệu.
Ví dụ offline `examples/revenue-bars.tsx` minh họa 8 giây với dữ liệu tham khảo.
Để dựng kịch bản có sẵn: `python3 generate_kurzge.py --script storage/kich_ban.json --output storage/previews/data_demo --style data-visualization`.

### Character Cartoon: PNG thành phần và animation

1. Nhập nội dung, chọn phong cách rồi bấm **Tạo**. Backend sinh và lưu kịch bản JSON.
2. Backend tự sinh các PNG riêng lẻ cho background, nhân vật, từng tư thế/biểu cảm
   và đồ vật. Ảnh được cập nhật dần trong mục mặc định thu gọn; có thể mở rộng hoặc phóng to.
3. Khi đủ PNG hợp lệ, pipeline tự chuyển sang tạo WAV bằng VieNeu, đồng bộ timeline
   và dựng HTML animation từ đúng bộ ảnh vừa sinh. Chrome kiểm tra từng phase trước khi công bố.
4. Khi toàn bộ phase hoàn tất, pipeline tự xuất MP4 bằng HyperFrames ở 30 FPS,
   chất lượng `delivery`. Video MP4 hiển thị trong Studio cùng nút **Tải MP4**;
   HTML animation theo từng cảnh vẫn xem được trong mục thu gọn riêng.

Luồng giữ đúng các phase đã chốt, dùng lựa chọn hiện tại trong
`config/style_config.json` (mặc định `all_styles` / `character-cartoon`).
JSON kịch bản nguồn được giữ nguyên; bản đã đồng bộ audio nằm trong
`storage/previews/<graphics_id>/kich_ban.json`. PNG dùng chung giữa nhiều phase chỉ sinh
một lần trong tác vụ. Danh sách `asset_previews.json` ghi nhận file và hash của từng PNG;
khi chuyển sang animation, backend kiểm tra đủ ảnh và giữ nguyên các pixel đã duyệt khi dựng animation,
không gọi API để sinh lại chúng. Token sinh ảnh được ghi vào giai đoạn `images`.

Khi sửa preview thủ công, cập nhật cả `phase_N.svg` và `phase_N.candidate.svg`;
HTML được xuất lại từ SVG mỗi lần tiếp tục dựng. Ảnh minh họa chèn thêm và các PNG
cần loại khỏi danh sách một phase được lưu trong `preview_edits.json` của tác vụ
(`version: 1`, `revision` khớp fingerprint, `phases` theo số thứ tự phase).
Mỗi phase có thể khai báo `excludedAssets` (ID asset hoặc ID pose cụ thể) và `illustrations`, trong đó ảnh có
`number`, `start`, `end`, `bounds: [x, y, width, height]` theo canvas 1920×1080
và `fade` tính bằng giây. Các chỉnh sửa này được áp dụng lại khi xuất HTML hoặc
nạp danh sách PNG; không đưa ảnh tải lên trực tiếp vào SVG do AI tạo.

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

Prompt dựng HTML animation chỉ gửi một danh sách asset/pose cần cho phase và SVG
tham chiếu, kèm bounds đo từ alpha PNG. Source block, metadata audio và contract
của cảnh trước được bỏ khỏi input; CSS/wrapper của cảnh trước vẫn giữ để nối đúng
bố cục. Khi vật chứa/điểm tựa crossfade giữa hai pose, quan hệ liên tiếp chuyển ở
giữa khoảng morph; nếu đối tượng phụ đã biến mất trước mốc đó thì giữ quan hệ với
pose cũ đến hết khoảng hiện. Bộ kiểm tra Chrome vẫn kiểm tra visibility và hình học
sau bước căn mốc, không bỏ qua lỗi vật chứa ẩn hoặc lệch điểm tiếp xúc.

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
`window.renderAt(time)`. Script hỗ trợ SVG, PNG/sprite, Three.js và bản đồ đã dựng.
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
sinh nhân vật hoàn chỉnh. Preset không chứa tọa độ khớp hay thông số ghép SVG.

Bộ ảnh `doctor_rig/` được sao chép vào thư viện theo nhóm: đầu trong `HEAD/`,
thân trong `SUIT/08_DOCTOR/`, hai tay trong `HAND/08_DOCTOR/` và chân trong
`LEG/01_PAIRS/` (giữ nguyên tên file `doc_*.png`). Preset `front_doctor_point`
chọn đủ năm ảnh cho Xeko mặc trang phục bác sĩ, tay trái cầm bảng hồ sơ và tay
phải giơ ngón trỏ để giải thích.

Bộ ảnh ghost được lưu theo cùng cấu trúc: đầu trong `HEAD/`, thân
trong `SUIT/09_GHOST/`, hai tay trong `HAND/09_GHOST/` và đuôi ma trong
`LEG/01_PAIRS/` (giữ nguyên tên file `ghost_*.png`). Preset `front_ghost` chọn
đủ năm ảnh cho Xeko cosplay ghost (hóa trang ma), với đuôi ma thay cho chân.

Bộ ảnh giáo sư nghiên cứu được lưu với đầu trong `HEAD/`, thân trong
`SUIT/10_PROF_RESEARCH/`, hai tay trong `HAND/10_PROF_RESEARCH/` và chân trong
`LEG/01_PAIRS/` (giữ nguyên tên file `prof_*.png`). Preset `front_prof_research`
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

Các lệnh `test:analysis`, `test:graphics`, `test:exports` dùng chung bộ kiểm thử luồng
một nút với API fixture cục bộ, không cần backend đang chạy hoặc gọi dịch vụ AI.
Test tạo MP4 mẫu bằng FFmpeg và kiểm tra phát trong trình duyệt, thu gọn/mở rộng,
tải lại trang, chuyển dự án và thử lại sau lỗi xuất. Ứng dụng tự tìm Chrome hoặc
Edge trên Windows, macOS và Linux; có thể đặt `CHROME_PATH` để chỉ định trình duyệt.
