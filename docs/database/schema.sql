-- Sinh từ backend/migrations/video. Chạy python docs/database/make_erd.py để cập nhật.
-- Ghi lại các migration đã áp dụng và mã kiểm tra của từng file.
CREATE TABLE IF NOT EXISTS agent_migrations (
    name text PRIMARY KEY,
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    applied_at timestamptz NOT NULL DEFAULT now()
);

-- Lưu dự án video hoặc bộ nhân vật của từng người dùng.
CREATE TABLE projects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id text NOT NULL CHECK (user_id ~ '^[A-Za-z0-9._:@-]{1,128}$'),
    scope text NOT NULL CHECK (scope IN ('video', 'character')),
    external_id text NOT NULL CHECK (external_id ~ '^[A-Za-z0-9_-]{1,100}$'),
    title text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, scope, external_id),
    UNIQUE (id, user_id)
);
CREATE INDEX projects_activity ON projects (user_id, scope, updated_at DESC);

-- Lưu cấu hình nhà cung cấp, model, endpoint và khóa API đã mã hóa.
CREATE TABLE provider_configs (
    id uuid PRIMARY KEY,
    user_id text NOT NULL CHECK (user_id ~ '^[A-Za-z0-9._:@-]{1,128}$'),
    agent_id text CHECK (agent_id IN ('video', 'style', 'character')),
    provider text NOT NULL CHECK (provider <> ''),
    name text NOT NULL CHECK (name <> ''),
    model text NOT NULL CHECK (model <> ''),
    endpoint_id text NOT NULL CHECK (endpoint_id <> ''),
    key_sealed bytea,
    key_last4 text NOT NULL CHECK (length(key_last4) = 4),
    is_default boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CHECK ((deleted_at IS NULL) = (key_sealed IS NOT NULL)),
    CHECK (deleted_at IS NULL OR NOT is_default),
    UNIQUE (id, user_id)
);
CREATE INDEX provider_configs_owner ON provider_configs (user_id, created_at) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX provider_default ON provider_configs (user_id, coalesce(agent_id, ''))
    WHERE is_default AND deleted_at IS NULL;

-- Lưu yêu cầu, trạng thái, tiến độ và liên kết của từng video đến các tác vụ con.
CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL,
    user_id text NOT NULL,
    kind text NOT NULL CHECK (kind IN
        ('scripts', 'graphics', 'videos', 'exports', 'phase_edits', 'skill_improvements', 'style_drafts', 'character_kits')),
    request_id text,
    request jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(request) = 'object'),
    state json NOT NULL CHECK (json_typeof(state) = 'object'),
    status text NOT NULL CHECK (status IN
        ('idle', 'queued', 'running', 'waiting_for_user', 'completed', 'failed', 'rejected', 'cancelled', 'timed_out', 'interrupted')),
    stage text,
    progress numeric(5,2) CHECK (progress BETWEEN 0 AND 100),
    error text,
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    event_seq bigint NOT NULL DEFAULT 0 CHECK (event_seq >= 0),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    FOREIGN KEY (project_id, user_id) REFERENCES projects (id, user_id) ON DELETE CASCADE,
    UNIQUE (id, project_id),
    UNIQUE (id, user_id),
    UNIQUE (project_id, kind, request_id)
);
CREATE INDEX jobs_project_history ON jobs (project_id, kind, created_at DESC, id DESC);
CREATE INDEX jobs_owner_kind ON jobs (user_id, kind, created_at, id);
CREATE INDEX jobs_restart ON jobs (user_id) WHERE status IN ('queued', 'running');
CREATE UNIQUE INDEX jobs_active_project_kind ON jobs (project_id, kind)
    WHERE kind IN ('scripts', 'graphics', 'videos', 'character_kits') AND status IN ('queued', 'running');
CREATE UNIQUE INDEX jobs_character_session ON jobs (project_id) WHERE kind = 'character_kits';

