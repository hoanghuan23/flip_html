-- Database dùng chung cho mọi agent. Cần Postgres 13 trở lên. Giải thích: THIET-KE-DATABASE.md
-- Quy ước: part_key = '' nghĩa là cả bước; khác rỗng là một phần của bước, ví dụ mã cảnh.
-- user_id do hệ thống lớn cấp và quản lý; ở đây chỉ lưu lại, không có bảng người dùng.
-- Xóa dự án, trong một transaction:
--   SET CONSTRAINTS ALL DEFERRED; DELETE FROM projects WHERE id = ...;
-- Ràng buộc DEFERRABLE được kiểm tra lúc commit; kết quả còn được dự án khác dùng thì cả thao tác bị hủy.

-- ---------- Danh mục: thêm agent mới là thêm dòng, không thêm bảng ----------
CREATE TABLE agents (
    id          text PRIMARY KEY CHECK (id ~ '^[a-z][a-z0-9_]{0,39}$'),
    name        text NOT NULL,
    enabled     boolean NOT NULL DEFAULT true,
    settings    jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE agent_steps (
    agent_id      text NOT NULL REFERENCES agents,
    key           text NOT NULL,
    position      integer NOT NULL,
    name          text NOT NULL,
    needs_review  boolean NOT NULL DEFAULT false,   -- dừng chờ duyệt trước khi sang bước sau
    has_parts     boolean NOT NULL DEFAULT false,   -- bước chia phần, ví dụ từng cảnh
    output        text NOT NULL DEFAULT 'file' CHECK (output IN ('json', 'file', 'both')),
    internal      boolean NOT NULL DEFAULT false,   -- bước trung gian, giao diện không cần hiện
    PRIMARY KEY (agent_id, key),
    UNIQUE (agent_id, position)
);

-- Provider và key của từng user. agent_id NULL: key dùng cho mọi agent của user đó.
-- Chọn key cho một lần chạy: key gắn với dự án, rồi key mặc định của user cho agent đó, rồi key mặc định dùng chung.
CREATE TABLE provider_configs (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      text NOT NULL CHECK (user_id <> ''),
    agent_id     text REFERENCES agents,
    provider     text NOT NULL,
    name         text NOT NULL,
    model        text NOT NULL,
    endpoint_id  text NOT NULL,
    key_sealed   bytea,                             -- chỉ gateway mở được; NULL sau khi xóa
    key_last4    text NOT NULL,
    is_default   boolean NOT NULL DEFAULT false,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    deleted_at   timestamptz,
    UNIQUE (id, user_id)
);
CREATE INDEX ON provider_configs (user_id) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX one_default_config ON provider_configs (user_id, coalesce(agent_id, '')) WHERE is_default AND deleted_at IS NULL;

-- ---------- Công việc ----------
-- Một dự án là một phiên làm việc với một agent: đóng ứng dụng, hôm sau mở lại đúng phiên đó.
-- Chỉ agent chạy CLI mới cấp workspace_uid (UID Linux riêng). Không quay vòng: UID đã xóa không bao giờ được cấp lại.
CREATE SEQUENCE workspace_uid AS integer MINVALUE 20000 MAXVALUE 2000000000 START 20000 NO CYCLE;
CREATE TABLE projects (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             text NOT NULL CHECK (user_id <> ''),
    agent_id            text NOT NULL REFERENCES agents,
    shared              boolean NOT NULL DEFAULT false,     -- user khác được dùng kết quả, ví dụ phong cách chung
    external_id         text,                       -- mã do hệ thống khác cấp, ví dụ projectId của web video
    title               text NOT NULL DEFAULT '',
    provider_config_id  uuid,                       -- phải là cấu hình của chính user này
    review_mode         text NOT NULL DEFAULT 'review' CHECK (review_mode IN ('review', 'auto')),
    draft               jsonb NOT NULL DEFAULT '{}',        -- nội dung đang nhập, chưa chạy
    settings            jsonb NOT NULL DEFAULT '{}',        -- lựa chọn riêng của agent
    workspace_uid       integer UNIQUE,
    status              text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived', 'deleting')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    last_active_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, agent_id, external_id),
    UNIQUE (id, agent_id),
    UNIQUE (id, agent_id, user_id),
    FOREIGN KEY (provider_config_id, user_id) REFERENCES provider_configs (id, user_id)
);
CREATE INDEX ON projects (user_id, agent_id, status, last_active_at DESC);

-- Mỗi lần chạy là một dòng, không ghi đè: đây là lịch sử chạy của dự án.
CREATE TABLE jobs (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          uuid NOT NULL,
    user_id             text NOT NULL,
    agent_id            text NOT NULL,
    parent_id           uuid,                       -- tác vụ cha, ví dụ lần tạo video
    step_key            text,
    part_key            text NOT NULL DEFAULT '',
    kind                text NOT NULL,              -- chat, script, export...
    slot                text NOT NULL DEFAULT 'main',       -- mỗi slot chỉ chạy một tác vụ gốc tại một thời điểm
    request_id          text,                       -- chống gửi trùng
    request             jsonb NOT NULL DEFAULT '{}',
    base_version_id     uuid,                       -- làm tiếp từ phiên bản nào
    status              text NOT NULL DEFAULT 'queued' CHECK (status IN
                        ('queued', 'running', 'waiting_for_user', 'completed', 'failed', 'cancelled', 'timed_out')),
    stage               text,
    progress            numeric(5,2) CHECK (progress BETWEEN 0 AND 100),
    state               json NOT NULL DEFAULT '{}', -- trạng thái riêng của agent; kiểu json để giữ nguyên thứ tự khóa
    error               text,
    attempt             integer NOT NULL DEFAULT 1,
    provider_config_id  uuid,                       -- key thật sự đã dùng cho lần chạy này
    model               text,
    cancel_requested    boolean NOT NULL DEFAULT false,
    timeout_seconds     integer NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    started_at          timestamptz,
    finished_at         timestamptz,
    event_seq           integer NOT NULL DEFAULT 0,
    UNIQUE (id, project_id),
    UNIQUE (project_id, request_id),
    CHECK (step_key IS NOT NULL OR part_key = ''),
    FOREIGN KEY (project_id, agent_id, user_id) REFERENCES projects (id, agent_id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (provider_config_id, user_id) REFERENCES provider_configs (id, user_id),
    FOREIGN KEY (agent_id, step_key) REFERENCES agent_steps (agent_id, key),
    FOREIGN KEY (parent_id, project_id) REFERENCES jobs (id, project_id) ON DELETE CASCADE
);
CREATE INDEX ON jobs (project_id, created_at);
CREATE INDEX ON jobs (parent_id);
CREATE INDEX ON jobs (user_id, created_at);
CREATE INDEX ON jobs (agent_id, status) WHERE status IN ('queued', 'running');
CREATE UNIQUE INDEX one_active_job ON jobs (project_id, slot) WHERE parent_id IS NULL AND status IN ('queued', 'running');

CREATE TABLE job_events (
    job_id      uuid NOT NULL REFERENCES jobs ON DELETE CASCADE,
    seq         integer NOT NULL,
    type        text NOT NULL,
    data        jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, seq)
);

-- Hội thoại chung của dự án có step_key NULL; hội thoại sửa một cảnh có step_key và part_key.
CREATE TABLE messages (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id  uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    job_id      uuid,
    step_key    text,
    part_key    text NOT NULL DEFAULT '',
    role        text NOT NULL CHECK (role IN ('user', 'assistant')),
    content     text NOT NULL,
    data        jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE CASCADE
);
CREATE INDEX ON messages (project_id, step_key, part_key, id);

-- Token đo được, một dòng cho mỗi loại việc trong tác vụ. NULL là không đo được, khác với 0.
CREATE TABLE usage (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id         uuid NOT NULL REFERENCES jobs ON DELETE CASCADE,
    operation      text NOT NULL,
    part_key       text NOT NULL DEFAULT '',
    model          text NOT NULL DEFAULT '',
    requests       integer NOT NULL DEFAULT 0,
    failures       integer NOT NULL DEFAULT 0,
    input_tokens   bigint,
    output_tokens  bigint,
    cached_tokens  bigint,
    UNIQUE (job_id, operation, part_key, model)
);

-- ---------- Kết quả và phiên bản ----------
-- Một dòng là một file hoặc một thư mục. Nội dung nằm ngoài database.
-- File tải lên có version_id NULL; file kết quả thuộc đúng một phiên bản.
CREATE TABLE files (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id    uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    job_id        uuid,                             -- tác vụ nhận file tải lên, hoặc tạo ra file
    version_id    uuid,
    role          text NOT NULL DEFAULT 'main',     -- main, audio...: vai trò của file trong phiên bản
    origin        text NOT NULL CHECK (origin IN ('upload', 'output')),
    name          text NOT NULL,
    storage       text NOT NULL DEFAULT 'local',    -- local, s3...
    storage_key   text NOT NULL,
    is_folder     boolean NOT NULL DEFAULT false,
    entry         text,                             -- file cần mở trong thư mục, ví dụ index.html
    mime          text,
    bytes         bigint NOT NULL,
    sha256        text NOT NULL,
    delivered_at  timestamptz,                      -- lúc chép vào thư mục làm việc của CLI
    data          jsonb NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (storage, storage_key),
    FOREIGN KEY (job_id, project_id) REFERENCES jobs (id, project_id) DEFERRABLE
);
CREATE INDEX ON files (project_id);
CREATE INDEX ON files (version_id);
CREATE UNIQUE INDEX one_upload_name ON files (project_id, name) WHERE origin = 'upload';

-- Không sửa phiên bản đã tạo; sửa nghĩa là thêm phiên bản mới có parent_id.
CREATE TABLE versions (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  uuid NOT NULL,
    agent_id    text NOT NULL,
    step_key    text NOT NULL,
    part_key    text NOT NULL DEFAULT '',
    number      integer NOT NULL CHECK (number > 0),
    parent_id   uuid,                               -- sửa từ phiên bản nào; NULL là làm mới
    job_id      uuid,
    note        text NOT NULL DEFAULT '',
    data        jsonb,                              -- kết quả JSON của bước; NULL là bước chỉ có file
    data_format integer NOT NULL DEFAULT 1,         -- phiên bản cấu trúc JSON, để code mới đọc được kết quả cũ
    input_hash  text,                               -- dấu vân tay đầu vào; trùng thì dùng lại, không gọi AI
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, step_key, part_key, number),
    UNIQUE (id, project_id),
    UNIQUE (id, project_id, step_key, part_key),
    FOREIGN KEY (project_id, agent_id) REFERENCES projects (id, agent_id) ON DELETE CASCADE,
    FOREIGN KEY (agent_id, step_key) REFERENCES agent_steps (agent_id, key),
    FOREIGN KEY (parent_id, project_id, step_key, part_key) REFERENCES versions (id, project_id, step_key, part_key) DEFERRABLE,
    FOREIGN KEY (job_id, project_id) REFERENCES jobs (id, project_id) DEFERRABLE
);
CREATE INDEX ON versions (job_id);
CREATE INDEX ON versions (project_id, step_key, part_key, input_hash) WHERE input_hash IS NOT NULL;
ALTER TABLE jobs ADD FOREIGN KEY (base_version_id, project_id) REFERENCES versions (id, project_id) DEFERRABLE;
ALTER TABLE files ADD FOREIGN KEY (version_id, project_id) REFERENCES versions (id, project_id) ON DELETE CASCADE DEFERRABLE;

