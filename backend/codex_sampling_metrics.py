"""Read sampling counters from local CLI diagnostics, without model content."""
import os
from pathlib import Path
import re
import sqlite3
from contextlib import closing


def sampling_metrics(thread_id, turn_id, *, database=None):
    """Return exact steps only when both the start and final sample are retained."""
    if not thread_id or not turn_id:
        return {}
    path = Path(database) if database else Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'logs_2.sqlite'
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=.1)) as db:
            rows = db.execute(
                "SELECT target,feedback_log_body FROM logs WHERE thread_id=? "
                "AND target IN ('codex_core::session::turn','codex_core::session::handlers') "
                "AND feedback_log_body LIKE ? ORDER BY id", (thread_id, '%' + turn_id + '%')).fetchall()
    except (sqlite3.Error, OSError):
        return {}
    started = any(target.endswith('handlers') and 'operation="turn_input"' in body for target, body in rows)
    samples = [body for target, body in rows
               if target.endswith('turn') and 'post sampling token usage ' in body]
    if not started or not samples or not re.search(r'(?:^| )needs_follow_up=false(?: |$)', samples[-1]):
        return {}
    counts = [int(match[1]) for body in samples
              if (match := re.search(r' total_usage_tokens=(\d+)', body))]
    if len(counts) != len(samples):
        return {}
    return {'model_steps': len(samples), 'model_steps_source': 'codex_sqlite_post_sampling',
            'context_start_tokens': counts[0], 'context_end_tokens': counts[-1],
            'context_measurement': 'post_sampling.total_usage_tokens'}