-- Ghi thời gian, cấu hình và kết quả của mỗi lần chạy tác vụ.
CREATE TABLE job_attempts (
    job_id uuid NOT NULL,
    number integer NOT NULL CHECK (number > 0),
    user_id text NOT NULL,
    operation_id text,
    status text NOT NULL CHECK (status IN
        ('queued', 'running', 'waiting_for_user', 'completed', 'failed', 'rejected', 'cancelled', 'timed_out', 'interrupted')),
    provider_config_id uuid,
    queued_at timestamptz NOT NULL,
    started_at timestamptz,
    finished_at timestamptz,
    error text,
    PRIMARY KEY (job_id, number),
    FOREIGN KEY (job_id, user_id) REFERENCES jobs (id, user_id) ON DELETE CASCADE,
    FOREIGN KEY (provider_config_id, user_id) REFERENCES provider_configs (id, user_id),
    CHECK ((finished_at IS NULL) = (status IN ('queued', 'running', 'waiting_for_user')))
);
CREATE INDEX job_attempts_provider ON job_attempts (provider_config_id) WHERE provider_config_id IS NOT NULL;

-- Ghi theo thứ tự các thay đổi trạng thái và tiến độ của tác vụ.
CREATE TABLE job_events (
    job_id uuid NOT NULL REFERENCES jobs ON DELETE CASCADE,
    seq bigint NOT NULL CHECK (seq > 0),
    attempt integer,
    type text NOT NULL CHECK (type IN ('status', 'progress')),
    data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, seq),
    FOREIGN KEY (job_id, attempt) REFERENCES job_attempts (job_id, number) ON DELETE CASCADE
);

-- Bảng liên kết của schema ban đầu, được gộp vào jobs ở migration kế tiếp.
CREATE TABLE job_links (
    project_id uuid NOT NULL,
    video_job_id uuid NOT NULL,
    child_job_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('script', 'graphics', 'export')),
    PRIMARY KEY (video_job_id, role),
    FOREIGN KEY (video_job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE CASCADE,
    FOREIGN KEY (child_job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE CASCADE,
    CHECK (video_job_id <> child_job_id)
);
CREATE INDEX job_links_child ON job_links (child_job_id);

-- Lưu hội thoại giữa người dùng và trợ lý theo tác vụ hoặc theo cảnh.
CREATE TABLE messages (
    job_id uuid NOT NULL REFERENCES jobs ON DELETE CASCADE,
    part_key text NOT NULL DEFAULT '',
    message_key text NOT NULL CHECK (message_key <> ''),
    position integer NOT NULL CHECK (position > 0),
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    data jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(data) = 'object'),
    created_at timestamptz NOT NULL,
    PRIMARY KEY (job_id, part_key, message_key),
    UNIQUE (job_id, part_key, position)
);

-- Lưu kết quả, bản đang dùng, mốc duyệt và metadata file đầu ra của dự án.
CREATE TABLE versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    step_key text NOT NULL CHECK (step_key IN ('analysis', 'script', 'assets', 'scene', 'preview', 'export', 'style')),
    part_key text NOT NULL DEFAULT '',
    number integer NOT NULL CHECK (number > 0),
    parent_id uuid,
    job_id uuid NOT NULL,
    attempt integer,
    note text NOT NULL DEFAULT '',
    data json NOT NULL CHECK (json_typeof(data) = 'object'),
    input_hash text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, step_key, part_key, number),
    UNIQUE (id, project_id),
    UNIQUE (id, project_id, step_key, part_key),
    FOREIGN KEY (parent_id, project_id, step_key, part_key) REFERENCES versions (id, project_id, step_key, part_key),
    FOREIGN KEY (job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE CASCADE,
    FOREIGN KEY (job_id, attempt) REFERENCES job_attempts (job_id, number),
    CHECK (parent_id IS DISTINCT FROM id),
    CHECK ((part_key <> '') = (step_key IN ('analysis', 'scene', 'style')))
);
CREATE UNIQUE INDEX version_cache ON versions (project_id, step_key, part_key, input_hash)
    WHERE input_hash IS NOT NULL;
CREATE INDEX versions_job ON versions (job_id);
CREATE INDEX versions_parent ON versions (parent_id) WHERE parent_id IS NOT NULL;

-- Ghi các phiên bản đầu vào dùng để tạo một phiên bản kết quả.
CREATE TABLE version_inputs (
    project_id uuid NOT NULL,
    version_id uuid NOT NULL,
    input_version_id uuid NOT NULL,
    PRIMARY KEY (version_id, input_version_id),
    FOREIGN KEY (version_id, project_id) REFERENCES versions (id, project_id) ON DELETE CASCADE,
    FOREIGN KEY (input_version_id, project_id) REFERENCES versions (id, project_id) ON DELETE CASCADE,
    CHECK (version_id <> input_version_id)
);
CREATE INDEX version_inputs_source ON version_inputs (input_version_id);

