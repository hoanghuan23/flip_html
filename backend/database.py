"""PostgreSQL connection, video migrations, and explicit legacy replacement."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import threading

MIGRATIONS = Path(__file__).with_name('migrations') / 'video'
LEGACY = Path(__file__).with_name('legacy_tables.json')
VIDEO_BASELINE = '0001_video_schema.sql'
VIDEO_BASELINE_SHA256 = 'a82722ac715200dda91a343879760d663880faa4e5c65732dfe7b943300eabbe'
PREVIOUS_VIDEO_MIGRATIONS = {
    '0001_video.sql': '42a3de31cc5dd0b1bd233166b2b2b810d1f8617da0f01ceef5b8cf46ef83dfe6',
    '0002_merge_job_links.sql': 'a294befaa207a7a5337b22f1e5efccdd46d9dff8325b35e085414042f7df5097',
    '0003_simplify_versions.sql': 'bc0022df920fa6e66574e12c13225fb52503d16000bfa79da6f706ef5af7b618',
    '0004_animation_edits.sql': 'fd62300ff9285efd4cece091d6197ee56cfd39a6700454c5c03ef486288bd200',
}
RETIRED_VIDEO_TABLES = {'job_links', 'version_inputs', 'selections', 'artifacts'}
TARGET_DATABASE = 'agent_gen_video_animation'
LOCK = 727002
LEDGER = """CREATE TABLE IF NOT EXISTS agent_migrations (
    name text PRIMARY KEY,
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""
LEGACY_USAGE_COLUMNS = ('user_id', 'project_id', 'kind', 'provider_config_id', 'model', 'day', 'jobs', 'requests',
                        'input_tokens', 'output_tokens', 'cached_tokens', 'rows_not_measured')
SHARED_ONLY = {'agents', 'agent_steps', 'files', 'stale_selections', 'workspace_uid'}
_pool = None
_lock = threading.Lock()


def database_url():
    import plant_kurzge  # noqa: F401 - load the project's .env
    return os.environ.get('AGENT_DATABASE_URL', '').strip()


def enabled():
    return bool(database_url())


def pool():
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


def migration_files():
    return sorted(MIGRATIONS.glob('*.sql'))


def migrate():
    with pool().connection() as db:
        apply_migrations(db)


def relations(db):
    return {row['relname']: row for row in db.execute(
        """SELECT c.oid, c.relname, c.relkind
           FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = current_schema() AND c.relkind IN ('r','p','v','m','f','S')""")}


def apply_migrations(db):
    db.execute('SELECT pg_advisory_xact_lock(%s)', (LOCK,))
    objects = relations(db)
    migrations = {path.name: path.read_bytes() for path in migration_files()}
    if 'agent_migrations' in objects:
        applied = {row['name']: row['sha256'] for row in db.execute('SELECT name, sha256 FROM agent_migrations')}
        previous = {name: applied.pop(name) for name in PREVIOUS_VIDEO_MIGRATIONS if name in applied}
        if previous:
            if previous != PREVIOUS_VIDEO_MIGRATIONS:
                raise RuntimeError('Ledger migration video cũ chưa đầy đủ hoặc checksum không khớp. '
                                   'Hãy kiểm tra bằng phiên bản 4958968 trước khi nâng cấp.')
            # The complete previous chain is equivalent to the baseline. Keep its ledger intact.
            applied.setdefault(VIDEO_BASELINE, VIDEO_BASELINE_SHA256)
        if set(applied) - set(migrations):
            raise RuntimeError('Ledger chứa migration khác bộ migration video. Hãy kiểm kê database.')
    else:
        applied = {}
    if not applied:
        expected = set(json.loads(LEGACY.read_text())) | SHARED_ONLY | RETIRED_VIDEO_TABLES | {'token_usage'}
        for source in migrations.values():
            expected.update(re.findall(r'^CREATE (?:TABLE|VIEW) (\w+)', source.decode(), re.M))
        clashes = expected & objects.keys()
        if clashes:
            raise RuntimeError('Schema đã có đối tượng cần kiểm kê: ' + ', '.join(sorted(clashes)))
    if 'agent_migrations' not in objects:
        db.execute(LEDGER)
    for name, source in migrations.items():
        checksum = hashlib.sha256(source).hexdigest()
        if name in applied:
            if checksum != applied[name]:
                raise RuntimeError(f'Migration {name} khác bản đã chạy.')
        else:
            db.execute(source.decode('utf-8'))
            db.execute('INSERT INTO agent_migrations (name, sha256) VALUES (%s, %s)', (name, checksum))


class SingleServer:
    """The in-process queues require exclusive ownership of the target schema."""

    def __enter__(self):
        import psycopg
        self.connection = psycopg.connect(database_url(), autocommit=True)
        try:
            acquired = self.connection.execute(
                'SELECT pg_try_advisory_lock(%s, hashtext(current_schema()))', (LOCK,)).fetchone()[0]
            if not acquired:
                raise RuntimeError('Một máy chủ video khác đang dùng schema này.')
        except BaseException:
            self.connection.close()
            raise
        return self

    def __exit__(self, *error):
        self.connection.close()


def inventory(db):
    from psycopg import sql
    server = dict(db.execute(
        'SELECT current_database() AS database, current_schema() AS schema, '
        'inet_server_addr()::text AS address, inet_server_port() AS port, '
        "pg_postmaster_start_time()::text AS server_started, current_setting('server_version') AS version").fetchone())
    objects = relations(db)
    expected = json.loads(LEGACY.read_text())
    schema = server['schema']
    tables = {}
    for name, relation in sorted(objects.items()):
        if relation['relkind'] not in ('r', 'p'):
            continue
        columns = db.execute(
            'SELECT attname, format_type(atttypid, atttypmod) AS type FROM pg_attribute '
            'WHERE attrelid = %s AND attnum > 0 AND NOT attisdropped ORDER BY attnum', (relation['oid'],))
        tables[name] = {'columns': [dict(column) for column in columns]}
        if name in expected:
            tables[name]['rows'] = db.execute(
                sql.SQL('SELECT count(*) AS n FROM {}').format(sql.Identifier(schema, name))).fetchone()['n']
    legacy_ids = [objects[name]['oid'] for name in expected.keys() & objects.keys()]
    dependencies = [dict(row) for row in db.execute(
        """SELECT conname AS name, conrelid::regclass::text AS dependent,
                  confrelid::regclass::text AS referenced
           FROM pg_constraint WHERE contype = 'f'
             AND confrelid = ANY(%s::oid[]) AND NOT (conrelid = ANY(%s::oid[])) ORDER BY 2, 1""",
        (legacy_ids, legacy_ids))]
    dependencies.extend(dict(row) for row in db.execute(
        """SELECT DISTINCT n.nspname || '.' || c.relname AS dependent,
                  d.refobjid::regclass::text AS referenced
           FROM pg_depend d JOIN pg_rewrite r ON d.classid = 'pg_rewrite'::regclass AND d.objid = r.oid
           JOIN pg_class c ON c.oid = r.ev_class JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE d.refclassid = 'pg_class'::regclass AND d.refobjid = ANY(%s::oid[])
             AND NOT (n.nspname = current_schema() AND c.relname = 'token_usage') ORDER BY 1, 2""",
        (legacy_ids,)))
    view = objects.get('token_usage')
    view_columns = tuple(row['attname'] for row in db.execute(
        'SELECT attname FROM pg_attribute WHERE attrelid=%s AND attnum>0 AND NOT attisdropped ORDER BY attnum',
        (view['oid'] if view else None,)))
    recognized = all(name in tables and [col['attname'] for col in tables[name]['columns']] == expected[name]
                     for name in expected)
    report = {**server, 'tables': tables, 'objects': {k: v['relkind'] for k, v in sorted(objects.items())},
              'external_dependencies': dependencies,
              'legacy_replaceable': (recognized and not dependencies and 'agent_migrations' not in objects
                                     and not SHARED_ONLY & objects.keys() and view is not None and view['relkind'] == 'v'
                                     and view_columns == LEGACY_USAGE_COLUMNS)}
    report['confirmation'] = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
    return report


def backup(destination):
    from psycopg.conninfo import conninfo_to_dict
    destination = Path(destination).expanduser().resolve()
    names = {'dbname': 'PGDATABASE', 'host': 'PGHOST', 'hostaddr': 'PGHOSTADDR', 'port': 'PGPORT',
             'user': 'PGUSER', 'password': 'PGPASSWORD', 'sslmode': 'PGSSLMODE', 'sslrootcert': 'PGSSLROOTCERT',
             'sslcert': 'PGSSLCERT', 'sslkey': 'PGSSLKEY', 'service': 'PGSERVICE', 'passfile': 'PGPASSFILE',
             'options': 'PGOPTIONS', 'connect_timeout': 'PGCONNECT_TIMEOUT', 'channel_binding': 'PGCHANNELBINDING',
             'application_name': 'PGAPPNAME'}
    params = conninfo_to_dict(database_url())
    if set(params) - names.keys():
        raise RuntimeError('DSN chứa tùy chọn chưa hỗ trợ khi sao lưu qua pg_dump.')
    env = {**os.environ, **{names[key]: value for key, value in params.items()}}
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        subprocess.run(['pg_dump', '-w', '--format=custom'], stdout=stream, env=env, check=True)
    verified = subprocess.run(['pg_restore', '--list', str(destination)], capture_output=True, check=True)
    if not verified.stdout:
        raise RuntimeError('Không đọc được danh mục bản sao PostgreSQL.')
    return destination


def replace_legacy(confirmation, destination):
    from psycopg import sql
    with SingleServer(), pool().connection() as db:
        db.execute("SET LOCAL lock_timeout = '10s'")
        if destination is None:
            db.execute('SET LOCAL row_security = off')
        initial = inventory(db)
        if not initial['legacy_replaceable'] or initial['database'] != TARGET_DATABASE:
            raise RuntimeError('Bộ bảng hiện tại cần được rà soát trước khi thay thế.')
        if confirmation != initial['confirmation']:
            raise RuntimeError('Mã xác nhận không khớp bản kiểm kê hiện tại.')
        tables = sql.SQL(', ').join(sql.Identifier(initial['schema'], name)
                                    for name in sorted(json.loads(LEGACY.read_text())))
        lock_mode = sql.SQL('ACCESS EXCLUSIVE' if destination is None else 'SHARE ROW EXCLUSIVE')
        db.execute(sql.SQL('LOCK TABLE {} IN {} MODE').format(tables, lock_mode))
        locked = inventory(db)
        if locked['confirmation'] != confirmation:
            raise RuntimeError('Database đã thay đổi. Hãy kiểm kê và xác nhận lại.')
        if destination is None and any(locked['tables'][name]['rows'] != 0 for name in json.loads(LEGACY.read_text())):
            raise RuntimeError('Chỉ thay schema không sao lưu khi cả 16 bảng cũ đều trống.')
        saved = backup(destination) if destination is not None else None
        db.execute(sql.SQL('DROP VIEW {} RESTRICT').format(sql.Identifier(initial['schema'], 'token_usage')))
        db.execute(sql.SQL('DROP TABLE {} RESTRICT').format(tables))
        apply_migrations(db)
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('inspect')
    commands.add_parser('init')
    replace = commands.add_parser('replace-legacy')
    replace.add_argument('--confirm', required=True)
    backup_mode = replace.add_mutually_exclusive_group(required=True)
    backup_mode.add_argument('--backup-file')
    backup_mode.add_argument('--empty-without-backup', action='store_true',
                             help='Chỉ áp dụng khi cả 16 bảng đã khóa đều trống.')
    options = parser.parse_args()
    if not enabled():
        parser.error('Cần đặt AGENT_DATABASE_URL.')
    try:
        if options.command == 'inspect':
            with pool().connection() as db:
                db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                print(json.dumps(inventory(db), ensure_ascii=False, indent=2))
        elif options.command == 'init':
            with SingleServer():
                migrate()
            print('Đã khởi tạo schema video.')
        else:
            saved = replace_legacy(options.confirm, options.backup_file)
            print(f'Đã thay thế schema. Bản sao: {saved}' if saved else
                  'Đã thay thế bộ bảng trống bằng schema video.')
    finally:
        close()


if __name__ == '__main__':
    main()
