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
