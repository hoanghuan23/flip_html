# Preview and video integration

The SVG engine outputs scene data, not a standalone video project. The application owns
the HTML shell, local runtime bundle, audio and HyperFrames export. `window.renderAt(t)`
is the deterministic entry point used for frame inspection/export.

Keep artwork complete at action boundaries and use explicit tracks. Do not include
clocks, playback controls, card framing, pointer input or page-level UI in the SVG.
The standalone preview may autoplay; export seeks exact times. Uploaded images
and voiceover are handled outside model-authored SVG.

Before delivery, inspect representative full frames and crops as described in
`verify.md`. Technical validation and an MP4 encoding pass do not establish that
the drawing is readable. Do not refer to external example projects, capture scripts
or services that are not part of the installed skill.