-- Phiên bản này được dựng từ những phiên bản nào. Được trỏ sang dự án hoặc agent khác
-- của cùng user, hoặc sang dự án đã đặt shared.
CREATE TABLE version_inputs (
    version_id        uuid NOT NULL REFERENCES versions ON DELETE CASCADE,
    input_version_id  uuid NOT NULL REFERENCES versions DEFERRABLE,    -- đang được dùng thì không xóa được
    PRIMARY KEY (version_id, input_version_id),
    CHECK (version_id <> input_version_id)
);
CREATE INDEX ON version_inputs (input_version_id);
CREATE FUNCTION check_version_input() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM versions v JOIN projects p ON p.id = v.project_id,
                                 versions i JOIN projects q ON q.id = i.project_id
                   WHERE v.id = NEW.version_id AND i.id = NEW.input_version_id AND (q.shared OR q.user_id = p.user_id)) THEN
        RAISE EXCEPTION 'Không được dùng kết quả của user khác' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER check_version_input BEFORE INSERT OR UPDATE ON version_inputs
    FOR EACH ROW EXECUTE FUNCTION check_version_input();

-- Phiên bản đang chọn cho từng bước. Quay về bản cũ là đổi dòng này, không xóa gì.
CREATE TABLE selections (
    project_id   uuid NOT NULL,
    step_key     text NOT NULL,
    part_key     text NOT NULL DEFAULT '',
    version_id   uuid NOT NULL,
    approved_at  timestamptz,                       -- NULL: đang chọn nhưng chưa duyệt
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, step_key, part_key),
    FOREIGN KEY (version_id, project_id, step_key, part_key)
        REFERENCES versions (id, project_id, step_key, part_key) ON DELETE CASCADE
);