-- Lưu phiên bản đang chọn và thời điểm duyệt nếu có.
CREATE TABLE selections (
    project_id uuid NOT NULL,
    step_key text NOT NULL,
    part_key text NOT NULL DEFAULT '',
    version_id uuid NOT NULL,
    approved_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, step_key, part_key),
    FOREIGN KEY (version_id, project_id, step_key, part_key)
        REFERENCES versions (id, project_id, step_key, part_key) ON DELETE CASCADE
);

-- Lưu thông tin ảnh tham chiếu và ảnh minh họa đã tải lên dự án.
CREATE TABLE project_images (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
    number integer NOT NULL CHECK (number BETWEEN 1 AND 10000),
    kind text NOT NULL CHECK (kind IN ('reference', 'illustration')),
    filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 255),
    extension text NOT NULL CHECK (extension IN ('jpg', 'png', 'webp')),
    bytes integer NOT NULL CHECK (bytes BETWEEN 1 AND 5242880),
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX project_images_owner ON project_images (project_id, number);

-- Lưu vị trí và thông tin các tệp đầu ra của từng phiên bản.
CREATE TABLE artifacts (
    version_id uuid NOT NULL REFERENCES versions ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('preview_bundle', 'mp4', 'style_preview')),
    storage_key text NOT NULL UNIQUE CHECK (
        storage_key <> '' AND storage_key !~ '(^/|(^|/)\.\.?(/|$)|[[:cntrl:]])' AND position(chr(92) IN storage_key) = 0
    ),
    mime text NOT NULL CHECK (mime IN ('text/html', 'video/mp4', 'image/png')),
    bytes bigint CHECK (bytes > 0),
    sha256 text CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    PRIMARY KEY (version_id, role),
    CHECK ((role = 'preview_bundle') = (bytes IS NULL)),
    CHECK (bytes IS NULL OR sha256 IS NOT NULL),
    CHECK ((role, mime) IN (('preview_bundle', 'text/html'), ('mp4', 'video/mp4'), ('style_preview', 'image/png')))
);

-- Ghi kết quả, số token và chi phí của từng lượt gọi trong một lần chạy tác vụ.
CREATE TABLE usage_calls (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL,
    attempt integer NOT NULL,
    stage text NOT NULL CHECK (stage <> ''),
    operation text NOT NULL CHECK (operation <> ''),
    part_key text NOT NULL DEFAULT '',
    operation_id text,
    endpoint_id text,
    provider text,
    requested_model text,
    model text,
    outcome text NOT NULL CHECK (outcome IN ('completed', 'failed')),
    input_tokens bigint CHECK (input_tokens >= 0),
    output_tokens bigint CHECK (output_tokens >= 0),
    cached_tokens bigint CHECK (cached_tokens >= 0 AND (input_tokens IS NULL OR cached_tokens <= input_tokens)),
    cost numeric CHECK (cost >= 0 AND cost < 'Infinity'::numeric),
    currency text CHECK (currency ~ '^[A-Z]{3}$'),
    created_at timestamptz NOT NULL,
    FOREIGN KEY (job_id, attempt) REFERENCES job_attempts (job_id, number) ON DELETE CASCADE,
    CHECK ((cost IS NULL) = (currency IS NULL))
);
CREATE INDEX usage_calls_attempt ON usage_calls (job_id, attempt, created_at);

-- Tổng hợp lượt gọi, số token và chi phí theo ngày UTC.
CREATE VIEW token_usage AS
SELECT j.user_id, j.kind, a.provider_config_id, u.provider, u.endpoint_id,
       u.requested_model, u.model, u.stage, u.operation, u.currency,
       (u.created_at AT TIME ZONE 'UTC')::date AS day,
       count(*) AS requests, count(*) FILTER (WHERE u.outcome = 'failed') AS failures,
       sum(u.input_tokens) AS input_tokens, sum(u.output_tokens) AS output_tokens,
       sum(u.cached_tokens) AS cached_tokens, sum(u.cost) AS cost,
       count(*) FILTER (WHERE u.input_tokens IS NULL OR u.output_tokens IS NULL OR u.cached_tokens IS NULL) AS unknown_requests
FROM usage_calls u JOIN job_attempts a ON (a.job_id, a.number) = (u.job_id, u.attempt)
JOIN jobs j ON j.id = u.job_id
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11;

