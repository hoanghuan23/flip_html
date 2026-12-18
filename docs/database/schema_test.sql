-- Kiểm tra schema theo đúng các tình huống của Agent video.
-- Chạy trên database trống: psql -v ON_ERROR_STOP=1 -f schema.sql -f schema_test.sql. Mọi dữ liệu thử được hoàn tác.
BEGIN;
CREATE FUNCTION pg_temp.must(ok boolean, what text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN IF ok IS NOT TRUE THEN RAISE EXCEPTION 'SAI: %', what; END IF; RAISE NOTICE 'đạt: %', what; END $$;
CREATE FUNCTION pg_temp.refused(sql text, code text, what text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN EXECUTE sql; EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE <> code THEN RAISE EXCEPTION 'SAI MÃ LỖI % (%): %', SQLSTATE, SQLERRM, what; END IF;
        RAISE NOTICE 'đạt: %', what; RETURN;
    END;
    RAISE EXCEPTION 'SAI, database cho phép: %', what;
END $$;

DO $$
DECLARE
    ka uuid; kb uuid; p uuid; q uuid; jv uuid; js uuid; jg uuid; je uuid; je2 uuid; jr uuid;
    s1 uuid; s2 uuid; s3 uuid; sq uuid; n1 uuid; n2 uuid; c uuid; ch uuid; o1 uuid; sd text;
BEGIN
    -- Key của user
    INSERT INTO provider_configs (user_id, provider, name, model, key_last4) VALUES ('an', 'codex', 'k', 'm1', '1111') RETURNING id INTO ka;
    INSERT INTO provider_configs (user_id, provider, name, model, key_last4) VALUES ('binh', 'codex', 'k', 'm1', '2222') RETURNING id INTO kb;
    INSERT INTO provider_configs (user_id, provider, name, model, key_last4) VALUES ('an', 'codex', 'k2', 'm2', '3333');
    PERFORM pg_temp.must((SELECT count(*) FROM provider_configs WHERE user_id = 'an' AND deleted_at IS NULL) = 2, 'một user lưu được nhiều key');

    -- Phong cách có sẵn
    INSERT INTO styles (id, name, category_ids, published_revision) VALUES ('art_line', 'Art Line', '{news}', 1);
    INSERT INTO style_revisions (style_id, revision, design, skill) VALUES ('art_line', 1, '{"color": "den"}', 'quy tắc 1');

    -- Dự án và key
    PERFORM pg_temp.refused('INSERT INTO projects (user_id, external_id) VALUES (''an'', ''p-0'')', '23502', 'dự án bắt buộc chọn key');
    INSERT INTO projects (user_id, external_id, content, category_id, style_id, provider_config_id) VALUES ('an', 'p-1', 'Bài báo', 'news', 'art_line', ka) RETURNING id INTO p;
    INSERT INTO projects (user_id, external_id, provider_config_id) VALUES ('binh', 'p-1', kb) RETURNING id INTO q;
    PERFORM pg_temp.must(p <> q, 'hai user trùng projectId không xung đột');
    PERFORM pg_temp.refused(format('UPDATE projects SET provider_config_id = %L WHERE id = %L', kb, p), '23503', 'dự án không dùng được key của user khác');
    PERFORM pg_temp.refused(format('INSERT INTO jobs (user_id, project_id, kind, provider_config_id) VALUES (''binh'', %L, ''script'', %L)', p, kb), '23503',
        'không tạo tác vụ trong dự án của user khác');
    PERFORM pg_temp.refused(format('INSERT INTO jobs (user_id, project_id, kind, provider_config_id) VALUES (''an'', %L, ''export'', %L)', p, kb), '23503',
        'tác vụ không dùng được key của user khác');
    INSERT INTO images (project_id, number, kind, filename, storage_key, mime, bytes, sha256) VALUES (p, 1, 'reference', 'a.png', 'k/a.png', 'image/png', 1, 'x');

    -- Tạo video: tác vụ cha, con là kịch bản và đồ họa
    INSERT INTO jobs (user_id, project_id, kind, request_id, status, provider_config_id, model) VALUES ('an', p, 'video', 'r1', 'running', ka, 'm1') RETURNING id INTO jv;
    PERFORM pg_temp.refused(format('INSERT INTO jobs (user_id, project_id, kind, provider_config_id) VALUES (''an'', %L, ''video'', %L)', p, ka), '23505', 'mỗi dự án chỉ chạy một lần tạo video');
    PERFORM pg_temp.refused(format('INSERT INTO jobs (user_id, project_id, kind, request_id, provider_config_id) VALUES (''an'', %L, ''export'', ''r1'', %L)', p, ka), '23505', 'chặn gửi trùng request_id');
    INSERT INTO jobs (user_id, project_id, parent_id, kind, status, provider_config_id) VALUES ('an', p, jv, 'script', 'succeeded', ka) RETURNING id INTO js;
    INSERT INTO step_results (project_id, input_hash, name, data, job_id) VALUES (p, 'h-research', 'research', '{"facts": 3}', js), (p, 'h-outline', 'outline', '{"scenes": 2}', js);
    INSERT INTO scripts (project_id, job_id, operation, title, data) VALUES (p, js, 'create', 'Bản 1', '{"scenes": [{"id": "s1"}, {"id": "s2"}]}') RETURNING id INTO s1;
    UPDATE projects SET script_id = s1, title = 'Bản 1' WHERE id = p;
    INSERT INTO usage (job_id, stage, operation, model, requests, input_tokens, output_tokens, cached_tokens) VALUES (js, 'script', 'research', 'm1', 2, 1000, 200, 300);
    INSERT INTO jobs (user_id, project_id, parent_id, kind, status, stage, provider_config_id) VALUES ('an', p, jv, 'graphics', 'failed', 'phase_2', ka) RETURNING id INTO jg;
    INSERT INTO job_events (job_id, seq, type, data) VALUES (jg, 1, 'phase_published', '{"phase": 1}'), (jg, 2, 'error', '{"message": "mất mạng"}');
    INSERT INTO usage (job_id, stage, phase, requests, input_tokens, output_tokens) VALUES (jg, 'graphics', '1', 1, 500, 100), (jg, 'graphics', '2', 1, NULL, NULL);
    UPDATE jobs SET status = 'failed', finished_at = now() WHERE id = jv;

    -- Hôm sau mở lại: biết kịch bản đang chọn, bước lỗi, JSON đã lưu
    PERFORM pg_temp.must((SELECT title FROM scripts WHERE id = (SELECT script_id FROM projects WHERE user_id = 'an' AND external_id = 'p-1')) = 'Bản 1',
        'mở lại dự án: có ngay kịch bản đang chọn');
    PERFORM pg_temp.must((SELECT stage FROM jobs WHERE project_id = p AND kind = 'graphics' ORDER BY created_at DESC LIMIT 1) = 'phase_2',
        'biết lần chạy trước dừng ở cảnh nào');
    PERFORM pg_temp.must((SELECT count(*) FROM step_results WHERE project_id = p AND input_hash IN ('h-research', 'h-outline')) = 2,
        'chạy lại: tìm thấy JSON trung gian, không gọi AI lại');
    PERFORM pg_temp.must((SELECT count(*) FROM job_events WHERE job_id = jg) = 2, 'giữ lịch sử tiến độ của lần chạy lỗi');

    -- Sửa kịch bản nhiều lần rồi chọn bản
    INSERT INTO jobs (user_id, project_id, kind, status, provider_config_id) VALUES ('an', p, 'script_revision', 'succeeded', ka) RETURNING id INTO jr;
    INSERT INTO scripts (project_id, job_id, base_id, operation, scene_id, instruction, title, data)
        VALUES (p, jr, s1, 'edit_scene', 's2', 'Ngắn hơn', 'Bản 2', '{"scenes": [{"id": "s1"}, {"id": "s2", "short": true}]}') RETURNING id INTO s2;
    INSERT INTO scripts (project_id, base_id, operation, title, data) SELECT p, s2, 'undo', 'Bản 3', data FROM scripts WHERE id = s1 RETURNING id INTO s3;
    UPDATE projects SET script_id = s2 WHERE id = p;
    PERFORM pg_temp.must((SELECT count(*) FROM scripts WHERE project_id = p) = 3 AND (SELECT script_id FROM projects WHERE id = p) = s2,
        'giữ đủ ba bản kịch bản, chọn được bản 2');
    PERFORM pg_temp.must((SELECT instruction FROM scripts WHERE id = s2) = 'Ngắn hơn', 'biết bản nào sinh ra từ yêu cầu nào');
    INSERT INTO scripts (project_id, operation, data) VALUES (q, 'create', '{}') RETURNING id INTO sq;
    PERFORM pg_temp.refused(format('UPDATE projects SET script_id = %L WHERE id = %L', sq, p), '23503', 'không chọn được kịch bản của dự án khác');

    -- Preview, xuất MP4
    INSERT INTO snapshots (project_id, job_id, script_id, style_id, style_revision, complete, total_phases, duration, phases, storage_key)
        VALUES (p, jg, s2, 'art_line', 1, true, 2, 12.5, '[{"id": "s1"}, {"id": "s2"}]', 'previews/a') RETURNING id INTO n1;
    PERFORM pg_temp.refused(format('INSERT INTO snapshots (project_id, script_id, style_id, style_revision, total_phases, storage_key) VALUES (%L, %L, ''art_line'', 9, 1, ''x'')', p, s2),
        '23503', 'preview phải ghi đúng bản phong cách đã dùng');
    INSERT INTO jobs (user_id, project_id, kind, status, provider_config_id) VALUES ('an', p, 'export', 'succeeded', ka) RETURNING id INTO je;
    INSERT INTO exports (project_id, job_id, snapshot_id, storage_key, bytes, duration, width, height) VALUES (p, je, n1, 'exports/a.mp4', 10, 12.5, 1920, 1080);
    INSERT INTO jobs (user_id, project_id, kind, status, error, provider_config_id) VALUES ('an', p, 'export', 'failed', 'ffmpeg lỗi', ka) RETURNING id INTO je2;
    PERFORM pg_temp.must((SELECT job_id FROM exports WHERE project_id = p ORDER BY created_at DESC LIMIT 1) = je,
        'lần xuất mới lỗi, video tốt trước đó vẫn còn');

    -- Sửa cảnh qua chat
    INSERT INTO chats (user_id, kind, project_id, snapshot_id) VALUES ('an', 'phase_edit', p, n1) RETURNING id INTO c;
    PERFORM pg_temp.refused(format('INSERT INTO chats (user_id, kind, project_id) VALUES (''an'', ''phase_edit'', %L)', p), '23514', 'chat sửa cảnh phải gắn với preview');
    INSERT INTO messages (chat_id, thread, role, text) VALUES (c, 's2', 'user', 'Đổi màu chữ'), (c, 's2', 'assistant', 'Đã đổi'), (c, 's1', 'user', 'To hơn');
    INSERT INTO snapshots (project_id, script_id, parent_id, style_id, style_revision, complete, total_phases, storage_key)
        VALUES (p, s2, n1, 'art_line', 1, true, 2, 'previews/b') RETURNING id INTO n2;
    UPDATE projects SET snapshot_id = n2 WHERE id = p;
    PERFORM pg_temp.must((SELECT count(*) FROM messages WHERE chat_id = c AND thread = 's2') = 2, 'lịch sử chat tách theo từng cảnh');
    PERFORM pg_temp.must((SELECT parent_id FROM snapshots WHERE id = n2) = n1, 'preview sau khi sửa biết bản trước, quay lại được');

    -- Phong cách user tạo qua chat, cải tiến Skill thêm bản mới
    INSERT INTO styles (id, user_id, name, source_style_id) VALUES ('u_an_1', 'an', 'Của An', 'art_line') RETURNING id INTO sd;
    PERFORM pg_temp.refused(format('INSERT INTO chats (user_id, kind, style_id) VALUES (''an'', ''style'', %L)', sd), '23514', 'chat phong cách ngoài dự án phải chọn key');
    PERFORM pg_temp.refused(format('INSERT INTO chats (user_id, kind, style_id, provider_config_id) VALUES (''an'', ''style'', %L, %L)', sd, kb), '23503', 'chat không dùng được key của user khác');
    INSERT INTO chats (user_id, kind, style_id, provider_config_id) VALUES ('an', 'style', sd, ka);
    INSERT INTO style_revisions (style_id, revision, design) VALUES (sd, 1, '{"v": 1}'), (sd, 2, '{"v": 2}');
    UPDATE styles SET published_revision = 2 WHERE id = sd;
    PERFORM pg_temp.must((SELECT count(*) FROM styles WHERE published_revision IS NOT NULL AND (user_id IS NULL OR user_id = 'an')) = 2,
        'danh sách chọn: phong cách có sẵn và phong cách đã lưu của chính user');
    INSERT INTO chats (user_id, kind, project_id, snapshot_id, style_id) VALUES ('an', 'skill', p, n2, 'art_line');
    INSERT INTO style_revisions (style_id, revision, design, skill) VALUES ('art_line', 2, '{"color": "den"}', 'quy tắc 2');
    PERFORM pg_temp.must((SELECT style_revision FROM snapshots WHERE id = n1) = 1, 'Skill có bản mới, preview cũ vẫn ghi bản đã dùng');
    PERFORM pg_temp.refused('DELETE FROM styles WHERE id = ''art_line''', '23503', 'không xóa được phong cách đang được preview dùng');

    -- Nhân vật
    INSERT INTO characters (user_id, origin, reference_key) VALUES ('an', 'ai', 'kits/a.png') RETURNING id INTO ch;
    INSERT INTO chats (user_id, kind, character_id, provider_config_id) VALUES ('an', 'character', ch, ka) RETURNING id INTO c;
    INSERT INTO messages (chat_id, role, text) VALUES (c, 'user', 'Vẫy tay');
    INSERT INTO character_outputs (character_id, kind, storage_key) VALUES (ch, 'pose', 'kits/p1.png') RETURNING id INTO o1;
    INSERT INTO character_outputs (character_id, kind, base_output_id, storage_key) VALUES (ch, 'animation', o1, 'kits/a1.gif');
    PERFORM pg_temp.refused(format('INSERT INTO chats (user_id, kind, character_id, provider_config_id) VALUES (''binh'', ''character'', %L, %L)', ch, kb), '23503',
        'không chat được với nhân vật của user khác');
    DELETE FROM characters WHERE id = ch;
    PERFORM pg_temp.must(NOT EXISTS (SELECT 1 FROM character_outputs WHERE character_id = ch) AND NOT EXISTS (SELECT 1 FROM chats WHERE character_id = ch),
        'xóa nhân vật là xóa cả tư thế, chuyển động và lịch sử chat');

    -- Token
    PERFORM pg_temp.must((SELECT sum(input_tokens) FROM token_usage WHERE user_id = 'an') = 1500
        AND (SELECT sum(rows_not_measured) FROM token_usage WHERE user_id = 'an') = 1
        AND (SELECT input_tokens FROM token_usage WHERE user_id = 'an' AND kind = 'script') = 1000,
        'tổng token theo user, loại tác vụ, model; phần không đo được tách riêng');

    -- Xóa dự án
    DELETE FROM projects WHERE id = p;
    PERFORM pg_temp.must(NOT EXISTS (SELECT 1 FROM jobs WHERE project_id = p) AND NOT EXISTS (SELECT 1 FROM scripts WHERE project_id = p)
        AND NOT EXISTS (SELECT 1 FROM usage WHERE job_id = js) AND NOT EXISTS (SELECT 1 FROM chats WHERE project_id = p),
        'xóa dự án là xóa sạch tác vụ, kịch bản, preview, MP4, chat và token của nó');
    PERFORM pg_temp.must(EXISTS (SELECT 1 FROM styles WHERE id = 'art_line'), 'phong cách vẫn còn sau khi xóa dự án');
END $$;
ROLLBACK;