-- Các bước đang chọn nhưng đã cũ, vì đầu vào trực tiếp hoặc gián tiếp không còn là bản đang chọn.
CREATE VIEW stale_selections AS
WITH RECURSIVE stale (version_id) AS (
    SELECT i.version_id
    FROM version_inputs i
    JOIN versions v ON v.id = i.input_version_id
    JOIN selections s ON (s.project_id, s.step_key, s.part_key) = (v.project_id, v.step_key, v.part_key)
    WHERE s.version_id <> v.id
    UNION
    SELECT i.version_id FROM version_inputs i JOIN stale ON stale.version_id = i.input_version_id
)
SELECT s.project_id, s.step_key, s.part_key, s.version_id FROM selections s JOIN stale USING (version_id);

-- Token đã dùng theo user, agent, key và model, từng ngày.
CREATE VIEW token_usage AS
SELECT j.user_id, j.agent_id, j.provider_config_id, coalesce(nullif(u.model, ''), j.model, '') AS model,
       date_trunc('day', j.created_at) AS day, count(DISTINCT j.id) AS jobs, sum(u.requests) AS requests,
       sum(u.input_tokens) AS input_tokens, sum(u.output_tokens) AS output_tokens, sum(u.cached_tokens) AS cached_tokens,
       count(*) FILTER (WHERE u.input_tokens IS NULL) AS rows_not_measured