ALTER TABLE jobs ADD COLUMN script_job_id uuid;
ALTER TABLE jobs ADD COLUMN graphics_job_id uuid;
ALTER TABLE jobs ADD COLUMN export_job_id uuid;

DO $$
DECLARE
    -- The json type stores escaped NULs that PostgreSQL's JSON operators
    -- cannot decode. Mask them just while reading and rebuilding the object.
    nul_escape text := E'\\u0000';
    masked_nul text := E'\\u0001' || gen_random_uuid()::text;
    conflicting_link record;
BEGIN
    SELECT link.video_job_id, link.role INTO conflicting_link
    FROM job_links link JOIN jobs video ON video.id = link.video_job_id
    WHERE video.kind <> 'videos'
       OR nullif(replace(video.state::text, nul_escape, masked_nul)::json ->> (link.role || 'JobId'), '')::uuid
          <> link.child_job_id
    LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'Invalid or conflicting job_links entry for job % and role %',
            conflicting_link.video_job_id, conflicting_link.role;
    END IF;

    WITH saved_links AS (
        SELECT video.id, replace(video.state::text, nul_escape, masked_nul)::json AS state,
               script.child_job_id AS script_id, graphics.child_job_id AS graphics_id, export.child_job_id AS export_id
        FROM jobs video
        LEFT JOIN job_links script ON script.video_job_id = video.id AND script.role = 'script'
        LEFT JOIN job_links graphics ON graphics.video_job_id = video.id AND graphics.role = 'graphics'
        LEFT JOIN job_links export ON export.video_job_id = video.id AND export.role = 'export'
        WHERE video.kind = 'videos'
    ), resolved_links AS (
        SELECT saved.id, saved.state, script.id AS script_id, graphics.id AS graphics_id, export.id AS export_id
        FROM saved_links saved
        -- The old foreign keys could delete a link while leaving its JSON
        -- reference behind. Only carry forward references to existing jobs.
        LEFT JOIN jobs script ON script.id = coalesce(saved.script_id, nullif(saved.state ->> 'scriptJobId', '')::uuid)
        LEFT JOIN jobs graphics ON graphics.id = coalesce(saved.graphics_id, nullif(saved.state ->> 'graphicsJobId', '')::uuid)
        LEFT JOIN jobs export ON export.id = coalesce(saved.export_id, nullif(saved.state ->> 'exportJobId', '')::uuid)
    )
    UPDATE jobs video
    SET script_job_id = links.script_id, graphics_job_id = links.graphics_id, export_job_id = links.export_id,
        state = CASE WHEN links.state -> 'scriptJobId' IS NOT NULL OR links.state -> 'graphicsJobId' IS NOT NULL
                          OR links.state -> 'exportJobId' IS NOT NULL
            THEN (SELECT coalesce(replace(json_object_agg(key, value ORDER BY position)::text, masked_nul, nul_escape), '{}')::json
                  FROM json_each(links.state) WITH ORDINALITY AS fields(key, value, position)
                  WHERE key NOT IN ('scriptJobId', 'graphicsJobId', 'exportJobId'))
            ELSE video.state END
    FROM resolved_links links
    WHERE video.id = links.id AND (
        links.script_id IS NOT NULL OR links.graphics_id IS NOT NULL OR links.export_id IS NOT NULL
        OR links.state -> 'scriptJobId' IS NOT NULL OR links.state -> 'graphicsJobId' IS NOT NULL
        OR links.state -> 'exportJobId' IS NOT NULL
    );

    SELECT video.id AS video_job_id, expected.kind INTO conflicting_link
    FROM jobs video
    CROSS JOIN LATERAL (VALUES (video.script_job_id, 'scripts'), (video.graphics_job_id, 'graphics'),
                              (video.export_job_id, 'exports')) AS expected(id, kind)
    JOIN jobs child ON child.id = expected.id
    WHERE child.kind <> expected.kind
    LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'Wrong child job kind for video %, expected %', conflicting_link.video_job_id, conflicting_link.kind;
    END IF;
END $$;

