"""Renderer dispatch uses the snapshot's captured style."""

ENGINE_NAMES = ('motion-canvas', 'three-js')
COMPILED_RENDERERS = ('motion-canvas-v1', 'three-js-v1')


def engine_for_context(context):
    name = context.get('render_engine', 'motion-canvas')
    if name == 'motion-canvas':
        import motion_canvas_motion
        return motion_canvas_motion
    if name == 'three-js':
        import three_motion
        return three_motion
    raise ValueError(f'Engine không hỗ trợ: {name}.')
