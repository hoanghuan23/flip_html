# Phân tích luồng tạo video hiện tại

Ngày đối chiếu: **17/12/2026**. Phạm vi: source code đang có trong workspace, bao gồm các thay đổi chưa commit tại thời điểm đọc.

Tài liệu lần theo luồng tạo mới từ giao diện, các nhánh ảnh/nhân vật, dựng preview, xuất MP4 và chỉnh sửa sau khi dựng. Đây là phân tích tĩnh từ mã nguồn, có đối chiếu một số manifest đã lưu và một kiểm tra cục bộ cô lập cho bộ nhận diện mention; không gọi dịch vụ AI, không tạo lại ảnh và không render một video mới. Những nguy cơ chất lượng được suy ra từ thiết kế được ghi rõ, không coi là lỗi đã quan sát trên mọi video.

## 1. Kết luận chính

Chương trình hiện là một pipeline **LLM lập kịch bản → chuẩn bị PNG/GIF và hình học → LLM viết Motion Canvas TSX → chạy trong trình duyệt → HyperFrames xuất MP4**. Trong đường chạy này không có bước gọi mô hình text-to-video/image-to-video để sinh trực tiếp một đoạn phim liên tục.

- **LLM văn bản** phân loại đầu vào, có thể tổng hợp nghiên cứu, tạo kịch bản JSON, lập kế hoạch composition và sinh mã diễn hoạt cho từng phase.
- **Dịch vụ sinh ảnh** tạo từng PNG hoặc một sprite sheet gồm các tư thế liên tiếp. Chuyển động nhân vật kit được cắt từ sheet và đóng thành GIF bằng xử lý ảnh cục bộ.
- **Motion Canvas** vẽ nền, ảnh, nhân vật, chữ và hình học lên canvas 1920×1080; timeline của nó quyết định cảnh tại từng thời điểm.
- **HyperFrames** chạy lại các preview đã dựng, ghép các phase nối tiếp và xuất MP4 ở **30 FPS**, chất lượng `delivery`. Bước xuất không tự nâng chất lượng asset hoặc bổ sung tư thế trung gian.

Chất lượng phụ thuộc chủ yếu vào ba khâu trước xuất: quyết định tách asset và quyền sở hữu đạo cụ, chất lượng/độ liên tục của ảnh nguồn, và khả năng LLM chuyển mô tả hành động thành chuyển động đúng. Kiểm tra hiện tại chặn được nhiều lỗi kỹ thuật nhưng chưa bảo đảm hoạt ảnh tự nhiên.

Nguồn chính: [VideoJobManager](../backend/videos.py), [pipeline Motion Canvas](../motion_canvas_motion.py), [thư viện PNG](../png_assets.py), [media nhân vật](../character_media.py), [xuất HyperFrames](../render_hyperframes.py).

## 2. Sơ đồ luồng tổng thể

```mermaid
flowchart TD
    A[Nhập chữ hoặc đọc TXT/DOCX trên frontend] --> B[Upload ảnh nếu có; chọn phong cách; gọi nhân vật bằng @tên]
    B --> C[POST /api/videos]
    C --> D{Có scriptId đã sửa?}
    D -->|Có| E[Đọc kịch bản JSON đã lưu]
    D -->|Không| F[Parse phase; LLM phân loại; nghiên cứu nếu là topic]
    F --> G[LLM sinh JSON assets + phases + actions + voiceover]
    G --> H[Validate; sửa tối đa 3 lượt; gắn ảnh minh họa]
    H --> E
    E --> I[Chốt style/runtime; normalize render_mode]
    I --> J[Lập composition: actor / scene / hidden; cụm tĩnh nếu phù hợp]
    J --> K[VieNeu tạo WAV; đo thời lượng; cập nhật timeline]
    K --> L[Chuẩn bị thư viện PNG và media nhân vật]
    L --> M{Loại tài nguyên}
    M --> N[Asset PNG: sinh ảnh hoặc dùng cache/upload]
    M --> O[Nhân vật kit: chọn PNG/GIF đã duyệt hoặc tạo mới]
    O --> P[Pose PNG hoặc sprite sheet → cắt khung → review → GIF]
    M --> Q[Asset code: hình học/chữ do TSX dựng]
    N --> R[LLM viết TSX cho từng phase]
    P --> R
    Q --> R
    R --> S[Kiểm tra source; typecheck/build; chạy Chrome lấy mẫu]
    S -->|Lỗi, còn lượt| R
    S -->|Đạt| T[HTML + JS bundle + manifest; công bố từng phase]
    T --> U[Snapshot đầy đủ]
    U --> V[HyperFrames: project → check → snapshot → render]
    V --> W[ffprobe xác minh MP4 → URL xem/tải]
```

Nhánh không có lời đọc bỏ qua tổng hợp TTS. Các nhánh tài nguyên trong sơ đồ mô tả loại xử lý, không hàm ý chúng đều chạy song song; code hiện chuẩn bị ảnh theo vòng lặp và dựng phase tuần tự.

## 3. Đầu vào và điều phối tác vụ

### 3.1. Những gì frontend thực sự gửi

[InputPanel.tsx](../frontend/src/InputPanel.tsx) nhận chữ trực tiếp hoặc đọc `.txt`/`.docx`; DOCX được chuyển thành raw text bằng `mammoth` ngay trên frontend. File nhập tối đa 5 MiB. Backend không nhận nguyên tài liệu DOCX để hiểu bố cục, hình nhúng hoặc bảng theo định dạng gốc.

[useVideoJobs.ts](../frontend/src/useVideoJobs.ts) upload các ảnh chưa có `serverId` tới `/api/images`, sau đó [services.ts](../frontend/src/services.ts) gửi:

```json
{
  "projectId": "...",
  "content": "Nội dung đầu vào",
  "categoryId": "all_styles",
  "styleId": "character-cartoon",
  "images": [{"number": 1, "kind": "illustration", "imageId": "..."}],
  "scriptId": "chỉ có khi dùng phiên bản kịch bản đã sửa"
}
```

Ảnh có hai vai trò khác nhau: `reference` cung cấp tham khảo cho sinh ảnh; `illustration` dùng làm ảnh hiển thị/nền theo chỉ dẫn `@image_N`. Nhân vật `@tên` được tra trong thư viện nhân vật dùng chung, không phải cú pháp tham chiếu ảnh minh họa.