ALTER TABLE jobs ADD CONSTRAINT jobs_video_links CHECK (
    (kind = 'videos' OR (script_job_id IS NULL AND graphics_job_id IS NULL AND export_job_id IS NULL))
    AND script_job_id IS DISTINCT FROM id AND graphics_job_id IS DISTINCT FROM id AND export_job_id IS DISTINCT FROM id
);
ALTER TABLE jobs ADD FOREIGN KEY (script_job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE SET NULL (script_job_id);
ALTER TABLE jobs ADD FOREIGN KEY (graphics_job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE SET NULL (graphics_job_id);
ALTER TABLE jobs ADD FOREIGN KEY (export_job_id, project_id) REFERENCES jobs (id, project_id) ON DELETE SET NULL (export_job_id);

CREATE INDEX jobs_script_job ON jobs (script_job_id) WHERE script_job_id IS NOT NULL;
CREATE INDEX jobs_graphics_job ON jobs (graphics_job_id) WHERE graphics_job_id IS NOT NULL;
CREATE INDEX jobs_export_job ON jobs (export_job_id) WHERE export_job_id IS NOT NULL;

DROP TABLE job_links;

ALTER TABLE versions ADD COLUMN is_current boolean NOT NULL DEFAULT false;
ALTER TABLE versions ADD COLUMN approved_at timestamptz;
ALTER TABLE versions ADD COLUMN selected_at timestamptz;
ALTER TABLE versions ADD COLUMN storage_key text;
ALTER TABLE versions ADD COLUMN mime text;
ALTER TABLE versions ADD COLUMN bytes bigint;
ALTER TABLE versions ADD COLUMN sha256 text;

-- Each supported output has exactly one kind of artifact per version.
-- Refuse unexpected legacy combinations before discarding the old table.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM artifacts a JOIN versions v ON v.id = a.version_id
        WHERE (v.step_key, a.role) NOT IN (
            ('preview', 'preview_bundle'), ('export', 'mp4'), ('style', 'style_preview')
        )
    ) THEN
        RAISE EXCEPTION 'Unexpected artifact role for version step';
    END IF;
END $$;

UPDATE versions v SET is_current = true, approved_at = s.approved_at, selected_at = s.updated_at
FROM selections s WHERE v.id = s.version_id;

UPDATE versions v SET storage_key = a.storage_key, mime = a.mime, bytes = a.bytes, sha256 = a.sha256
FROM artifacts a WHERE v.id = a.version_id;

DROP TABLE selections;
DROP TABLE version_inputs;
DROP TABLE artifacts;

ALTER TABLE versions DROP COLUMN parent_id;
ALTER TABLE versions DROP COLUMN number;
-- Scene source and compiled bundles are already stored in every published preview.
DELETE FROM versions WHERE step_key = 'scene';
ALTER TABLE versions DROP CONSTRAINT versions_step_key_check;
ALTER TABLE versions ADD CONSTRAINT versions_step_key_check
    CHECK (step_key IN ('analysis', 'script', 'assets', 'preview', 'export', 'style'));
ALTER TABLE versions DROP CONSTRAINT versions_id_project_id_key;
ALTER TABLE versions DROP CONSTRAINT versions_id_project_id_step_key_part_key_key;

CREATE UNIQUE INDEX versions_current ON versions (project_id, step_key, part_key) WHERE is_current;
ALTER TABLE versions ADD CONSTRAINT versions_current_metadata CHECK (
    is_current = (selected_at IS NOT NULL) AND (approved_at IS NULL OR is_current)
);
CREATE UNIQUE INDEX versions_storage_key ON versions (storage_key) WHERE storage_key IS NOT NULL;
ALTER TABLE versions ADD CONSTRAINT versions_storage_key_check CHECK (
    storage_key IS NULL OR (
        storage_key <> '' AND storage_key !~ '(^/|(^|/)\.\.?(/|$)|[[:cntrl:]])'
        AND position(chr(92) IN storage_key) = 0
    )
);
ALTER TABLE versions ADD CONSTRAINT versions_media_check CHECK (
    (storage_key IS NULL AND mime IS NULL AND bytes IS NULL AND sha256 IS NULL)
    OR (storage_key IS NOT NULL AND mime IS NOT NULL
        AND (step_key, mime) IN (('preview', 'text/html'), ('export', 'video/mp4'), ('style', 'image/png'))
        AND ((step_key = 'preview' AND bytes IS NULL)
             OR (step_key IN ('export', 'style') AND bytes IS NOT NULL AND bytes > 0 AND sha256 IS NOT NULL))
        AND (sha256 IS NULL OR sha256 ~ '^[a-f0-9]{64}$'))
);
