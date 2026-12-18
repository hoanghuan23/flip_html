\set ON_ERROR_STOP on
BEGIN;
SELECT format('CREATE SCHEMA video_schema_test_%s', pg_backend_pid()) \gexec
SELECT format('SET LOCAL search_path TO video_schema_test_%s', pg_backend_pid()) \gexec
\ir schema.sql

DO $$
DECLARE
    p uuid;
    other uuid;
    j uuid := gen_random_uuid();
    v uuid := gen_random_uuid();
BEGIN
    INSERT INTO projects (user_id, scope, external_id) VALUES ('an', 'video', 'same') RETURNING id INTO p;
    INSERT INTO projects (user_id, scope, external_id) VALUES ('binh', 'video', 'same') RETURNING id INTO other;
    INSERT INTO jobs (id, project_id, user_id, kind, state, status, attempt, created_at, updated_at)
      VALUES (j, p, 'an', 'graphics', '{}', 'queued', 1, now(), now());
    INSERT INTO job_attempts (job_id, number, user_id, status, queued_at)
      VALUES (j, 1, 'an', 'waiting_for_user', now());
    INSERT INTO versions (id, project_id, step_key, number, job_id, attempt, data)
      VALUES (v, p, 'preview', 1, j, 1, '{}');
    INSERT INTO selections (project_id, step_key, version_id) VALUES (p, 'preview', v);
    INSERT INTO usage_calls (id, job_id, attempt, stage, operation, outcome, input_tokens, created_at)
      VALUES (gen_random_uuid(), j, 1, 'animation', 'text', 'completed', 17, now()),
             (gen_random_uuid(), j, 1, 'animation', 'text', 'failed', NULL, now());
    IF NOT EXISTS (SELECT 1 FROM token_usage WHERE input_tokens=17 AND requests=2 AND failures=1 AND unknown_requests=2) THEN
        RAISE EXCEPTION 'usage aggregation is incorrect';
    END IF;
    BEGIN
        INSERT INTO jobs (id, project_id, user_id, kind, state, status, created_at, updated_at)
          VALUES (gen_random_uuid(), p, 'binh', 'graphics', '{}', 'completed', now(), now());
        RAISE EXCEPTION 'cross-owner job accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO jobs (id, project_id, user_id, kind, state, status, created_at, updated_at)
          VALUES (gen_random_uuid(), p, 'an', 'graphics', '{}', 'running', now(), now());
        RAISE EXCEPTION 'concurrent graphics job accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO selections (project_id, step_key, version_id) VALUES (other, 'preview', v);
        RAISE EXCEPTION 'cross-project selection accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO usage_calls (id, job_id, attempt, stage, operation, outcome, input_tokens, cached_tokens, created_at)
          VALUES (gen_random_uuid(), j, 1, 'animation', 'text', 'completed', 1, 2, now());
        RAISE EXCEPTION 'invalid cached token count accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO artifacts (version_id, role, storage_key, mime)
          VALUES (v, 'preview_bundle', 'previews/../../elsewhere', 'text/html');
        RAISE EXCEPTION 'unsafe path accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END
$$;
ROLLBACK;