**Lỗi tích hợp đã tái hiện:** ý nghĩa hai cú pháp khác nhau nhưng bộ `character_media.mentions()` hiện không loại trừ `@image_N`. Với input chứa `@image_1`, `script_worker` gọi `script_prompt()` và có thể lỗi tìm nhân vật trước cả bước planner/gắn ảnh minh họa. Các mục về ảnh nền/overlay bên dưới mô tả cơ chế đã được triển khai, nhưng đường tạo mới có thể bị chặn ở lỗi mention này. Input không có mention ảnh không gặp xung đột đó.

### 3.2. Backend chạy những job nào?

[VideoJobManager.run()](../backend/videos.py) lần lượt chờ ba nhóm tác vụ:

1. `script`: tạo kịch bản hoặc đọc `scriptId` thành công thuộc đúng dự án.
2. `graphics`: dựng đồ họa và HTML animation từ JSON đó.
3. `export`: xuất snapshot hoàn chỉnh ra MP4.

Luồng một nút **Tạo** truyền `previewOnly=False`, vì vậy không bắt người dùng duyệt ảnh trước khi diễn hoạt. API đồ họa riêng vẫn có nhánh `previewOnly=True`: sinh các asset để xem trước → `awaiting_confirmation` → xác nhận → dựng animation. Đây là duyệt PNG thành phần, không phải một storyboard hoàn chỉnh đã kiểm tra bố cục chuyển động.

Style/engine context được chụp vào `render_config.json`, gồm preset, nội dung skill/tham chiếu và fingerprint runtime. Retry có kiểm tra danh tính request/script/style để tận dụng cache phù hợp. Mỗi manager có hàng đợi một worker; các worker kịch bản/đồ họa chạy bằng subprocess để có thể dừng. Tiến độ và kết quả được tổng hợp thành ProjectState, phát qua SSE; frontend cũng có cơ chế lấy trạng thái dự phòng.

Nguồn: [models.py](../backend/models.py), [scripts.py](../backend/scripts.py), [graphics.py](../backend/graphics.py), [jobs.py](../backend/jobs.py), [project_state.py](../backend/project_state.py), [project_events.py](../backend/project_events.py).

## 4. LLM phân tích kịch bản và tạo prompt như thế nào?

### 4.1. Adapter AI và giới hạn quan sát

[plant_kurzge.request_text()](../plant_kurzge.py) gọi HTTP endpoint cấu hình qua `CODEX_API_URL`, gửi `prompt`, `model` và tùy chọn `reference_images`; kết quả phải có `success=true` và `result` là chuỗi. Model lấy từ `CODEX_MODEL`. Source này không xác định chắc mô hình thực tế phía sau endpoint hay công cụ mà nhà cung cấp cho mô hình sử dụng.

Do đó, không thể kết luận tên model cụ thể, chất lượng model hay việc nó thật sự truy cập web chỉ từ tên biến cấu hình. Không cần đọc/đưa thông tin bí mật trong `.env` vào báo cáo.

### 4.2. Parse cấu trúc trước, phân loại bằng LLM sau

[script_analysis.parse_detailed()](../script_analysis.py) nhận các heading `Phase/Cảnh/Phần` và các mục tương đương `Hoạt ảnh/Diễn biến/Mô tả`, `Audio/Thuyết minh/Lời đọc/...`. Ranh giới phase có cấu trúc được khóa bằng parser trước khi gọi LLM. Có heading phase nhưng thiếu hoạt ảnh thì báo thiếu thông tin.

Sau đó `validate_input()` dùng `VALIDATE_PROMPT` để đánh giá đầu vào có đủ ý nghĩa/dữ kiện và trả loại:

| Loại | Cách phát triển |
|---|---|
| `general_script` | Tự chia phase và viết lời đọc tiếng Việt dựa trên nội dung có sẵn. |
| `visual_script` | Dựng hành động/hình ảnh, giữ `voiceover=""`, không tự thêm audio. |
| `topic` | Gọi thêm bước nghiên cứu rồi mới phát triển kịch bản và lời đọc. |
| `detailed_script` | Giữ đúng số lượng, thứ tự, tên phase; copy lời đọc từ đúng phase nguồn. |
| `legacy` | Với phần thuyết minh riêng chưa chia phase: LLM chia đoạn, Python kiểm tra/copy đúng toàn bộ lời đọc nguồn theo thứ tự. |

**Bước phân loại/lập kịch bản gốc chỉ đọc chữ.** Nó không nhận nội dung pixel của các ảnh upload. Yêu cầu chỉ nói “làm theo ảnh này” có thể bị từ chối vì phụ thuộc ảnh. Điều này khác với bước sinh/review media nhân vật và sửa phase, vốn có gửi ảnh cho dịch vụ vision.

### 4.3. Nhánh nghiên cứu

Với `topic`, `research_topic()` yêu cầu AI trả `summary`, `sources`, `status` và đánh giá đủ thông tin. Prompt đề nghị dùng tìm kiếm nếu dịch vụ có công cụ; ứng dụng không tự triển khai một bước fetch/search để đối chiếu các nguồn AI trả về. `sources_reported` nghĩa là **AI báo đã có nguồn**, không phải nguồn đã được hệ thống xác minh độc lập. `unverified` có nguồn rỗng và được đưa thành cảnh báo trong kịch bản.

### 4.4. Prompt kịch bản được ghép từ nhiều lớp

`generate_script()` xây prompt theo thứ tự chức năng sau:

1. `PROMPT` nền: schema, canvas 1920×1080, asset, góc camera, trạng thái đầu/cuối và action.
2. `mode_prompt()`: điều chỉnh theo loại đầu vào, có hoặc không lời đọc, giữ phase chi tiết.
3. `script_planning_rules(context)`: quy tắc phong cách cùng hợp đồng Motion Canvas và chính sách chuyển động.
4. `character_media.script_prompt()`: danh sách `@tên` khớp thư viện, `kit_id`, yêu cầu cue pose/motion.
5. Quy tắc nhánh mới, nguồn từng phase, thuyết minh gốc hoặc nghiên cứu tùy đầu vào.

Lưu ý khi đọc source: `PROMPT` nền còn câu “video không có giọng đọc”, nhưng các nhánh có narration được thay câu và bổ sung `NEW_SCRIPT_RULES`. Không thể suy ra toàn bộ chương trình đang tạo video im lặng từ riêng chuỗi prompt ban đầu.

### 4.5. JSON trung gian chứa gì?

`kich_ban.json` là kịch bản đầy đủ; danh sách scene trên giao diện chỉ là bản chiếu rút gọn. Các trường chính:

