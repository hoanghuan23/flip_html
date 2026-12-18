-- Database riêng của Agent video. Postgres 13 trở lên.
-- user_id do hệ thống lớn cấp; agent không quản lý đăng nhập.
-- Nội dung file (ảnh, HTML cảnh, audio, MP4) nằm trong thư mục lưu trữ; bảng chỉ giữ đường dẫn (storage_key).

-- ============ 1. Key AI của user ============
-- Mỗi user có thể lưu nhiều key. Không có key mặc định: mỗi dự án bắt buộc chọn một key.
CREATE TABLE provider_configs (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      text NOT NULL CHECK (user_id <> ''),
    provider     text NOT NULL,                     -- codex...
    name         text NOT NULL,
    model        text NOT NULL,
    endpoint_id  text NOT NULL DEFAULT 'default',   -- máy chủ AI trong danh sách cho phép
    key_sealed   bytea,                             -- key đã mã hóa; NULL sau khi xóa
    key_last4    text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    deleted_at   timestamptz,
    UNIQUE (id, user_id)
);
CREATE INDEX ON provider_configs (user_id);

-- ============ 2. Phong cách ============
-- Phong cách có sẵn: user_id NULL, nạp từ config/style_config.json. Phong cách user tạo qua chat: user_id của người tạo.
-- Nhóm chủ đề (categories) vẫn ở file cấu hình vì gắn với code dựng hình.
CREATE TABLE styles (
    id                 text PRIMARY KEY,
    user_id            text,
    name               text NOT NULL,
    category_ids       text[] NOT NULL DEFAULT '{}',
    source_style_id    text REFERENCES styles,        -- sửa từ phong cách nào
    published_revision integer,                       -- bản đang hiện trong danh sách chọn; NULL: còn là bản nháp
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now()
);

-- Mỗi lượt chat tạo/sửa phong cách hoặc mỗi lần cải tiến Skill thêm một bản. Bản cũ không bị ghi đè.
CREATE TABLE style_revisions (
    style_id      text NOT NULL REFERENCES styles ON DELETE CASCADE,
    revision      integer NOT NULL CHECK (revision > 0),
    design        jsonb NOT NULL,                     -- thiết kế phong cách (style.json)
    skill         text NOT NULL DEFAULT '',           -- quy tắc tạo hình và chuyển động (SKILL.md)
    preview_key   text,                               -- ảnh mẫu
    job_id        uuid,                               -- tác vụ tạo ra bản này
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (style_id, revision)
);
ALTER TABLE styles ADD FOREIGN KEY (id, published_revision) REFERENCES style_revisions DEFERRABLE INITIALLY DEFERRED;

-- ============ 3. Dự án = một phiên làm việc ============
-- Đóng ứng dụng, hôm sau mở lại đúng dự án và làm tiếp từ kịch bản, preview, MP4 đã có.
CREATE TABLE projects (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             text NOT NULL CHECK (user_id <> ''),
    external_id         text NOT NULL,                -- projectId do giao diện tạo
    title               text NOT NULL DEFAULT '',
    content             text NOT NULL DEFAULT '',     -- nội dung người dùng nhập
    category_id         text,
    style_id            text REFERENCES styles,
    provider_config_id  uuid NOT NULL,                -- key dùng cho mọi lần chạy của dự án
    script_id           uuid,                         -- kịch bản đang chọn
    snapshot_id         uuid,                         -- preview đang chọn
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, external_id),
    UNIQUE (id, user_id),
    FOREIGN KEY (provider_config_id, user_id) REFERENCES provider_configs (id, user_id)
);

-- Ảnh người dùng tải lên cho dự án.
CREATE TABLE images (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    number       integer NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('reference', 'illustration')),
    filename     text NOT NULL,
    storage_key  text NOT NULL,
    mime         text NOT NULL,
    bytes        bigint NOT NULL,
    sha256       text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, kind, number)
);

-- ============ 4. Thư viện nhân vật (dùng chung mọi dự án của một user) ============
CREATE TABLE characters (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id        text NOT NULL CHECK (user_id <> ''),
    name           text NOT NULL DEFAULT '',
    origin         text NOT NULL CHECK (origin IN ('upload', 'ai')),   -- kit tải sẵn hoặc tạo bằng chat
    reference_key  text NOT NULL,                     -- ảnh nguồn
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, user_id)
);

-- Tư thế PNG và chuyển động GIF của nhân vật. Chỉnh tiếp từ một kết quả: base_output_id.
CREATE TABLE character_outputs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    character_id    uuid NOT NULL REFERENCES characters ON DELETE CASCADE,
    job_id          uuid,
    kind            text NOT NULL CHECK (kind IN ('pose', 'animation')),
    name            text NOT NULL DEFAULT '',
    base_output_id  uuid REFERENCES character_outputs ON DELETE SET NULL,
    storage_key     text NOT NULL,
    review          text CHECK (review IN ('review_passed', 'needs_revision')),
    hidden          boolean NOT NULL DEFAULT false,   -- đã gỡ khỏi thư viện
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON character_outputs (character_id);

