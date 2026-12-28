import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.codex_sampling_metrics import sampling_metrics


class SamplingMetricsTests(unittest.TestCase):
    def test_counts_samples_only_when_whole_turn_is_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'logs.sqlite'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE logs (id INTEGER PRIMARY KEY,thread_id TEXT,target TEXT,feedback_log_body TEXT)')
                db.executemany('INSERT INTO logs VALUES (?,?,?,?)', [
                    (1, 't', 'codex_core::session::handlers', 'turn_id=abc operation="turn_input"'),
                    (2, 't', 'codex_core::session::turn',
                     'turn_id=abc post sampling token usage total_usage_tokens=100 needs_follow_up=true'),
                    (3, 't', 'codex_core::session::turn',
                     'turn_id=abc post sampling token usage total_usage_tokens=130 needs_follow_up=false'),
                    (4, 't', 'codex_core::session::turn',
                     'turn_id=other post sampling token usage total_usage_tokens=999 needs_follow_up=false')])
            db.close()
            metrics = sampling_metrics('t', 'abc', database=path)
            self.assertEqual(metrics['model_steps'], 2)
            self.assertEqual(metrics['context_start_tokens'], 100)
            self.assertEqual(metrics['context_end_tokens'], 130)
            self.assertEqual(sampling_metrics('t', 'other', database=path), {})
            with sqlite3.connect(path) as db:
                db.execute('DELETE FROM logs WHERE id=3')
            db.close()
            self.assertEqual(sampling_metrics('t', 'abc', database=path), {})

    def test_unavailable_diagnostics_do_not_invent_steps(self):
        self.assertEqual(sampling_metrics('t', 'x', database='missing-diagnostic.sqlite'), {})