| Nhóm | Nội dung và vai trò |
|---|---|
| Toàn video | `title`, `total_duration`, `style.palette/font/notes`, metadata loại đầu vào/nghiên cứu/cảnh báo. |
| `assets[]` | ID, loại `background/character/object/effect/ui`, mô tả, `render_mode`, tùy chọn kích thước; nhân vật kit có `kit_id`, `animation_mode="kit_media"`. |
| `phases[]` | Tên, mô tả, thời lượng, camera, `branch_from`, trạng thái đầu/cuối, ghi chú và lời đọc riêng. |
| `actions[]` | `target`, `type`, `from/to`, `start/end`, easing, note; có thể thêm `motion` và cue lời đọc. |
| `character_media[]` | Cue pose/motion của từng nhân vật kit, góc nhìn và cửa sổ thời gian. |
| Trường bổ sung sau xử lý | Audio đã tạo, ảnh minh họa, quyền sở hữu đạo cụ, continuity, cụm tĩnh và media ID đã chọn. |

Action chỉ có sáu loại: `move`, `rotate`, `scale`, `fade`, `morph`, `loop`. `morph` mô tả hai đầu tư thế/hình dạng; **không phải một bộ nội suy cơ thể tự động**. LLM viết TSX sau đó phải tự dựng chuyển động trung gian phù hợp.

### 4.6. Kiểm tra và sửa JSON

Pipeline kiểm tra ID, loại asset/action, camera, target tồn tại, tổng thời lượng, khoảng thời gian action, voiceover/annotations và khả năng hiển thị trên UI. Nhân vật `@tên` phải có asset/cue trỏ đúng kit. Có tối đa **3 lần sinh kịch bản**, mỗi lần lỗi được nối lại vào prompt.

Python giữ nguyên lời đọc nguồn ở nhánh chi tiết, chuẩn hóa các cue không khớp, ước tính thời lượng từ hình ảnh/lời đọc/chữ. Giới hạn hiện có: tối đa 100 phase, 120 giây/phase, tổng 1800 giây. Một số chỉ dẫn như “tối đa 10 asset” nằm trong prompt; không phải mọi yêu cầu bằng ngôn ngữ tự nhiên đều có validator cưỡng chế tương ứng.

## 5. Background, nhân vật, ảnh tĩnh và chuyển động được tạo/tách ra sao?

### 5.1. Chọn PNG hay hình học bằng code theo từng asset

[motion_canvas_motion.SCRIPT_RULES](../motion_canvas_motion.py) yêu cầu `render_mode="png" | "code"` và lý do lựa chọn theo từng chủ thể. Quy tắc này có ưu tiên cao hơn những chỉ dẫn cũ áp dụng một phương thức cho cả phong cách.

[png_assets.normalize_assets()](../png_assets.py) bổ sung và điều chỉnh:

- Thiếu phương thức: `effect/ui` mặc định `code`; các loại khác mặc định `png`.
- Nhân vật kit giữ `png` + `kit_media`, dùng media hoàn chỉnh.
- Nhân vật thường cần chuyển động khớp/biến dạng được chuyển sang `code`, trừ ảnh minh họa upload.
- Ảnh upload dùng làm asset giữ `png`.

Vì vậy, **Art Line (`art-svg`) hiện vẫn chạy Motion Canvas**, tên ID không đồng nghĩa renderer SVG. Tương tự, không nên hiểu Art Line/Data Visualization luôn bị cấm ảnh trên mọi đường chạy: source hiện chọn phương thức theo asset. `code_only_script()` xét dữ liệu thực của kịch bản, không chỉ xét `styleId`. [render_engines.py](../render_engines.py) hiện chỉ dispatch engine `motion-canvas`.

### 5.2. Tách lớp trước khi sinh ảnh, không tự phân đoạn ảnh sau đó

Background, người, đạo cụ, UI và effect được phân tách bằng khai báo asset cùng prompt. Pipeline PNG chính không có bước segmentation tự cắt một ảnh toàn cảnh thành nền/người/đạo cụ có thể điều khiển độc lập.

Quy tắc sinh ảnh yêu cầu nền không vẽ những chủ thể đã có asset riêng; nhân vật PNG thường không vẽ kèm đạo cụ chỉ được nhắc làm điểm tiếp xúc. Những quy tắc này là **hợp đồng sinh ảnh**, không phải thuật toán chắc chắn loại được vật thể vẽ nhầm vào pixel.

### 5.3. Background

| Trường hợp | Cách xử lý |
|---|---|
| Nền PNG được sinh | Mặc định 1920×1080; yêu cầu scenery đục, không chứa chủ thể/đạo cụ tách riêng. Có thể khai báo kích thước khác bằng `image_size`. |
| Nền vẽ bằng code | LLM dựng node/path/hình học trực tiếp trong scene TSX, không gọi sinh PNG cho asset đó. |
| `@image_N ... làm nền` | Python gắn `UPLOADED_BACKGROUND_N`, giữ ảnh gốc sau chuẩn hóa EXIF/PNG, không sinh lại nội dung ảnh. Chỉ dẫn scene yêu cầu giữ tỷ lệ và hiển thị phía sau chủ thể. |

[backend/illustrations.py](../backend/illustrations.py) gắn nền theo từng phase chi tiết. Với brief không chia phase, nền được yêu cầu rõ trong brief được áp cho các phase. Validator không cho gắn action vào ID nền upload; ảnh này được coi là nền tĩnh trong schema.

Giữ nguyên tỷ lệ ảnh upload và lấp đầy khung 16:9 là hai yêu cầu có thể mâu thuẫn khi tỷ lệ nguồn khác video. Code không sinh thêm phần cảnh ngoài mép ảnh để giải quyết mâu thuẫn đó; cách dàn khung trong TSX cần được kiểm tra.

### 5.4. Ảnh tĩnh và pose PNG thông thường

[PNGAssetLibrary.prepare()](../png_assets.py) tạo thư viện dùng chung giữa các phase:

1. `image_specs()` lấy asset cần ảnh và các pose endpoint từ action `morph`.
2. Kích thước ưu tiên `image_size`, sau đó kích thước ghi trong description; mặc định asset tiền cảnh là **512×512**. Asset không phải nền có nhiều pose được mở canvas vuông theo cạnh lớn để chứa bao tư thế.
3. `asset_prompt()` ghép phong cách hình ảnh đã rút gọn, định danh chủ thể, pose cần vẽ, palette, kích thước, anchor và quy tắc ownership. Không yêu cầu sinh cả cảnh.
4. Ảnh pose đầu làm tham chiếu nhận diện cho các pose sau của cùng asset; thêm tối đa bốn ảnh upload loại `reference`, tổng tối đa năm tham chiếu.
5. Sinh ảnh qua `/generate-image` hoặc dùng cache có recipe/hash khớp; kiểm tra PNG, copy vào `assets/`, ghi manifest có kích thước, hash và `visible_bbox`.

