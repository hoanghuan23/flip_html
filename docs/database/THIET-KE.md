# Thiết kế database của Agent video

Tài liệu mô tả chi tiết database riêng của Agent video: mục đích từng bảng, từng cột, ràng buộc, quan hệ, hành vi khi xóa, các luồng nghiệp vụ và truy vấn mẫu.

| File | Nội dung |
|---|---|
| [schema.sql](schema.sql) | Câu lệnh tạo 16 bảng, 1 view. Đây là nguồn chuẩn; tài liệu này giải thích nó |
| [schema_test.sql](schema_test.sql) | 30 kiểm tra theo tình huống thật, đạt trên Postgres 15 |
| [ERD.drawio](ERD.drawio) | Sơ đồ quan hệ: trang 1 dự án và kết quả, trang 2 tác vụ và chat, trang 3 đủ cột |
| [make_erd.py](make_erd.py) | Sinh lại `ERD.drawio` từ `schema.sql`: `python make_erd.py` |

Mục lục

1. [Phạm vi và nguyên tắc](#1-phạm-vi-và-nguyên-tắc)
2. [Quy ước chung](#2-quy-ước-chung)
3. [Tổng quan các bảng](#3-tổng-quan-các-bảng)
4. [Mô tả từng bảng](#4-mô-tả-từng-bảng)
5. [View token_usage](#5-view-token_usage)
6. [Toàn vẹn dữ liệu giữa các user](#6-toàn-vẹn-dữ-liệu-giữa-các-user)
7. [Hành vi khi xóa](#7-hành-vi-khi-xóa)
8. [Luồng nghiệp vụ](#8-luồng-nghiệp-vụ)
9. [Truy vấn mẫu](#9-truy-vấn-mẫu)
10. [Ánh xạ từ dữ liệu file hiện tại](#10-ánh-xạ-từ-dữ-liệu-file-hiện-tại)
11. [Cài đặt và kiểm thử](#11-cài-đặt-và-kiểm-thử)
12. [Giới hạn và việc còn lại](#12-giới-hạn-và-việc-còn-lại)

---

## 1. Phạm vi và nguyên tắc

**Phạm vi.** Database này chỉ phục vụ Agent video (dự án `gen_video_animation`). Agent bản đồ, Agent magazine và các agent sau này mỗi agent một database riêng. Các agent dùng chung duy nhất giá trị `user_id` do hệ thống lớn cấp.

**Nguyên tắc thiết kế**

| Nguyên tắc | Áp dụng |
|---|---|
| Bám nghiệp vụ | Mỗi bảng là một thứ người dùng thấy trên giao diện: dự án, kịch bản, preview, MP4, phong cách, nhân vật, cuộc chat. Không có bảng trung gian chung chung |
| Không ghi đè | Mỗi lần chạy là một dòng `jobs` mới. Mỗi lần sửa kịch bản, sửa cảnh, sửa phong cách tạo một bản mới. Bản cũ còn để xem lại và chọn lại |
| Chọn bản bằng con trỏ | Bản đang dùng của dự án nằm ở `projects.script_id`, `projects.snapshot_id`; của phong cách ở `styles.published_revision` |
| Database giữ ranh giới user | Khóa ngoại kép kèm `user_id` hoặc `project_id` chặn dùng key, dự án, kịch bản, preview của user hoặc dự án khác, kể cả khi code có lỗi |
| File nằm ngoài database | Ảnh, HTML cảnh, audio, GIF, MP4 lưu trong thư mục lưu trữ. Bảng chỉ giữ đường dẫn tương đối (`storage_key`) và thông tin kiểm tra (kích thước, sha256) |
| Không đoán số liệu | Token không đo được thì để NULL, không điền 0 |
| Không trigger | Mọi ràng buộc là khóa chính, khóa ngoại, UNIQUE, CHECK, chỉ mục một phần; đọc `schema.sql` là thấy đủ quy tắc |

**Agent không quản lý đăng nhập.** Hệ thống lớn kiểm tra đăng nhập, rồi gọi agent kèm hai header `X-Service-Token` và `X-User-Id`. Agent ghi `X-User-Id` vào cột `user_id`.

---

## 2. Quy ước chung

| Quy ước | Ý nghĩa |
|---|---|
| `id uuid DEFAULT gen_random_uuid()` | Khóa chính của hầu hết bảng. `gen_random_uuid()` có sẵn từ Postgres 13 |
| `id bigint GENERATED ALWAYS AS IDENTITY` | Dùng cho bảng ghi nhiều, đọc theo thứ tự: `messages`, `usage` |
| `user_id text` | Mã user của hệ thống lớn. Không được rỗng (`CHECK (user_id <> '')`) |
| `external_id text` | Mã do giao diện tạo (`projectId`). Agent dùng `uuid` nội bộ, giao diện vẫn dùng mã của mình |
| `storage_key text` | Đường dẫn tương đối trong thư mục lưu trữ, ví dụ `users/ab12.../exports/<job>/video.mp4` |
| `created_at`, `updated_at`, `finished_at` | `timestamptz`, lưu theo UTC |
| `jsonb` | Dữ liệu có cấu trúc thay đổi theo phiên bản code (cảnh của kịch bản, danh sách cảnh của preview, thiết kế phong cách). Phần cần lọc hoặc nối bảng đều là cột riêng |
| Tên cột có `_id` | Khóa ngoại tới bảng tương ứng |
| Cột "được để trống" | Trong bảng mô tả dưới đây, cột Null = "có" nghĩa là cho phép NULL |

---

## 3. Tổng quan các bảng

| Nhóm | Bảng | Mỗi dòng là | Chức năng trên giao diện |
|---|---|---|---|
| Key và phong cách | `provider_configs` | một key AI của một user | Thiết lập provider và key |
| | `styles` | một phong cách | Danh sách chọn phong cách |
| | `style_revisions` | một bản của phong cách | Tạo/sửa phong cách bằng chat, cải tiến Skill |
| Dự án và kết quả | `projects` | một dự án video, cũng là một phiên làm việc | Thư viện dự án, mở lại dự án |
| | `images` | một ảnh tải lên | Đính kèm ảnh |
| | `step_results` | một JSON trung gian khi viết kịch bản | Không hiển thị; dùng lại để đỡ tốn token |
| | `scripts` | một bản kịch bản | Xem, sửa, hoàn tác kịch bản |
| | `snapshots` | một bản preview (các cảnh animation) | Xem cảnh, sửa cảnh |
| | `exports` | một MP4 xuất thành công | Xem, tải MP4 |
| Tác vụ, token, chat | `jobs` | một lần chạy | Tiến độ, nút Dừng, lịch sử chạy |
| | `job_events` | một sự kiện tiến độ | SSE `/events` |
| | `usage` | số token của một phần việc | Báo cáo token |
| | `chats` | một cuộc chat | Bốn màn hình chat |
| | `messages` | một câu chat | Lịch sử chat |
| Thư viện nhân vật | `characters` | một nhân vật | Thư viện nhân vật |
| | `character_outputs` | một tư thế PNG hoặc chuyển động GIF | Thẻ kết quả của nhân vật |

Quan hệ chính (chi tiết ở [ERD.drawio](ERD.drawio)):

```text
provider_configs 1──n projects 1──n scripts 1──n snapshots 1──n exports
                         │  ↑ script_id, snapshot_id: bản đang chọn
                         ├──n images, step_results
                         └──n jobs 1──n job_events, usage
styles 1──n style_revisions 1──n snapshots (bản phong cách đã dùng)
chats 1──n messages      chats gắn với: preview (phase_edit), phong cách (style),
                                         preview + phong cách (skill), nhân vật (character)
characters 1──n character_outputs
```

---

## 4. Mô tả từng bảng

Cách đọc bảng cột: **Null** = cột được để trống; **Mặc định** = giá trị khi không truyền.

### 4.1. `provider_configs` — key AI của user

Mỗi user lưu được nhiều key. Không có key mặc định: mỗi dự án bắt buộc chọn một key. Key được mã hóa trước khi lưu, API chỉ trả 4 ký tự cuối. Xóa key là xóa mềm: giữ dòng để lịch sử tác vụ vẫn biết đã dùng key nào, nhưng xóa phần key đã mã hóa.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Khóa chính |
| `user_id` | text | | | Chủ key |
| `provider` | text | | | Nhà cung cấp, hiện là `codex` |
| `name` | text | | | Tên user đặt cho key |
| `model` | text | | | Model dùng với key |
| `endpoint_id` | text | | `'default'` | Máy chủ AI, phải nằm trong danh sách cho phép (`VIDEO_AI_ENDPOINTS`) |
| `key_sealed` | bytea | có | | Key đã mã hóa bằng `AGENT_KEY_SECRET`. NULL sau khi xóa |
| `key_last4` | text | | | 4 ký tự cuối để user nhận ra key |
| `created_at`, `updated_at` | timestamptz | | `now()` | |
| `deleted_at` | timestamptz | có | | Thời điểm xóa mềm |

Ràng buộc:
- `UNIQUE (id, user_id)`: đích của khóa ngoại kép từ `projects`, `chats` và `jobs`.
- Chỉ mục `(user_id)`: liệt kê key của user.

Key cho một lần chạy:
- Tác vụ trong dự án: key của dự án (`projects.provider_config_id`, bắt buộc có).
- Tác vụ ngoài dự án (chat phong cách, chat nhân vật): key chọn khi mở cuộc chat (`chats.provider_config_id`, bắt buộc có).
- Key đã chọn bị xóa thì tác vụ báo lỗi "key đã bị xóa, hãy chọn key khác"; không tự chuyển sang key khác.

Không bao giờ dùng key trong `.env` hay key của user khác. Key thực dùng được ghi lại ở `jobs.provider_config_id`.

### 4.2. `styles` — phong cách

Gồm phong cách có sẵn và phong cách user tạo bằng chat.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | text | | | Mã phong cách, ví dụ `art_line`. Phong cách user tạo có mã do agent sinh |
| `user_id` | text | có | | NULL: phong cách có sẵn, mọi user thấy. Có giá trị: phong cách riêng của user đó |
| `name` | text | | | Tên hiển thị |
| `category_ids` | text[] | | `'{}'` | Các nhóm chủ đề cho phép dùng phong cách này |
| `source_style_id` | text | có | | Phong cách gốc khi user sửa từ một phong cách khác |
| `published_revision` | integer | có | | Bản đang hiện trong danh sách chọn. NULL: còn là bản nháp, chưa lưu |
| `created_at`, `updated_at` | timestamptz | | `now()` | |

Ràng buộc:
- `source_style_id → styles(id)`.
- `(id, published_revision) → style_revisions(style_id, revision)`, `DEFERRABLE INITIALLY DEFERRED`: con trỏ chỉ trỏ được tới bản có thật của chính phong cách đó. Được kiểm tra lúc commit, nên trong cùng giao dịch có thể tạo phong cách trước, thêm bản sau.

Danh sách phong cách user thấy: `user_id IS NULL OR user_id = :user`, và `published_revision IS NOT NULL`.

Nhóm chủ đề (`categories`) không có bảng: vẫn đọc từ `config/style_config.json` vì gắn với code dựng hình. Phong cách có sẵn được nạp từ file này vào bảng khi khởi động (thêm mới hoặc cập nhật theo `id`).

### 4.3. `style_revisions` — các bản của phong cách

Mỗi lượt chat tạo/sửa phong cách, mỗi lần tạo lại ảnh mẫu có thay đổi thiết kế, mỗi lần cải tiến Skill thành công thêm một bản. Bản cũ không bị sửa.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `style_id` | text | | | Phong cách. Khóa chính cùng `revision` |
| `revision` | integer | | | Số thứ tự bản, từ 1, > 0 |
| `design` | jsonb | | | Thiết kế phong cách (nội dung `style.json`) |
| `skill` | text | | `''` | Quy tắc tạo hình và chuyển động (nội dung `SKILL.md`) |
| `preview_key` | text | có | | Ảnh mẫu của bản này |
| `job_id` | uuid | có | | Tác vụ tạo ra bản này. NULL với phong cách có sẵn |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `PRIMARY KEY (style_id, revision)`; `style_id → styles ON DELETE CASCADE`; `job_id → jobs ON DELETE SET NULL`.

Số bản tiếp theo: `SELECT coalesce(max(revision), 0) + 1 FROM style_revisions WHERE style_id = :id`, chạy trong giao dịch có khóa dòng `styles` (`SELECT ... FOR UPDATE`) để hai lượt chat không lấy trùng số.

### 4.4. `projects` — dự án, cũng là phiên làm việc

Một dự án là một phiên làm việc lâu dài: đóng ứng dụng, hôm sau mở lại đúng dự án và làm tiếp.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Khóa chính nội bộ |
| `user_id` | text | | | Chủ dự án |
| `external_id` | text | | | `projectId` do giao diện tạo |
| `title` | text | | `''` | Tiêu đề, lấy từ kịch bản đang chọn |
| `content` | text | | `''` | Nội dung người dùng nhập để tạo video |
| `category_id` | text | có | | Nhóm chủ đề đã chọn |
| `style_id` | text | có | | Phong cách đã chọn |
| `provider_config_id` | uuid | | | Key dùng cho mọi lần chạy của dự án. Bắt buộc chọn khi tạo dự án, đổi được về sau |
| `script_id` | uuid | có | | Kịch bản đang chọn |
| `snapshot_id` | uuid | có | | Preview đang chọn |
| `created_at`, `updated_at` | timestamptz | | `now()` | |

Ràng buộc:
- `UNIQUE (user_id, external_id)`: hai user trùng `projectId` không đụng nhau; cùng user thì một mã là một dự án.
- `UNIQUE (id, user_id)`: đích của khóa ngoại kép từ `jobs`, `chats`.
- `(provider_config_id, user_id) → provider_configs(id, user_id)`: chỉ dùng được key của chính chủ dự án.
- `(script_id, id) → scripts(id, project_id)`, `(snapshot_id, id) → snapshots(id, project_id)`: chỉ chọn được kịch bản, preview của chính dự án này.
- `style_id → styles(id)`.

### 4.5. `images` — ảnh tải lên

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã ảnh trả cho giao diện, gửi lại trong `images[].imageId` |
| `project_id` | uuid | | | Dự án |
| `number` | integer | | | Số thứ tự ảnh do giao diện gửi |
| `kind` | text | | | `reference`: ảnh tham khảo; `illustration`: ảnh minh họa đặt vào cảnh |
| `filename` | text | | | Tên file gốc |
| `storage_key` | text | | | Nơi lưu |
| `mime` | text | | | Ví dụ `image/png` |
| `bytes` | bigint | | | Kích thước |
| `sha256` | text | | | Mã băm nội dung |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `UNIQUE (project_id, kind, number)`: tải lại cùng số thứ tự thì ghi đè đúng dòng đó (`ON CONFLICT ... DO UPDATE`). `project_id → projects ON DELETE CASCADE`.

### 4.6. `characters` — nhân vật

Thư viện nhân vật của một user, dùng chung cho mọi dự án của user đó.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã nhân vật (`kit_id`) |
| `user_id` | text | | | Chủ nhân vật |
| `name` | text | | `''` | Tên nhân vật |
| `origin` | text | | | `upload`: kit tải sẵn; `ai`: tạo bằng chat từ ảnh nguồn |
| `reference_key` | text | | | Ảnh nguồn |
| `created_at`, `updated_at` | timestamptz | | `now()` | |

Ràng buộc: `UNIQUE (id, user_id)`: đích của khóa ngoại kép từ `chats`.

### 4.7. `character_outputs` — tư thế và chuyển động

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã thẻ kết quả (`output_id`) |
| `character_id` | uuid | | | Nhân vật |
| `job_id` | uuid | có | | Tác vụ tạo ra kết quả |
| `kind` | text | | | `pose`: tư thế PNG; `animation`: chuyển động GIF |
| `name` | text | | `''` | Tên thẻ |
| `base_output_id` | uuid | có | | Kết quả làm mẫu khi "chỉnh tiếp từ kết quả có sẵn" (`basePresetId`) |
| `storage_key` | text | | | File PNG/GIF |
| `review` | text | có | | Kết quả tự kiểm tra: `review_passed` hoặc `needs_revision` |
| `hidden` | boolean | | `false` | Đã gỡ khỏi thư viện. File và lịch sử vẫn giữ |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `character_id → characters ON DELETE CASCADE`; `base_output_id → character_outputs ON DELETE SET NULL`; `job_id → jobs ON DELETE SET NULL`. Chỉ mục `(character_id)`.

### 4.8. `chats` — cuộc chat

Bốn màn hình chat dùng chung bảng này, phân biệt bằng `kind`. Mỗi loại gắn với đúng thứ nó đang sửa.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã phiên chat (`session_id`, `draft_id`) |
| `user_id` | text | | | Chủ cuộc chat |
| `kind` | text | | | `phase_edit`, `style`, `skill`, `character` |
| `project_id` | uuid | có | | Dự án (bắt buộc với `phase_edit`, `skill`) |
| `snapshot_id` | uuid | có | | Preview đang sửa hoặc phân tích (bắt buộc với `phase_edit`, `skill`) |
| `style_id` | text | có | | Phong cách (bắt buộc với `style`, `skill`) |
| `character_id` | uuid | có | | Nhân vật (bắt buộc với `character`) |
| `provider_config_id` | uuid | có | | Key của cuộc chat ngoài dự án (`style`, `character`). Chat trong dự án (`phase_edit`, `skill`) để trống, dùng key của dự án |
| `revision` | integer | | `0` | Tăng sau mỗi lượt. Giao diện gửi kèm `revision` đang thấy; khác thì từ chối để không sửa trên bản cũ |
| `created_at`, `updated_at` | timestamptz | | `now()` | |

Ràng buộc:
- CHECK theo `kind`:

  | `kind` | Bắt buộc có |
  |---|---|
  | `phase_edit` | `project_id`, `snapshot_id` |
  | `skill` | `project_id`, `snapshot_id`, `style_id` |
  | `style` | `style_id` |
  | `character` | `character_id` |

- `(project_id, user_id) → projects(id, user_id) ON DELETE CASCADE`.
- `(character_id, user_id) → characters(id, user_id) ON DELETE CASCADE`.
- `(provider_config_id, user_id) → provider_configs(id, user_id)`: chỉ dùng được key của chính user.
- `CHECK ((project_id IS NULL) = (provider_config_id IS NOT NULL))`: chat ngoài dự án bắt buộc chọn key; chat trong dự án không có key riêng.
- `(snapshot_id, project_id) → snapshots(id, project_id) ON DELETE CASCADE`: preview phải thuộc đúng dự án của cuộc chat.
- `style_id → styles ON DELETE CASCADE`.
- Chỉ mục `(user_id, kind)`: liệt kê các phiên chat của user theo loại (ví dụ `kit-sessions`).

Lượt chat đang chạy, lỗi hay xong đọc từ tác vụ mới nhất của cuộc chat (`jobs.chat_id`), không lưu trạng thái riêng ở `chats`.

### 4.9. `messages` — câu chat

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | bigint | | tự tăng | Khóa chính, cũng là thứ tự câu |
| `chat_id` | uuid | | | Cuộc chat |
| `thread` | text | | `''` | Mã cảnh trong chat sửa cảnh. Rỗng với chat khác |
| `role` | text | | | `user` hoặc `assistant` |
| `text` | text | | `''` | Nội dung |
| `attachments` | jsonb | | `'[]'` | Ảnh tham khảo, mục đề xuất được chọn, tư thế làm mẫu... |
| `job_id` | uuid | có | | Tác vụ xử lý câu này |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `chat_id → chats ON DELETE CASCADE`; `job_id → jobs ON DELETE SET NULL`. Chỉ mục `(chat_id, thread, id)`: đọc hội thoại của một cảnh theo thứ tự.

### 4.10. `jobs` — tác vụ, một lần chạy

Mọi việc chạy nền đều là một dòng ở đây. Không ghi đè: chạy lại là thêm dòng mới, nên bảng này cũng là lịch sử chạy.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã tác vụ trả cho giao diện |
| `user_id` | text | | | Chủ tác vụ |
| `project_id` | uuid | có | | Dự án. NULL với tác vụ phong cách, nhân vật |
| `chat_id` | uuid | có | | Cuộc chat sinh ra tác vụ |
| `parent_id` | uuid | có | | Tác vụ cha. Tạo video là cha của kịch bản, đồ họa, xuất MP4 |
| `kind` | text | | | Loại tác vụ, xem bảng dưới |
| `request_id` | text | có | | Mã yêu cầu của giao diện, chống gửi trùng |
| `status` | text | | `'queued'` | Trạng thái, xem bảng dưới |
| `stage` | text | | `''` | Bước đang làm hoặc dừng lại, ví dụ `research`, `phase_2`, `render` |
| `progress` | integer | | `0` | Phần trăm 0–100 |
| `input` | jsonb | | `'{}'` | Yêu cầu gửi vào (nội dung, phong cách, cấu hình xuất...) |
| `result` | jsonb | có | | Kết quả nhỏ không có bảng riêng: đề xuất cải tiến Skill, ảnh chờ duyệt của đồ họa |
| `error` | text | có | | Thông báo lỗi |
| `provider_config_id` | uuid | | | Key đã dùng: key của dự án, hoặc key của cuộc chat ngoài dự án |
| `model` | text | | `''` | Model đã dùng |
| `cancel_requested` | boolean | | `false` | Người dùng bấm Dừng; worker kiểm tra cờ này để dừng |
| `created_at` | timestamptz | | `now()` | Lúc nhận yêu cầu |
| `started_at`, `finished_at` | timestamptz | có | | Lúc bắt đầu chạy, lúc kết thúc |
| `updated_at` | timestamptz | | `now()` | |

Giá trị `kind`:

| `kind` | Chức năng | Kết quả ghi vào |
|---|---|---|
| `video` | Tạo video trọn gói (`/api/videos`) | Tác vụ cha; kết quả ở các tác vụ con |
| `script` | Tạo kịch bản | `scripts`, `step_results` |
| `script_revision` | Sửa kịch bản, hoàn tác | `scripts` |
| `graphics` | Dựng đồ họa và animation | `snapshots`; ảnh chờ duyệt ở `result` |
| `export` | Xuất MP4 | `exports` |
| `phase_edit` | Một lượt sửa cảnh | `snapshots` mới, `messages` |
| `skill_improvement` | Phân tích hoặc áp dụng cải tiến Skill | `result` (đề xuất), `style_revisions` |
| `style` | Một lượt chat tạo/sửa phong cách, tạo lại ảnh mẫu | `style_revisions`, `messages` |
| `character` | Một lượt chat tạo tư thế, chuyển động | `character_outputs`, `messages` |

Giá trị `status`:

| `status` | Ý nghĩa | Giá trị trong code hiện tại |
|---|---|---|
| `queued` | Chờ worker | `queued` |
| `running` | Đang chạy | `running` |
| `waiting_for_user` | Chờ người dùng duyệt | `awaiting_confirmation` |
| `succeeded` | Xong | `succeeded`, `idle` |
| `rejected` | Nội dung bị từ chối | `rejected` |
| `failed` | Lỗi | `failed` |
| `cancelled` | Đã dừng | `cancelled` |

Ràng buộc:
- `UNIQUE (user_id, request_id)`: bấm gửi hai lần với cùng mã chỉ tạo một tác vụ. `request_id` NULL không bị chặn.
- `(project_id, user_id) → projects(id, user_id) ON DELETE CASCADE`: không tạo được tác vụ trong dự án của user khác.
- `(provider_config_id, user_id) → provider_configs(id, user_id)`: không dùng được key của user khác.
- `parent_id → jobs ON DELETE CASCADE`; `chat_id → chats ON DELETE SET NULL`.
- Chỉ mục `(project_id, kind, created_at)`: lần chạy mới nhất theo loại.
- Chỉ mục một phần `one_active_job (project_id, kind)` cho tác vụ gốc `script`, `graphics`, `video` đang `queued`, `running`, `waiting_for_user`: mỗi dự án chỉ chạy một việc mỗi loại. Tác vụ con (`parent_id` có giá trị) không bị tính, nên tác vụ video và tác vụ kịch bản con của nó cùng tồn tại được.

### 4.11. `job_events` — tiến độ

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `job_id` | uuid | | | Tác vụ |
| `seq` | integer | | | Số thứ tự trong tác vụ, từ 1 |
| `type` | text | | | `stage`, `phase_published`, `error`... |
| `data` | jsonb | | `'{}'` | Chi tiết sự kiện |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `PRIMARY KEY (job_id, seq)`; `job_id → jobs ON DELETE CASCADE`.

SSE `/api/projects/{id}/events` vẫn gửi toàn bộ trạng thái dự án; bảng này giữ lịch sử để xem lại lần chạy lỗi dừng ở đâu.

### 4.12. `usage` — token đã dùng

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | bigint | | tự tăng | Khóa chính |
| `job_id` | uuid | | | Tác vụ |
| `stage` | text | | | Giai đoạn: `script`, `graphics`, `narration`, `character`... |
| `operation` | text | | `''` | Mã yêu cầu trong giai đoạn, ví dụ `research`, `outline` |
| `phase` | text | | `''` | Cảnh. Rỗng nếu dùng chung cho cả video |
| `model` | text | | `''` | Model của lần gọi. Rỗng thì lấy `jobs.model` |
| `requests` | integer | | `0` | Số lần gọi AI |
| `failures` | integer | | `0` | Số lần gọi lỗi |
| `input_tokens`, `output_tokens`, `cached_tokens` | bigint | có | | Token vào, ra, đọc từ cache. NULL: không đo được |
| `generation_attempts`, `generation_failures` | integer | có | | Số lần tạo ảnh và số lần lỗi (nhân vật) |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `UNIQUE (job_id, stage, operation, phase)`: ghi lại khi chạy tiếp sau gián đoạn thì cộng dồn vào đúng dòng (`ON CONFLICT ... DO UPDATE`), không tạo dòng trùng. `job_id → jobs ON DELETE CASCADE`.

### 4.13. `step_results` — JSON trung gian để dùng lại

Khi viết kịch bản, agent qua nhiều bước (nghiên cứu, dàn ý...). Kết quả từng bước được lưu theo `input_hash` = băm của (tên bước, model, đầu vào, prompt). Chạy lại với cùng giá trị thì lấy JSON đã lưu, không gọi AI.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `project_id` | uuid | | | Dự án |
| `input_hash` | text | | | Mã băm đầu vào. Khóa chính cùng `project_id` |
| `name` | text | | | Tên bước |
| `data` | jsonb | | | Kết quả JSON |
| `job_id` | uuid | có | | Tác vụ đã tạo ra |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `PRIMARY KEY (project_id, input_hash)`; `project_id → projects ON DELETE CASCADE`; `job_id → jobs ON DELETE SET NULL`.

Kết quả bị từ chối hoặc lỗi mạng không được lưu, để lần sau thử lại.

### 4.14. `scripts` — các bản kịch bản

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã kịch bản (`scriptId`, `baseScriptId`) |
| `project_id` | uuid | | | Dự án |
| `job_id` | uuid | có | | Tác vụ tạo ra bản này |
| `base_id` | uuid | có | | Bản được sửa. NULL với bản tạo mới |
| `operation` | text | | | `create`, `edit` (sửa toàn bộ), `edit_scene` (sửa một cảnh), `undo` (hoàn tác) |
| `scene_id` | text | có | | Cảnh được sửa khi `edit_scene` |
| `instruction` | text | | `''` | Yêu cầu sửa của người dùng |
| `title` | text | | `''` | Tiêu đề kịch bản |
| `data` | jsonb | | | Các cảnh, lời đọc, thời lượng (nội dung `kich_ban.json`) |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `UNIQUE (id, project_id)`: đích của khóa ngoại kép; `project_id → projects ON DELETE CASCADE`; `base_id → scripts`; `job_id → jobs ON DELETE SET NULL`.

Hoàn tác không xóa bản nào: thêm một bản `undo` có `data` giống bản muốn quay về, `base_id` là bản hiện tại. Lịch sử luôn đi một chiều.

### 4.15. `snapshots` — các bản preview

Một preview là bộ cảnh animation dựng từ một kịch bản. Đồ họa công bố cảnh dần (`complete = false`); xong thì `complete = true`. Mỗi lượt sửa cảnh tạo preview mới với `parent_id` là bản trước.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Mã preview (`snapshotId`) |
| `project_id` | uuid | | | Dự án |
| `job_id` | uuid | có | | Tác vụ tạo ra |
| `script_id` | uuid | | | Kịch bản dùng để dựng |
| `parent_id` | uuid | có | | Preview trước khi sửa cảnh |
| `style_id` | text | | | Phong cách đã dùng |
| `style_revision` | integer | | | Bản phong cách đã dùng |
| `complete` | boolean | | `false` | Đã đủ mọi cảnh |
| `total_phases` | integer | | | Tổng số cảnh |
| `duration` | numeric(10,3) | | `0` | Tổng thời lượng, giây |
| `phases` | jsonb | | `'[]'` | Từng cảnh: mã, tên, thời lượng, file HTML, audio |
| `storage_key` | text | | | Thư mục chứa HTML và tài nguyên |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc:
- `UNIQUE (id, project_id)`: đích của khóa ngoại kép.
- `(script_id, project_id) → scripts(id, project_id)`: dựng từ kịch bản của chính dự án.
- `(style_id, style_revision) → style_revisions`: ghi đúng bản phong cách đã dùng; phong cách đổi về sau, preview cũ vẫn biết mình dựng bằng bản nào; không xóa được phong cách còn preview dùng.
- `project_id → projects ON DELETE CASCADE`; `parent_id → snapshots`; `job_id → jobs ON DELETE SET NULL`.
- Chỉ mục `(project_id, created_at)`.

### 4.16. `exports` — MP4 đã xuất

Chỉ có MP4 xuất **thành công**. Lần xuất lỗi chỉ nằm ở `jobs`, nhờ vậy video tốt trước đó (`lastSuccessfulExport`) luôn còn.

| Cột | Kiểu | Null | Mặc định | Mô tả |
|---|---|---|---|---|
| `id` | uuid | | ngẫu nhiên | Khóa chính |
| `project_id` | uuid | | | Dự án |
| `job_id` | uuid | có | | Tác vụ xuất. Mỗi tác vụ tối đa một MP4 |
| `snapshot_id` | uuid | | | Preview được xuất |
| `config` | jsonb | | `'{}'` | Cấu hình xuất: FPS, chất lượng |
| `storage_key` | text | | | File MP4 |
| `bytes` | bigint | | | Kích thước |
| `duration` | numeric(10,3) | | | Thời lượng, giây |
| `width`, `height` | integer | | | Kích thước khung hình |
| `created_at` | timestamptz | | `now()` | |

Ràng buộc: `job_id UNIQUE`; `(snapshot_id, project_id) → snapshots(id, project_id)`; `project_id → projects ON DELETE CASCADE`; `job_id → jobs ON DELETE SET NULL`. Chỉ mục `(project_id, created_at)`.

---

## 5. View `token_usage`

Tổng token theo ngày, gộp theo user, dự án, loại tác vụ, key và model.

| Cột | Ý nghĩa |
|---|---|
| `user_id`, `project_id`, `kind`, `provider_config_id` | Lấy từ `jobs` |
| `model` | `usage.model`, rỗng thì lấy `jobs.model` |
| `day` | Ngày tạo tác vụ (UTC) |
| `jobs` | Số tác vụ |
| `requests` | Số lần gọi AI |
| `input_tokens`, `output_tokens`, `cached_tokens` | Tổng token đo được |
| `rows_not_measured` | Số dòng không đo được token. Khác 0 nghĩa là tổng đang thấp hơn thực tế |

`sum()` bỏ qua NULL, nên tổng chỉ gồm phần đo được; `rows_not_measured` cho biết còn thiếu bao nhiêu phần.

---

## 6. Toàn vẹn dữ liệu giữa các user

Code luôn lọc theo `user_id`. Database chặn thêm ở các chỗ sau, để lỗi code cũng không làm lộ hoặc dùng nhầm dữ liệu của user khác:

| Khóa ngoại | Chặn |
|---|---|
| `projects (provider_config_id, user_id) → provider_configs` | Dự án dùng key của user khác |
| `jobs (provider_config_id, user_id) → provider_configs` | Tác vụ dùng key của user khác |
| `jobs (project_id, user_id) → projects` | Tác vụ ghi vào dự án của user khác |
| `chats (project_id, user_id) → projects` | Chat trong dự án của user khác |
| `chats (character_id, user_id) → characters` | Chat với nhân vật của user khác |
| `chats (provider_config_id, user_id) → provider_configs` | Chat dùng key của user khác |
| `projects (script_id, id) → scripts`, `projects (snapshot_id, id) → snapshots` | Chọn kịch bản, preview của dự án khác |
| `snapshots (script_id, project_id) → scripts` | Preview dựng từ kịch bản của dự án khác |
| `exports (snapshot_id, project_id) → snapshots` | Xuất preview của dự án khác |
| `chats (snapshot_id, project_id) → snapshots` | Sửa preview của dự án khác |

Các chỗ database **không** tự chặn, code phải kiểm tra (xem mục 12): `projects.style_id` và `chats.style_id` phải là phong cách có sẵn hoặc của chính user; `scripts.base_id`, `snapshots.parent_id`, `character_outputs.base_output_id` phải cùng dự án hoặc cùng nhân vật; `jobs.chat_id`, `messages.job_id`, `character_outputs.job_id` phải cùng user.

---

## 7. Hành vi khi xóa

| Xóa | Kết quả |
|---|---|
| Dự án | Xóa luôn ảnh, JSON trung gian, kịch bản, preview, MP4, tác vụ (kèm tiến độ và token), chat sửa cảnh và cải tiến Skill của dự án. Phong cách, nhân vật, key không bị ảnh hưởng. File trong thư mục lưu trữ do code xóa sau khi giao dịch thành công |
| Tác vụ | Xóa tiến độ, token, tác vụ con. Kết quả nó tạo vẫn còn, `job_id` thành NULL |
| Nhân vật | Xóa mọi tư thế, chuyển động và chat của nhân vật |
| Thẻ kết quả nhân vật | Không xóa dòng; đặt `hidden = true` (gỡ khỏi thư viện). Thẻ khác dùng nó làm mẫu vẫn giữ được |
| Phong cách | Bị từ chối nếu còn preview hoặc dự án dùng. Nếu không, xóa luôn các bản và chat của phong cách |
| Key | Xóa mềm: `deleted_at = now()`, `key_sealed = NULL`. Lịch sử tác vụ vẫn biết đã dùng key nào. Dự án và cuộc chat đang trỏ tới key này phải chọn key khác trước khi chạy tiếp |

---

## 8. Luồng nghiệp vụ

### 8.1. Tạo video trọn gói

```text
POST /api/videos
  jobs(kind=video, status=running)                         tác vụ cha
  ├─ jobs(kind=script, parent_id)                          bước 1
  │    step_results ...                                    JSON trung gian
  │    scripts(operation=create) → projects.script_id
  ├─ jobs(kind=graphics, parent_id)                        bước 2
  │    snapshots(complete=false) → cảnh công bố dần
  │    snapshots(complete=true)  → projects.snapshot_id
  └─ jobs(kind=export, parent_id)                          bước 3
       exports
  usage: ghi theo từng tác vụ con, từng cảnh
```

Mỗi lần trạng thái đổi: cập nhật `jobs.status/stage/progress`, thêm `job_events`, báo SSE.

### 8.2. Đóng ứng dụng, hôm sau làm tiếp

1. Mở dự án theo `(user_id, external_id)`.
2. Kịch bản và preview đang chọn có ngay ở `projects.script_id`, `projects.snapshot_id`.
3. Tác vụ lỗi gần nhất cho biết dừng ở đâu (`jobs.stage`, `job_events`).
4. Chạy lại: tạo tác vụ mới. Bước viết kịch bản lấy lại JSON trong `step_results`; nếu đã có kịch bản thì bỏ qua bước 1, dựng đồ họa từ `projects.script_id`.

### 8.3. Làm một bước nhiều lần rồi mới đi tiếp

- Tạo hoặc sửa kịch bản bao nhiêu lần cũng được; mỗi lần thêm một dòng `scripts`.
- Người dùng chọn bản ưng ý: `UPDATE projects SET script_id = :id`.
- Dựng đồ họa từ bản đang chọn. Các preview cũ vẫn ghi `script_id` của bản đã dùng.

### 8.4. Sửa kịch bản

`POST /api/script-revisions` → `jobs(kind=script_revision)` → `scripts(operation=edit|edit_scene|undo, base_id=bản hiện tại, instruction)` → `projects.script_id` trỏ bản mới. Video chưa đổi cho tới khi người dùng tạo video lại.

### 8.5. Sửa cảnh qua chat

1. Mở phiên: `chats(kind=phase_edit, project_id, snapshot_id)`. Cần preview hoàn chỉnh đã xuất MP4 thành công.
2. Mỗi yêu cầu: kiểm tra `revision`, thêm `messages(thread=mã cảnh, role=user)`, tạo `jobs(kind=phase_edit, chat_id)`.
3. Xong: `snapshots` mới (`parent_id` = preview trước), `messages(role=assistant)`, `chats.revision + 1`, `projects.snapshot_id` trỏ bản mới.
4. Hoàn tác: trỏ `projects.snapshot_id` về `parent_id`, hoặc tạo bản mới giống bản trước.
5. Muốn MP4 mới: `POST /api/exports` với preview mới.

### 8.6. Xuất lại MP4

`jobs(kind=export, input={snapshotId, config})` → thành công thì thêm `exports`; lỗi thì chỉ cập nhật `jobs.status = failed`, `exports` cũ vẫn là video tốt nhất.

### 8.7. Tạo và sửa phong cách

1. Mở bản nháp: `styles(user_id, published_revision = NULL, source_style_id nếu sửa từ phong cách khác)`, `chats(kind=style, provider_config_id = key người dùng chọn)`.
2. Mỗi lượt chat: `messages`, `jobs(kind=style)` → `style_revisions` mới kèm ảnh mẫu.
3. Lưu: `UPDATE styles SET name, published_revision = :revision`. Phong cách xuất hiện trong danh sách chọn của user đó.

### 8.8. Cải tiến Skill

1. `chats(kind=skill, project_id, snapshot_id, style_id)`.
2. Phân tích: `jobs(kind=skill_improvement)`, đề xuất lưu ở `jobs.result`.
3. Áp dụng các mục được chọn: `style_revisions` mới (Skill mới), `styles.published_revision` trỏ bản mới. Video tạo sau dùng Skill mới; preview cũ giữ bản cũ.

### 8.9. Nhân vật

1. Đăng ký: `characters(origin=ai, reference_key)`; mở chat `chats(kind=character, provider_config_id = key người dùng chọn)`.
2. Mỗi yêu cầu: `messages`, `jobs(kind=character)` → `character_outputs(kind=pose|animation, base_output_id nếu chỉnh tiếp)`; token ghi ở `usage` kèm số lần tạo ảnh.
3. Chạy tiếp sau lỗi: tạo tác vụ mới cho cùng câu chat.

---

## 9. Truy vấn mẫu

Trạng thái dự án khi mở lại (`/state`):

```sql
SELECT p.*, s.title AS script_title, s.data AS script, n.phases, n.complete
FROM projects p
LEFT JOIN scripts s ON s.id = p.script_id
LEFT JOIN snapshots n ON n.id = p.snapshot_id
WHERE p.user_id = :user AND p.external_id = :project;
```

Tác vụ đang chạy của dự án (`activeTasks`):

```sql
SELECT id, kind, status, stage, progress FROM jobs
WHERE project_id = :project AND status IN ('queued', 'running', 'waiting_for_user')
ORDER BY created_at;
```

Video tốt gần nhất (`lastSuccessfulExport`):

```sql
SELECT * FROM exports WHERE project_id = :project ORDER BY created_at DESC LIMIT 1;
```

Lịch sử các bản kịch bản:

```sql
SELECT id, operation, scene_id, instruction, title, created_at, id = (SELECT script_id FROM projects WHERE id = :project) AS selected
FROM scripts WHERE project_id = :project ORDER BY created_at;
```

JSON trung gian đã lưu khi chạy lại:

```sql
SELECT input_hash, data FROM step_results WHERE project_id = :project;
```

Hội thoại của một cảnh:

```sql
SELECT role, text, attachments, created_at FROM messages
WHERE chat_id = :chat AND thread = :phase ORDER BY id;
```

Danh sách phong cách của user:

```sql
SELECT s.id, s.name, s.category_ids, r.preview_key
FROM styles s JOIN style_revisions r ON r.style_id = s.id AND r.revision = s.published_revision
WHERE s.user_id IS NULL OR s.user_id = :user;
```

Key dùng cho một lần chạy:

```sql
SELECT c.* FROM projects p
JOIN provider_configs c ON c.id = p.provider_config_id AND c.user_id = p.user_id
WHERE p.id = :project AND c.deleted_at IS NULL;  -- không có dòng: key đã bị xóa, yêu cầu chọn key khác
```

Token theo tháng của một user:

```sql
SELECT date_trunc('month', day) AS month, kind, model, sum(input_tokens) AS input, sum(output_tokens) AS output,
       sum(cached_tokens) AS cached, sum(rows_not_measured) AS not_measured
FROM token_usage WHERE user_id = :user GROUP BY 1, 2, 3 ORDER BY 1;
```

---

## 10. Ánh xạ từ dữ liệu file hiện tại

| Hiện tại | Bảng mới |
|---|---|
| `storage/scripts/<id>/job.json` | `jobs(kind=script)` |
| `storage/scripts/<id>/kich_ban.json` | `scripts.data` |
| `storage/scripts/<id>/saved_steps.json` | `step_results` |
| `storage/script_revisions/<id>/job.json` | `jobs(kind=script_revision)`, `scripts` (bản mới) |
| `storage/graphics/<id>/job.json` | `jobs(kind=graphics)` |
| `storage/previews/<id>/snapshot.json`, `preview.json` | `snapshots` |
| `storage/videos/<id>/job.json` | `jobs(kind=video)` |
| `storage/exports/<id>/job.json`, `video.mp4` | `jobs(kind=export)`, `exports` |
| `storage/phase_edits/<id>/job.json` (`threads`, `messages`) | `chats(kind=phase_edit)`, `messages`, `jobs(kind=phase_edit)` |
| `storage/skill_improvements/<id>/job.json` | `chats(kind=skill)`, `messages`, `jobs(kind=skill_improvement)` |
| `storage/style_drafts/<id>/job.json`, `versions/<rev>/` | `styles`, `style_revisions`, `chats(kind=style)`, `messages` |
| `config/style_config.json` (`styles`) | `styles`, `style_revisions` (bản 1 của phong cách có sẵn) |
| `config/style_config.json` (`categories`) | Giữ nguyên trong file |
| Thư mục nhân vật (`image.json`, `ai.json`, kết quả, chat) | `characters`, `character_outputs`, `chats(kind=character)`, `messages` |
| Ảnh tải lên (`image_store`) | `images` |
| `token_usage.json`, `tokenUsage` trong job | `usage` |
| `events` trong `job.json` | `job_events` |
| Danh sách dự án dựng lại từ kết quả | `projects` |

---

## 11. Cài đặt và kiểm thử

Tạo database riêng, chạy schema:

```bash
createdb video_agent
psql -v ON_ERROR_STOP=1 -d video_agent -f docs/database/schema.sql
```

Chạy bài kiểm tra trên một database trống (dữ liệu thử tự hoàn tác):

```bash
createdb video_agent_test
psql -v ON_ERROR_STOP=1 -d video_agent_test -f docs/database/schema.sql -f docs/database/schema_test.sql
```

30 kiểm tra trong `schema_test.sql`, gom theo nhóm:

| Nhóm | Nội dung kiểm tra |
|---|---|
| Key | Một user lưu được nhiều key; dự án bắt buộc chọn key; chat ngoài dự án bắt buộc chọn key; dự án, tác vụ, chat không dùng được key của user khác |
| Dự án | Hai user trùng `projectId` không xung đột; không tạo tác vụ trong dự án của user khác |
| Tác vụ | Mỗi dự án chỉ chạy một lần tạo video; chặn gửi trùng `request_id` |
| Làm tiếp | Mở lại có ngay kịch bản đang chọn; biết lần chạy trước dừng ở cảnh nào; tìm thấy JSON trung gian; giữ lịch sử tiến độ |
| Nhiều bản | Giữ đủ các bản kịch bản và chọn được bản; biết bản nào sinh từ yêu cầu nào; không chọn được kịch bản của dự án khác |
| Preview, MP4 | Preview ghi đúng bản phong cách; lần xuất lỗi không mất video tốt; preview sau khi sửa biết bản trước |
| Chat | Chat sửa cảnh phải gắn với preview; lịch sử tách theo cảnh |
| Phong cách | Danh sách chọn gồm phong cách có sẵn và của chính user; Skill có bản mới không đổi preview cũ; không xóa được phong cách đang dùng |
| Nhân vật | Không chat với nhân vật của user khác; xóa nhân vật xóa hết kết quả và chat |
| Token | Tổng theo user, loại tác vụ, model; phần không đo được tách riêng |
| Xóa dự án | Xóa sạch dữ liệu của dự án, phong cách vẫn còn |

Lần chạy gần nhất: Postgres 15.18 (cùng phiên bản máy chủ của bạn), đạt 30/30.

---

## 12. Giới hạn và việc còn lại

**Code phải tự kiểm tra** (database không chặn, xem mục 6):
- Phong cách gán cho dự án hoặc cuộc chat là phong cách có sẵn hoặc của chính user.
- `scripts.base_id`, `snapshots.parent_id` cùng dự án; `character_outputs.base_output_id` cùng nhân vật.
- `jobs.chat_id`, `messages.job_id`, `character_outputs.job_id` cùng user.
- Số `revision` của phong cách và của cuộc chat được tăng trong giao dịch có khóa dòng.

**Chưa làm:**
- Code của agent vẫn đọc ghi `storage/**/job.json`, hoặc bản database dùng chung trên nhánh `feat/shared-database` (`backend/state.py`, `backend/migrations/0001_shared.sql`). Cần viết lại phần lưu trữ theo schema này, viết công cụ chuyển dữ liệu cũ theo mục 10, rồi chạy lại toàn bộ test của dự án.
- Phong cách user tạo và thư viện nhân vật hiện ghi vào file dùng chung cho mọi user; khi chuyển code sẽ tách theo `user_id`.
- Kênh SSE hiện nằm trong bộ nhớ một tiến trình. Chạy nhiều tiến trình cần pub/sub chung (ví dụ Redis hoặc `LISTEN/NOTIFY` của Postgres); việc này không thuộc schema.
