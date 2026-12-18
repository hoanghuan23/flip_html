"""Database dùng chung của các agent. Không đặt AGENT_DATABASE_URL thì project vẫn lưu bằng file."""
import hashlib
import os
from pathlib import Path
import threading

MIGRATIONS = Path(__file__).with_name('migrations')
LOCK = 727002
_pool = None
_lock = threading.Lock()


def database_url():
    import plant_kurzge  # noqa: F401 - nạp .env của project
    return os.environ.get('AGENT_DATABASE_URL', '').strip()


def enabled():
    return bool(database_url())


def pool():
    """Mỗi khối `with pool().connection()` là một transaction."""
    global _pool
    with _lock:
        if _pool is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            _pool = ConnectionPool(database_url(), min_size=1, max_size=10, open=True, timeout=10,
                                   kwargs={'row_factory': dict_row}, check=ConnectionPool.check_connection)
        return _pool


def close():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None


def migrate():
    """Các agent dùng chung một bộ migration; file đã chạy không được sửa nội dung."""
    with pool().connection() as db:
        db.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK,))
        db.execute('CREATE TABLE IF NOT EXISTS agent_migrations '
                   '(name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())')
        done = {row['name']: row['sha256'] for row in db.execute('SELECT name, sha256 FROM agent_migrations')}
        if not done:
            clash = db.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema() AND tablename IN "
                               "('agents', 'projects', 'jobs', 'messages', 'files', 'versions', 'provider_configs')").fetchall()
            if clash:
                raise RuntimeError('Database đã có bảng của ứng dụng khác ('
                                   + ', '.join(sorted(row['tablename'] for row in clash))
                                   + '). Hãy tạo database mới cho AGENT_DATABASE_URL.')
        for path in sorted(MIGRATIONS.glob('*.sql')):
            sql = path.read_text(encoding='utf-8')
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if path.name not in done:
                db.execute(sql)
                db.execute('INSERT INTO agent_migrations (name, sha256) VALUES (%s, %s)', (path.name, digest))
            elif done[path.name] != digest:
                raise RuntimeError(f'Migration {path.name} khác bản đã chạy. Hãy dùng cùng phiên bản code với agent kia.')


class SingleServer:
    """Hàng đợi nằm trong tiến trình API, nên một database chỉ phục vụ một tiến trình video."""

    def __enter__(self):
        import psycopg
        self.connection = psycopg.connect(database_url(), autocommit=True)
        if not self.connection.execute('SELECT pg_try_advisory_lock(%s, hashtext(current_schema()))', (LOCK,)).fetchone()[0]:
            self.connection.close()
            raise RuntimeError('Một máy chủ video khác đang dùng database này. Hãy dừng máy chủ đó trước.')
        return self

    def __exit__(self, *error):
        self.connection.close()