[ImageAssetGenerator](../image_asset_generator.py) lấy endpoint/model/quality từ cấu hình; quality mặc định `medium`. Cache phụ thuộc prompt, endpoint, model, kích thước, tính trong suốt và hash tham chiếu. Cache ảnh thường nằm trong output đang dựng, không phải một kho semantic dùng chung cho mọi project.

Ảnh tiền cảnh phải có alpha thật và có vùng alpha bằng 0. Không có bước tự xóa nền khi model trả nền đục: ảnh đó bị từ chối. Nếu dịch vụ trả kích thước khác, ảnh được resize cục bộ: tiền cảnh dùng pad giữ tỷ lệ, nền resize trực tiếp. Việc đạt đúng kích thước file sau resize không chứng minh ảnh có độ chi tiết gốc tương ứng.

### 5.5. Nhân vật thường và nhân vật `@tên` là hai nhánh khác nhau

**Nhân vật thường:** pose tĩnh có thể dùng PNG. Khi cần articulated motion, normalizer chuyển sang hình học code; LLM phải dựng các bộ phận nối nhau và animate chúng. Source không tạo sẵn một rig chuẩn hoặc tự truy ra khớp từ ảnh PNG. Bước sinh scene gốc nhận manifest/mô tả, không đính kèm toàn bộ PNG cho LLM xem bằng vision.

**Nhân vật `@tên`:** [character_media.py](../character_media.py) tra thư viện dùng chung, giữ đúng `kit_id` và dùng ảnh nhân vật hoàn chỉnh. Không còn đường ghép đầu/thân/tay/chân từ kit bộ phận. Mỗi cue yêu cầu một pose PNG hoặc một hành động GIF đã review.

### 5.6. Composition: đạo cụ thuộc nhân vật hay thuộc cảnh?

[character_composition.prepare_composition()](../character_composition.py) có thể gọi thêm LLM để lập kế hoạch trước sinh PNG. Plan gắn quyền sở hữu theo khoảng chuẩn hóa 0..1 của từng cue:

| Owner | Ý nghĩa khi dựng |
|---|---|
| `actor` | Đạo cụ đã được vẽ vào pixel ảnh/GIF nhân vật; scene không vẽ bản sao. |
| `scene` | Đạo cụ là layer riêng của cảnh, do TSX/asset riêng cung cấp. |
| `hidden` | Vật đã cất/không nhìn thấy; layer riêng phải bị ẩn. |

Ví dụ nhặt điện thoại: điện thoại trên bàn thuộc scene → tới lúc cầm thì thuộc actor → cất túi thì hidden. UI thông báo, chữ trên màn hình và biểu đồ phải được tách khỏi vật lý của chiếc điện thoại.

Plan còn giữ continuity như đứng/ngồi/nằm, tay cầm và tiếp xúc với ghế/giường. Hỗ trợ scene-owned có thể được gửi làm ảnh tham chiếu; cue liền kề trong cùng phase có thể dùng ảnh cuối cue trước. Đây là hướng dẫn tạo/dàn ảnh và kiểm tra cấu trúc, chưa phải contact solver.

**Cụm tĩnh:** nếu nhân vật giữ nguyên tư thế cùng các đạo cụ không chuyển động độc lập, hệ thống có thể sinh một PNG tiền cảnh trong suốt **1536×1024** chứa cả cụm. Background, text, UI/effect vẫn riêng. Các đạo cụ đã gộp được loại khỏi danh sách cần sinh riêng khi không còn chỗ sử dụng độc lập. Cùng tư thế/bố trí có thể được dùng lại khi chỉ đổi pan/zoom camera.

Cách gộp giảm lỗi tỷ lệ và tiếp xúc của cảnh tĩnh nhưng làm mất quyền điều khiển riêng từng vật bên trong. Đổi tư thế, trao đồ hoặc vật chuyển động độc lập không phù hợp với cụm tĩnh.

### 5.7. Từ yêu cầu chuyển động đến GIF nhân vật

`prepare_media()` chọn media theo loại pose/motion, góc nhìn, trạng thái `review_passed` và composition tương thích. Khớp mô tả chính xác được ưu tiên; nếu cần, LLM chọn ứng viên tương đương về ý nghĩa. Bối cảnh hoặc thời lượng khác nhau không tự động buộc sinh lại body pixels.

Nếu chưa có media phù hợp, pipeline gọi [character_kit/chat.py](../backend/character_kit/chat.py):

1. Vision phân tích ảnh gốc để giữ nhận diện; lập `ChatPlan` cho yêu cầu.
2. Pose tĩnh: tạo một PNG hoàn chỉnh, thông thường **768×1024**, rồi review kỹ thuật và bằng vision.
3. Motion: lập **2–12 pose**, sinh **một sprite sheet PNG** chứa các pose theo lưới tối đa ba cột. Mỗi ô logic 768×1024.
4. [motion_grid.py](../backend/character_kit/motion_grid.py) tìm rãnh trong suốt/cắt khung; có cơ chế phục hồi lưới hợp lệ, căn mặt đất/khóa chân khi phù hợp và chuẩn hóa tỷ lệ chung.
5. Kiểm tra silhouette locomotion trong trường hợp có đủ cờ kế hoạch, khung trùng, crop/alpha; vision xem contact sheet và điểm nối cuối/đầu.
6. Ghi trạng thái `review_passed` hoặc `needs_revision`. Pipeline video có thể tự sửa một lần cho pose hoặc motion có composition v2; không phải mọi motion lỗi đều có cùng nhánh sửa này.
7. [character_kit_gif.py](../backend/character_kit_gif.py) đóng các khung đã duyệt thành GIF, không gọi AI thêm. File GIF được copy nguyên vào snapshot video.

`frame_duration_ms` mặc định **100 ms**, tức nhịp nguồn danh nghĩa 10 FPS; schema cho khoảng 50–1000 ms. Không có optical flow hoặc model nội suy tạo khung hình cơ thể mới giữa hai pose.

Đối chiếu dữ liệu đang có: kit `bb7f043d3bb84b16a94e8ef1260bcfaa` liên quan tab chat hiện mở có một animation `workflow="sprite_sheet"`, **6 frame**, **10 FPS**, canvas **768×1024**, trạng thái `review_passed`. Đây là ví dụ manifest cụ thể, không phải cấu hình cố định cho mọi kit.

### 5.8. GIF chuyển động và đường đi trên cảnh được điều khiển riêng

[runtime/media.tsx](../skills/render-engine/motion-canvas/runtime/media.tsx) cung cấp `KitMedia`:

