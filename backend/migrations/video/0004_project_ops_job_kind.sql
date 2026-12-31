-- Chat edits of a finished project (script-edits, phase-edits) are stored as kind 'project_ops'.
ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check CHECK (kind IN
    ('scripts', 'graphics', 'videos', 'exports', 'phase_edits', 'animation_edits',
     'skill_improvements', 'style_drafts', 'character_kits', 'project_ops'));