FROM usage u JOIN jobs j ON j.id = u.job_id
GROUP BY 1, 2, 3, 4, 5;

-- ---------- Danh mục ban đầu ----------
INSERT INTO agents (id, name) VALUES
    ('map', 'Agent bản đồ'), ('video', 'Agent video'),
    ('style', 'Agent phong cách'), ('character', 'Agent nhân vật');

INSERT INTO agent_steps (agent_id, key, position, name, output, needs_review, has_parts, internal) VALUES
    ('map', 'workbook', 1, 'Excel chuẩn hóa', 'file', true, false, false),
    ('map', 'base_map', 2, 'Bản đồ nền', 'file', true, false, false),
    ('map', 'final_map', 3, 'Bản đồ hoàn chỉnh', 'file', false, false, false),
    ('video', 'analysis', 1, 'Phân loại và nghiên cứu', 'json', false, true, true),
    ('video', 'script', 2, 'Kịch bản', 'json', true, false, false),
    ('video', 'composition', 3, 'Bố cục cảnh', 'json', false, false, true),
    ('video', 'assets', 4, 'Ảnh thành phần', 'both', true, false, false),
    ('video', 'scene', 5, 'Animation từng cảnh', 'both', true, true, false),
    ('video', 'preview', 6, 'Bản xem trước', 'both', false, false, false),
    ('video', 'export', 7, 'MP4', 'file', false, false, false),
    ('style', 'style', 1, 'Phong cách', 'both', true, false, false),
    ('character', 'source', 1, 'Ảnh gốc', 'file', false, false, false),
    ('character', 'media', 2, 'Tư thế và chuyển động', 'both', true, true, false);