- `show(cueId)` hiển thị pose; `play(cueId, seconds)` phát hành động theo timeline.
- Motion lặp dùng thời gian frame GIF để lặp; motion không lặp được kéo giãn/thu ngắn toàn bộ chuỗi để vừa cửa sổ hành động.
- TSX di chuyển root `KitMedia` bằng `x/y` đồng thời GIF cung cấp chuyển động bên trong cơ thể.
- `sceneOpacity(assetId)` ẩn/hiện đạo cụ riêng theo ownership của **đúng frame đang hiển thị** để tránh hai bản sao ở lúc nhặt/thả.
- [runtime/gif.ts](../skills/render-engine/motion-canvas/runtime/gif.ts) giải mã GIF thành các canvas frame trong bộ nhớ và cache lại; không dựa vào đồng hồ phát GIF tự do của trình duyệt.

Tách root travel khỏi gait giúp tái sử dụng GIF, nhưng hiện không có cơ chế tự khóa cadence bước chân theo quãng đường root. GIF “đi bộ” cộng root “dịch chuyển” vẫn có thể trượt chân nếu TSX chọn tốc độ không phù hợp.

### 5.9. Ảnh minh họa xuất hiện theo lời đọc

`attach_events()` nhận các lệnh hiển thị/thay/ẩn `@image_N` trong hoạt ảnh của kịch bản chi tiết. Nó dùng regex tìm cue có trong lời đọc, vị trí và chú thích; không dùng vision để hiểu ảnh. Với brief tự do không chia phase, hàm này chỉ gắn nền được chỉ định rõ, không có cùng mức xử lý cue overlay như kịch bản chi tiết.

Overlay minh họa được runtime tin cậy vẽ **sau scene Motion Canvas**, nên nằm trên scene. Nó có bố cục mặc định hoặc bounds nửa trái/phải, hiển thị một ảnh đang được chọn tại mỗi thời điểm. Đây không phải một layer tự do bất kỳ mà LLM có thể tùy ý chèn sâu giữa các bộ phận nhân vật.

## 6. Audio và đồng bộ timeline

[backend/narration.py](../backend/narration.py) dùng **VieNeu local**, giọng mặc định `Hải Đăng` hoặc `VIENEU_VOICE`, tạo WAV/cache theo text và cấu hình giọng. Nhánh hoàn chỉnh gọi narration trước sinh scene; nhánh duyệt asset riêng không tạo TTS ở bước duyệt ảnh.

1. Tạo hoặc dùng lại WAV và đo thời lượng thật.
2. Làm tròn thời lượng phase lên biên 1/30 giây.
3. Co giãn `start/end` của actions và cue nhân vật theo tỷ lệ `duration_mới / duration_cũ`.
4. Gắn file audio, hash và thời lượng vào phase; tính lại tổng video.

VieNeu adapter hiện ghi `alignment=None`. Vì vậy cue lời đọc trên **action thông thường** không được canh từ timestamp từng từ; `cue_time()` trả `None` và dùng thời gian co giãn.

Riêng cue cho ảnh minh họa được xử lý bằng `synthesize_at_cues()`: chia lời đọc tại cụm cue, TTS từng đoạn rồi nối WAV để biết chính xác thời điểm bắt đầu đoạn. Ưu điểm là đặt ảnh đúng ranh giới đoạn; nguy cơ là ngữ điệu có thể kém liền mạch giữa những đoạn tổng hợp riêng.

Điểm cần chú ý: với phase có voiceover, code đặt duration theo WAV đã đo, **không lấy max với độ dài visual ban đầu**. Vì thế audio ngắn có thể nén một hành động vốn cần nhiều thời gian. Chưa thấy bước lip-sync tự động, nhạc nền hoặc sound-effect được dựng từ trường `sound` trong luồng chính này.

## 7. Các thành phần được ghép thành scene như thế nào?

### 7.1. Prompt sinh mã cho từng phase

[motion_canvas_motion.scene_prompt()](../motion_canvas_motion.py) ghép:

- Skill/preset phong cách và contract engine.
- Định nghĩa toàn bộ asset, manifest PNG với kích thước/bounds và hợp đồng media kit.
- Phase hiện tại sau khi đồng bộ audio: camera, trạng thái, actions, annotation, cue.
- Mã scene trước đã kiểm tra, hoặc scene `branch_from` khi có, để gợi ý tính nhất quán.
- Quy tắc thế giới thực/chuyển động và danh sách motion check bắt buộc.

LLM phải trả duy nhất `{"code": "..."}` chứa module TSX hoàn chỉnh. Asset PNG dùng `asset("ID")`; nhân vật kit dùng `KitMedia`/`characterMedia("ID")`; text/biểu đồ/hình học dùng node native. Tọa độ kịch bản là góc trên trái; TSX chuyển về tâm bằng `[x-960, y-540]`.

**Phần ghép hình không phải một compositor cố định đọc JSON rồi tự tính mọi bố cục.** LLM quyết định node nào có mặt, kích thước hiển thị, thứ tự layer, camera và cách thực hiện actions trong code. Các manifest, component tin cậy và validator giới hạn code, nhưng không thay thế toàn bộ quyết định dàn cảnh.

### 7.2. Biên dịch và đóng gói

[toolchain/build.mjs](../skills/render-engine/motion-canvas/toolchain/build.mjs) phân tích source, giới hạn import/API, typecheck và build bằng toolchain TypeScript/Vite/Motion Canvas. Code sinh ra không được tùy ý fetch tài nguyên hay dùng đồng hồ/random không kiểm soát. Asset/media được xác minh hash, nhúng dưới dạng data URL do ứng dụng cấp.

Các lớp chính của một frame:

1. Nền và các layer scene do TSX dựng, theo thứ tự node/z-order trong code.
2. PNG, hình học, KitMedia, đạo cụ độc lập và text/effect trong cùng scene graph.
3. Overlay ảnh minh họa do runtime vẽ thêm lên canvas sau scene.

Audio không phát bên trong scene. Player giao diện quản lý audio riêng; project HyperFrames đặt WAV thành track audio khi xuất.

### 7.3. Timeline có thể tua và render lại

[runtime/adapter.js](../skills/render-engine/motion-canvas/runtime/adapter.js) khởi tạo `Player` và `Stage` ở 1920×1080, 30 FPS, tắt vòng RAF tự chạy. `renderAt(t)` đổi thời gian thành frame, seek playback rồi render canvas. Runtime chờ ảnh/font sẵn sàng và tuần tự hóa các yêu cầu render.

Nhờ đó preview, tua ngược, reload và xuất video dùng chung logic thời gian. Đây là tính xác định của việc phát lại scene, không phải cam kết AI sẽ sinh cùng một ảnh hoặc cùng source khi gọi lại.

