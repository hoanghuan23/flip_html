"""Stable timing keys for a named part inside a unique speech phrase."""


def cue_key(item):
    cue = item['cue']
    offset = item.get('cue_offset', 0)
    return cue if not offset else cue + '\u241f' + str(offset)