-- ============ 5. Hội thoại ============
-- Bốn loại chat: sửa cảnh (phase_edit), tạo/sửa phong cách (style), cải tiến Skill (skill), tạo nhân vật (character).
CREATE TABLE chats (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       text NOT NULL CHECK (user_id <> ''),
    kind          text NOT NULL CHECK (kind IN ('phase_edit', 'style', 'skill', 'character')),
    project_id    uuid,
    snapshot_id   uuid,                               -- preview đang sửa (phase_edit, skill)
    style_id      text REFERENCES styles ON DELETE CASCADE,
    character_id  uuid,
    provider_config_id uuid,                          -- key của chat ngoài dự án (style, character); chat trong dự án dùng key của dự án
    revision      integer NOT NULL DEFAULT 0,         -- tăng sau mỗi lượt; chặn gửi trên bản cũ
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, user_id) REFERENCES projects (id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (character_id, user_id) REFERENCES characters (id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (provider_config_id, user_id) REFERENCES provider_configs (id, user_id),
    CHECK ((project_id IS NULL) = (provider_config_id IS NOT NULL)),
    CHECK (CASE kind WHEN 'phase_edit' THEN project_id IS NOT NULL AND snapshot_id IS NOT NULL
                     WHEN 'skill' THEN project_id IS NOT NULL AND snapshot_id IS NOT NULL AND style_id IS NOT NULL
                     WHEN 'style' THEN style_id IS NOT NULL
                     WHEN 'character' THEN character_id IS NOT NULL END)
);
CREATE INDEX ON chats (user_id, kind);

CREATE TABLE messages (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id      uuid NOT NULL REFERENCES chats ON DELETE CASCADE,
    thread       text NOT NULL DEFAULT '',            -- mã cảnh khi sửa cảnh; rỗng với chat khác
    role         text NOT NULL CHECK (role IN ('user', 'assistant')),
    text         text NOT NULL DEFAULT '',
    attachments  jsonb NOT NULL DEFAULT '[]',         -- ảnh tham khảo, mục đề xuất được chọn...
    job_id       uuid,                                -- tác vụ xử lý câu này
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON messages (chat_id, thread, id);

-- ============ 6. Tác vụ = một lần chạy ============
-- Mỗi lần chạy là một dòng, không ghi đè: đây là lịch sử chạy. Tạo video là tác vụ cha của kịch bản, đồ họa và xuất MP4.
CREATE TABLE jobs (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             text NOT NULL CHECK (user_id <> ''),
    project_id          uuid,                         -- NULL với tác vụ phong cách, nhân vật
    chat_id             uuid REFERENCES chats ON DELETE SET NULL,
    parent_id           uuid REFERENCES jobs ON DELETE CASCADE,
    kind                text NOT NULL CHECK (kind IN ('script', 'script_revision', 'graphics', 'video', 'export',
                                                      'phase_edit', 'skill_improvement', 'style', 'character')),
    request_id          text,                         -- chống gửi trùng
    status              text NOT NULL DEFAULT 'queued' CHECK (status IN
                        ('queued', 'running', 'waiting_for_user', 'succeeded', 'rejected', 'failed', 'cancelled')),
    stage               text NOT NULL DEFAULT '',
    progress            integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    input               jsonb NOT NULL DEFAULT '{}',  -- yêu cầu gửi vào
    result              jsonb,                        -- kết quả nhỏ (đề xuất Skill, danh sách ảnh chờ duyệt...)
    error               text,
    provider_config_id  uuid NOT NULL,                -- key đã dùng: của dự án, hoặc của chat ngoài dự án
    model               text NOT NULL DEFAULT '',
    cancel_requested    boolean NOT NULL DEFAULT false,
    created_at          timestamptz NOT NULL DEFAULT now(),
    started_at          timestamptz,
    finished_at         timestamptz,
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, request_id),
    FOREIGN KEY (project_id, user_id) REFERENCES projects (id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (provider_config_id, user_id) REFERENCES provider_configs (id, user_id)
);
CREATE INDEX ON jobs (project_id, kind, created_at);
-- Mỗi dự án chỉ chạy một lần tạo kịch bản, đồ họa hoặc video tại một thời điểm.
CREATE UNIQUE INDEX one_active_job ON jobs (project_id, kind)
    WHERE status IN ('queued', 'running', 'waiting_for_user') AND kind IN ('script', 'graphics', 'video') AND parent_id IS NULL;

-- Tiến độ từng bước; giao diện nhận qua SSE.
CREATE TABLE job_events (
    job_id      uuid NOT NULL REFERENCES jobs ON DELETE CASCADE,
    seq         integer NOT NULL,
    type        text NOT NULL,                        -- stage, phase_published, error...
    data        jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, seq)
);

-- ============ 7. Token đã dùng ============
-- Một dòng cho mỗi (tác vụ, giai đoạn, yêu cầu, cảnh). Token NULL: không đo được, không đoán.
CREATE TABLE usage (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id               uuid NOT NULL REFERENCES jobs ON DELETE CASCADE,
    stage                text NOT NULL,               -- script, graphics, narration, character...
    operation            text NOT NULL DEFAULT '',    -- mã yêu cầu trong giai đoạn
    phase                text NOT NULL DEFAULT '',    -- cảnh; rỗng nếu dùng chung
    model                text NOT NULL DEFAULT '',
    requests             integer NOT NULL DEFAULT 0,
    failures             integer NOT NULL DEFAULT 0,
    input_tokens         bigint,
    output_tokens        bigint,
    cached_tokens        bigint,
    generation_attempts  integer,                     -- số lần tạo ảnh
    generation_failures  integer,
    created_at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_id, stage, operation, phase)
);