### 7.4. Kiểm tra, vòng sửa và công bố

Mỗi phase có tối đa **3 lần sinh/biên dịch/kiểm tra**. Lỗi được gửi lại cùng phản hồi code trước đó để LLM sửa. Kiểm tra Chrome trong [check-motion-canvas.cjs](../frontend/scripts/check-motion-canvas.cjs) bao gồm:

- Lỗi runtime, tải tài nguyên ngoài, ảnh/font, cảnh gần như không có nội dung.
- Text native tràn canvas hoặc Rect chứa nó, tại các frame được lấy mẫu.
- Action có chuyển động hình học; articulated action cần có thay đổi tương đối giữa bộ phận hoặc frame KitMedia.
- Cùng thời điểm có cùng hash sau tua ngược và reload.

Motion check lấy bảy mốc trong mỗi cửa sổ action; cộng các mốc scene đầu/giữa/cuối và mốc khác cần thiết. Đây là **lấy mẫu**, không duyệt toàn bộ 30 frame/giây để chấm thẩm mỹ.

Chỉ sau khi đạt mới lưu/công bố `phase_N.html`, `.tsx`, `.scene.json`, `.check.json` và bundle. Các phase đã đạt có thể xuất hiện dần trong `preview.json`; `snapshot.json` đầy đủ dành cho xuất MP4. Fingerprint/hash kiểm tra script, context, bundle và tài nguyên khớp nhau trước tái sử dụng.

## 8. Từ preview hoàn chỉnh đến MP4

[JobManager.render()](../backend/jobs.py) chạy [render_hyperframes.py](../render_hyperframes.py) với snapshot đã lưu:

1. Đọc playlist hoặc phase HTML theo thứ tự; lấy duration, kích thước và WAV từ metadata.
2. Tạo project HyperFrames riêng; copy HTML/runtime/assets cần phát, không copy `.env` hoặc prompt API.
3. Tạo một composition cho mỗi phase, đặt `data-start` bằng tổng duration các phase trước. Track đồ họa nối tiếp; WAV bắt đầu tại cùng mốc phase trên track audio riêng.
4. Wrapper gọi scene qua `motion-render`/`renderAt(t)` và chờ hoàn tất trước chụp frame.
5. Chạy `hyperframes check --json`, snapshot tại giữa mỗi phase, rồi `render --fps 30 --quality delivery --workers 1`.
6. Dùng `ffprobe` kiểm tra có video, kích thước, FPS, duration và luồng audio phù hợp nếu dự kiến có thuyết minh.
7. Lưu `video.mp4` trong export job, trả `videoUrl`/`downloadUrl` qua trạng thái tác vụ.

Các phase được **nối trực tiếp** theo thời gian; bước ghép project không tự tạo dissolve hoặc match-cut giữa scene. Chuyển cảnh thị giác cần được thể hiện trong nội dung cảnh nếu muốn có.

Source đang lưu file/metadata **local** trong `storage/`; route `/api/previews/...` và `/api/exports/.../file` phục vụ kết quả. Object Storage/CDN/database riêng được mô tả trong tài liệu API là hướng triển khai dự kiến, không phải công đoạn upload đã có trong worker xuất hiện tại.

## 9. Những đường chỉnh sửa ảnh hưởng video cuối

| Thao tác | Phần được thay đổi | Cách có MP4 mới |
|---|---|---|
| Sửa kịch bản | LLM sửa JSON đầy đủ, giữ số lượng/thứ tự/ID cảnh; scope scene giữ cảnh khác và asset gốc. Lưu `scriptId` mới. | Chạy pipeline với `scriptId` mới để dựng lại media/audio/scene rồi xuất. |
| Sửa phase bằng chat | LLM nhận screenshot tại thời điểm chọn, source TSX, phase, asset, style và hội thoại. Lập plan rồi sửa scene; có thể tạo asset/media mới khi cần. | Tạo snapshot mới sau compile/check; bấm xuất video từ snapshot đó. |
| Xuất lại | Đọc preview đã dựng; không chạy lại planner hay tự áp dụng nội dung đang sửa trong input. | Render snapshot được chọn. |
| Hoàn tác phase | Khôi phục source/metadata phase từ lịch sử vào snapshot mới. | Xuất snapshot khôi phục. |

[phase_edit_worker.py](../backend/phase_edit_worker.py) tách `sceneChanges` cho sửa chữ, node, bố cục, layer/effect khỏi `actions` chuyển động kịch bản. Plan và code đều có tối đa ba lần thử tương ứng. `textChecks` xác nhận text native phải có/không có tại mốc lấy mẫu; không OCR chữ đã vẽ vào ảnh. Sửa phase giữ nguyên voiceover, audio, duration và thứ tự phase, nên không phù hợp khi yêu cầu mới cần thay lời đọc hoặc kéo dài hành động.

Snapshot sửa độc lập với JSON kịch bản nguồn và MP4 cũ; sửa preview không tự ghi đè file MP4 đã xuất. Nguồn: [script_revision_worker.py](../backend/script_revision_worker.py), [phase_edit_worker.py](../backend/phase_edit_worker.py), [usePhaseEdits.ts](../frontend/src/usePhaseEdits.ts).

## 10. Hạn chế hiện tại ảnh hưởng hình ảnh và chuyển động

### 10.1. Hình ảnh và tính nhất quán

