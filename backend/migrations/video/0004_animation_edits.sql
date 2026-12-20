ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check CHECK (kind IN
    ('scripts', 'graphics', 'videos', 'exports', 'phase_edits', 'animation_edits',
     'skill_improvements', 'style_drafts', 'character_kits'));
CREATE UNIQUE INDEX jobs_active_animation_edit ON jobs (project_id)
    WHERE kind = 'animation_edits' AND status IN ('queued', 'running');