CREATE VIEW token_usage AS
SELECT j.user_id, j.project_id, j.kind, j.provider_config_id, coalesce(nullif(u.model, ''), j.model) AS model,
       date_trunc('day', j.created_at) AS day, count(DISTINCT j.id) AS jobs, sum(u.requests) AS requests,
       sum(u.input_tokens) AS input_tokens, sum(u.output_tokens) AS output_tokens, sum(u.cached_tokens) AS cached_tokens,
       count(*) FILTER (WHERE u.input_tokens IS NULL) AS rows_not_measured
FROM usage u JOIN jobs j ON j.id = u.job_id
GROUP BY 1, 2, 3, 4, 5, 6;

-- ============ 8. Kết quả ============
-- JSON trung gian khi viết kịch bản (nghiên cứu, dàn ý...). Cùng đầu vào, model và prompt thì dùng lại, không gọi AI.
CREATE TABLE step_results (
    project_id  uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    input_hash  text NOT NULL,
    name        text NOT NULL,
    data        jsonb NOT NULL,
    job_id      uuid REFERENCES jobs ON DELETE SET NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, input_hash)
);

-- Mỗi lần tạo hoặc sửa kịch bản thêm một bản. base_id: bản được sửa; hoàn tác là thêm bản mới giống bản cũ.
CREATE TABLE scripts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    job_id       uuid REFERENCES jobs ON DELETE SET NULL,
    base_id      uuid REFERENCES scripts,
    operation    text NOT NULL CHECK (operation IN ('create', 'edit', 'edit_scene', 'undo')),
    scene_id     text,                                -- cảnh được sửa
    instruction  text NOT NULL DEFAULT '',            -- yêu cầu sửa của người dùng
    title        text NOT NULL DEFAULT '',
    data         jsonb NOT NULL,                      -- các cảnh, lời đọc, thời lượng (kich_ban.json)
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, project_id)
);

-- Preview: các cảnh animation đã dựng từ một kịch bản. Sửa cảnh tạo preview mới với parent_id là bản trước.
CREATE TABLE snapshots (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    job_id          uuid REFERENCES jobs ON DELETE SET NULL,
    script_id       uuid NOT NULL,
    parent_id       uuid REFERENCES snapshots,
    style_id        text NOT NULL,
    style_revision  integer NOT NULL,
    complete        boolean NOT NULL DEFAULT false,   -- false: các cảnh đang được công bố dần
    total_phases    integer NOT NULL,
    duration        numeric(10, 3) NOT NULL DEFAULT 0,
    phases          jsonb NOT NULL DEFAULT '[]',      -- mỗi cảnh: mã, tên, thời lượng, file HTML, audio
    storage_key     text NOT NULL,                    -- thư mục chứa HTML và tài nguyên
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, project_id),
    FOREIGN KEY (script_id, project_id) REFERENCES scripts (id, project_id),
    FOREIGN KEY (style_id, style_revision) REFERENCES style_revisions
);
CREATE INDEX ON snapshots (project_id, created_at);

-- MP4 đã xuất thành công. Lần xuất lỗi chỉ nằm ở jobs, nên video tốt trước đó vẫn còn.
CREATE TABLE exports (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    job_id       uuid UNIQUE REFERENCES jobs ON DELETE SET NULL,
    snapshot_id  uuid NOT NULL,
    config       jsonb NOT NULL DEFAULT '{}',         -- FPS, chất lượng
    storage_key  text NOT NULL,
    bytes        bigint NOT NULL,
    duration     numeric(10, 3) NOT NULL,
    width        integer NOT NULL,
    height       integer NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (snapshot_id, project_id) REFERENCES snapshots (id, project_id)
);
CREATE INDEX ON exports (project_id, created_at);

-- Lựa chọn của dự án phải thuộc chính dự án đó.
ALTER TABLE projects ADD FOREIGN KEY (script_id, id) REFERENCES scripts (id, project_id);
ALTER TABLE projects ADD FOREIGN KEY (snapshot_id, id) REFERENCES snapshots (id, project_id);
ALTER TABLE chats ADD FOREIGN KEY (snapshot_id, project_id) REFERENCES snapshots (id, project_id) ON DELETE CASCADE;
ALTER TABLE style_revisions ADD FOREIGN KEY (job_id) REFERENCES jobs ON DELETE SET NULL;
ALTER TABLE character_outputs ADD FOREIGN KEY (job_id) REFERENCES jobs ON DELETE SET NULL;
ALTER TABLE messages ADD FOREIGN KEY (job_id) REFERENCES jobs ON DELETE SET NULL;