| Hạn chế | Căn cứ từ code | Ảnh hưởng có thể thấy |
|---|---|---|
| Mention ảnh bị hiểu thành nhân vật | `mentions()` dùng regex tổng quát cho `@...`, không bỏ qua `@image_N`; `script_worker` gọi nó khi ghép prompt. | Có thể không tạo được video dùng ảnh minh họa: `@image_1` bị báo là nhân vật không tồn tại. Đã tái hiện bằng gọi hàm cục bộ với catalog giả lập rỗng, không gọi AI. |
| Asset thường sinh độc lập | Prompt ảnh đã rút gọn, chủ yếu giữ asset/pose/style; pose đầu neo các pose của cùng asset, không có một model hình học chung của cả cảnh. | Nét viền, góc nhìn, ánh sáng và tỷ lệ giữa nền/đạo cụ/người có thể lệch. Tham chiếu và prompt giảm rủi ro, không loại bỏ hoàn toàn. |
| Lập kịch bản không nhìn ảnh upload | `script_worker` gọi planner bằng chữ; reference upload chỉ được dùng ở bước ảnh. | Kịch bản có thể dành không gian hoặc yêu cầu tiếp xúc chưa phù hợp nội dung thật của ảnh nền. |
| Độ phân giải file không bằng độ chi tiết gốc | Tiền cảnh mặc định 512²; client có thể resize ảnh trả về lên kích thước yêu cầu. | Phóng to hoặc zoom dễ lộ ảnh mềm, chi tiết không đủ; tăng kích thước MP4 không phục hồi chi tiết. |
| Ảnh PNG thường chỉ được kiểm tra kỹ thuật | Kiểm tra decode/alpha/kích thước/hash, không có vòng vision review chung cho mọi background/object PNG như media kit. | Ảnh vẽ sai chủ thể, chứa đạo cụ trùng hoặc sai phối cảnh vẫn có thể qua kiểm tra file. |
| GIF giảm màu và alpha | Encoder dùng 255 màu chung, một chỉ số trong suốt, ngưỡng alpha 128, không dither. | Gradient/đổ bóng giảm sắc độ, viền alpha mềm thành viền cứng hoặc có halo. Review chính diễn ra trên PNG crop trước bước lượng tử hóa GIF. |
| Cụm tĩnh đánh đổi quyền điều khiển | Nhân vật và đạo cụ nằm chung PNG 1536×1024. | Tiếp xúc dễ thống nhất hơn nhưng không thể xoay/chỉnh riêng đạo cụ bằng một node; thay bố trí có thể phải sinh lại ảnh. |
| Nguy cơ sai tỷ lệ pose trong KitMedia | Constructor tạo `Img` với `width=height`; `show()` của pose chỉ đổi `src`. Nhánh GIF có cập nhật tỷ lệ theo kích thước giải mã, nhánh pose không có cập nhật tương đương. | Pose 768×1024 hoặc cụm 1536×1024 có nguy cơ hiển thị trong khung vuông, khác tỷ lệ khi đổi pose/GIF. Đây là điểm cần kiểm tra trực quan riêng, chưa được chứng minh bằng một render mới trong đợt phân tích này. |

### 10.2. Chuyển động và tương tác

| Hạn chế | Căn cứ từ code | Ảnh hưởng có thể thấy |
|---|---|---|
| Nguồn GIF chỉ 2–12 pose | `ChatPlan.pose_set`, mặc định 100 ms/frame, runtime chọn frame rời rạc. | Body có thể giật hoặc mang cảm giác stop-motion dù camera/root chạy mượt và MP4 là 30 FPS. |
| Không có bộ nội suy/rig cơ thể chung | PNG không được tự phân rã thành khớp; nhân vật thường articulated do LLM tự viết geometry; kit dùng ảnh hoàn chỉnh. | Mỗi cảnh phức tạp là một bài toán diễn hoạt mới; khó bảo đảm chiều dài chi, nhịp bước và biến dạng xuyên cảnh. |
| Root travel tách nhịp GIF | `KitMedia.play()` không tự tính bước từ quãng đường root. | Trượt chân, tốc độ chạy không khớp động tác, nhân vật di chuyển nhưng thiếu trọng lượng. |
| Contact/ownership còn phụ thuộc AI | Plan chỉ mô tả owner/continuity; gate xử lý visibility, không giải ra tọa độ bàn tay/đạo cụ. | Gate ngăn bản sao đúng lúc nhưng không bảo đảm vật nằm đúng trong tay; nhặt/thả vẫn có thể lệch hoặc “teleport”. |
| Một lớp nhân vật hoàn chỉnh hạn chế che khuất | KitMedia phát một ảnh/GIF của cả người và vật actor-owned. | Khó đưa một đạo cụ scene-owned xuyên giữa tay và thân đúng chiều sâu; cần đổi cách sinh media hoặc tổ chức layer. |
| Review chuyển động là proxy | `reviewMotion()` yêu cầu geometry/pose hoặc frame index đổi. Với kit, frame index đổi là bằng chứng articulation. | Có chuyển động không đồng nghĩa có gait đúng, lực hợp lý, tiếp xúc chính xác hay không rung hình. |
| Vision review chấp nhận lỗi nhỏ có chủ đích | `PRACTICAL_REVIEW` ưu tiên hành động dễ hiểu; một số sai nhịp/tỷ lệ nhỏ hoặc pose lặp được cho warning. | `review_passed` là đủ dùng theo tiêu chí hiện tại, không phải bảo đảm hoạt ảnh chất lượng cao. |
| Không có state thế giới chia sẻ qua phase | Mỗi TSX là scene riêng; code trước/branch là tham khảo bằng prompt. | Chuyển cảnh có thể đổi scale, điểm đứng hoặc tư thế dù cả hai scene đều hợp lệ riêng. |
| Phạm vi view chưa đồng nhất | `backend/character_kit/models.py` cho `back`; `character_media.script_prompt()` và `validate_cues()` chỉ nhận `front/side_left/side_right`. | Kit Studio có thể tạo góc sau nhưng luồng kịch bản video hiện từ chối cue `back`. Đây là giới hạn tích hợp cụ thể. |

### 10.3. Timing, bố cục và độ bao phủ kiểm tra

| Hạn chế | Căn cứ từ code | Ảnh hưởng có thể thấy |
|---|---|---|
| Action chưa được canh theo từng từ | VieNeu không cung cấp alignment; actions chủ yếu scale theo tỷ lệ duration. | Chỉ tay, thay trạng thái hoặc kết thúc động tác có thể không trùng câu nói mong muốn. |
| Audio quyết định duration cuối | `prepare_narration()` thay duration bằng WAV đã đo và scale actions. | Audio ngắn làm động tác gấp; audio dài làm action chậm nếu không được dàn lại về nhịp. |
| Lấy mẫu không phủ mọi frame | Bảy mốc/action cộng một số mốc scene; export snapshot chỉ ở midpoint. | Lỗi chớp hình, giao nhau hoặc ra khỏi khung trong thời gian ngắn có thể không bị bắt. |
| Text check không phải review bố cục toàn cảnh | Kiểm tra bounds của text native/container và text được chỉ định; không tự chấm tương phản, khoảng cách mọi đối tượng hay chữ trong ảnh. | Scene vẫn có thể rối, chữ bị vật khác che, bố cục yếu dù không tràn biên. |
| Chỉ dẫn tự nhiên chưa luôn thành ràng buộc máy | Camera, tiếp xúc, nhận diện và nhiều chi tiết nằm trong prompt/description. | Code compile/qua motion check nhưng chưa thực hiện đủ ý người dùng. |
| Overlay ảnh có quy tắc cứng | Regex cue, một ảnh hiển thị tại một thời điểm, vẽ sau scene. | Khó thực hiện ảnh chèn nhiều lớp/phối cảnh hoặc yêu cầu bố cục tự do; overlay có thể che chủ thể nếu TSX không chừa vùng. |
| Export cố định và dùng một worker | API giới hạn 30 FPS/`delivery`; render một Chrome worker, timeout export 60 phút. | Khó tùy chỉnh chất lượng xuất qua UI; project dài/nặng chậm hoặc hết bộ nhớ. Tăng FPS xuất riêng lẻ cũng không thêm pose nguồn. |

