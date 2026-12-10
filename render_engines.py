"""Renderer dispatch always uses the snapshot's captured context, not today's style."""


def engine_for_context(context):
    name = context.get('render_engine', 'motion-canvas')
    if name == 'motion-canvas':
        import motion_canvas_motion
        return motion_canvas_motion
    if name == 'three-motion':
        if context.get('schema_version') == 'three-motion-v2':
            import three_v2_motion
            return three_v2_motion
        import three_motion
        return three_motion
    raise ValueError(f'Engine không hỗ trợ: {name}.')
