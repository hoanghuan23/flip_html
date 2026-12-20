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