Giải mã GIF tạo canvas cho từng frame và giữ trong bộ nhớ; bundle/ảnh còn được nhúng data URL. Với nhiều media lớn, đây là nguồn áp lực RAM và thời gian khởi tạo, dù render một worker đã giúp giảm số Chrome instance đồng thời.

## 11. Ưu tiên cải thiện theo nguyên nhân

Các mục dưới đây là đề xuất từ phân tích, **chưa phải thay đổi đã triển khai**.

1. **Gỡ lỗi chặn và các bất nhất cụ thể trước:** loại trừ `@image_N` khỏi nhận diện nhân vật; kiểm tra tỷ lệ PNG pose/cụm tĩnh trong KitMedia; thống nhất view `back` giữa Studio và video; bảo toàn thời gian tối thiểu cần cho visual khi có TTS.
2. **Kiểm tra media sau cùng và cảnh ghép:** review cả GIF đã lượng tử hóa, thêm kiểm tra tiếp xúc/anchor/foot sliding và lấy mẫu dày quanh nhặt–thả, đổi cue, ranh giới phase. Không chỉ dùng frame index làm tín hiệu đủ cho chất lượng chuyển động.
3. **Tách dữ liệu dàn cảnh khỏi văn xuôi:** chuẩn hóa bounding box, chân đỡ, bàn tay/điểm cầm, world scale, z-order và trạng thái cuối/đầu phase thành dữ liệu có thể kiểm tra. Ownership hiện có là nền tảng tốt nhưng còn thiếu vị trí tiếp xúc.
4. **Nâng chất lượng chuyển động nguồn:** tăng số pose có ý nghĩa hoặc dùng định dạng giữ màu/alpha tốt hơn GIF; nếu cần mượt hơn, cân nhắc rig/geometry có kiểm soát hoặc nội suy được kiểm tra. Đồng bộ gait với vận tốc root trước khi chỉ tăng FPS đầu ra.
5. **Cải thiện đồng bộ lời đọc:** bổ sung forced alignment sau TTS hoặc timeline theo beat/cụm từ; tránh chỉ scale mọi action bằng cùng một tỷ lệ.
6. **Đảm bảo nhất quán thị giác:** tăng tham chiếu chung giữa các asset, review background/object quan trọng và render kiểm tra bố cục sớm ở đầu/giữa/cuối action trước khi trả chi phí cho toàn bộ video.

## 12. Nơi lần theo code và dữ liệu khi debug

| Câu hỏi | File/hàm nên bắt đầu |
|---|---|
| Gửi đầu vào và bắt đầu pipeline | [useVideoJobs.ts](../frontend/src/useVideoJobs.ts), [services.ts](../frontend/src/services.ts), [videos.py](../backend/videos.py) — `create()`, `run()`. |
| Vì sao chia cảnh/viết lời đọc như vậy? | [plant_kurzge.py](../plant_kurzge.py) — `generate_script()`, `mode_prompt()`; [script_analysis.py](../script_analysis.py). |
| Phong cách/engine nào thực sự được áp? | [render_style.py](../render_style.py), [render_engines.py](../render_engines.py), `render_config.json` của snapshot. |
| Vì sao asset là PNG hoặc code? | [png_assets.py](../png_assets.py) — `normalize_assets()`, `image_specs()`; [motion_policy.py](../motion_policy.py). |
| Vì sao đạo cụ bị vẽ trùng/biến mất? | [character_composition.py](../character_composition.py), [character_media.py](../character_media.py), [media.tsx](../skills/render-engine/motion-canvas/runtime/media.tsx). |
| Vì sao nhân vật đổi pose hoặc GIF sai? | [character_kit/chat.py](../backend/character_kit/chat.py), [prompts.py](../backend/character_kit/prompts.py), [motion_grid.py](../backend/character_kit/motion_grid.py), [character_kit_gif.py](../backend/character_kit_gif.py). |
| Vì sao lệch lời đọc? | [narration.py](../backend/narration.py) — `prepare_narration()`, `synthesize_at_cues()`. |
| Vì sao code bị từ chối/animation chưa đạt? | [motion_canvas_motion.py](../motion_canvas_motion.py), [build.mjs](../skills/render-engine/motion-canvas/toolchain/build.mjs), [check-motion-canvas.cjs](../frontend/scripts/check-motion-canvas.cjs), [motion-quality.cjs](../frontend/scripts/motion-quality.cjs). |
| Vì sao preview đúng nhưng MP4 sai? | [adapter.js](../skills/render-engine/motion-canvas/runtime/adapter.js), [render_hyperframes.py](../render_hyperframes.py), [jobs.py](../backend/jobs.py). |

Các artifact hữu ích trong output hiện tại:

- `storage/scripts/<id>/`: input, references, job, JSON kịch bản; revision có thêm dữ liệu nguồn/phiên bản.
- `storage/graphics/<id>/`: metadata job và worker log; output preview có thể là thư mục đặt tên theo tiêu đề kèm ID, được tìm qua `resolve_output()`.
- `storage/previews/<tên--id>/`: `kich_ban.json`, `render_config.json`, `prompts/image_*.txt`, `prompts/phase_N.txt`, phản hồi/lỗi phase, `generated_images/`, `png_assets.json`, `character_composition.json`, `character_media.json`, `.tsx/.html/.check.json`, `assets/`, snapshot và token usage tùy tác vụ.
- `storage/character_kit_requests/<kit_id>/` và `skills/templates/character_kits/<kit_id>/kit/`: workspace tạo media, chat, prompt/response, source, preset, animation, review; media được xuất bản vào thư viện và copy vào snapshot khi dùng.
- `storage/exports/<id>/`: metadata, render log, `video.mp4` và project HyperFrames tương ứng.
- `storage/phase_edits/<id>/operations/<requestId>/`: plan sửa, ảnh chụp tại thời điểm yêu cầu và kết quả thao tác.

Các thư mục `videos/` có thể chứa output từ đường chạy cũ. Khi phân tích một video cụ thể, cần đọc `renderer`, `render_config.json` và source của **snapshot đã xuất**, thay vì suy ra từ tên folder, README hoặc cấu hình phong cách hiện tại.
