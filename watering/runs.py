from dataclasses import dataclass

from rounds.storage import ApiError, decode, encode

SCHEMA = '''
CREATE TABLE IF NOT EXISTS runs (
    round_id TEXT NOT NULL,
    run TEXT NOT NULL,
    specification TEXT NOT NULL,
    stop_op TEXT,
    cutoff_op TEXT,
    PRIMARY KEY (round_id, run)
);
'''


def _ensure_cutoff_column(connection):
    columns = {row['name'] for row in connection.execute('PRAGMA table_info(runs)')}
    if 'cutoff_op' not in columns:
        connection.execute('ALTER TABLE runs ADD COLUMN cutoff_op TEXT')


@dataclass(frozen=True)
class WateringRun:
    round_id: str
    run: str
    station: str
    order: str
    bed: str
    limit: int
    stop_op: str | None = None
    cutoff_op: str | None = None
    continuation: bool = False


def _from_row(row):
    specification = decode(row['specification'])
    return WateringRun(row['round_id'], row['run'], station=specification['station'],
                       order=specification['order'], bed=specification['bed'], limit=specification['limit'],
                       stop_op=row['stop_op'], cutoff_op=row['cutoff_op'],
                       continuation=specification.get('continuation', False))


def create_run(connection, round_id, station, order, run):
    specification = {'station': station, 'order': order['order'], 'bed': order['bed'], 'limit': order['limit']}
    connection.execute('INSERT INTO runs (round_id, run, specification) VALUES (?, ?, ?)',
                       (round_id, run, encode(specification)))
    return read_run(connection, round_id, run)


def create_continuation_run(connection, round_id, station, order, bed, limit, run):
    specification = {'station': station, 'order': order, 'bed': bed, 'limit': limit, 'continuation': True}
    connection.execute('INSERT INTO runs (round_id, run, specification) VALUES (?, ?, ?)',
                       (round_id, run, encode(specification)))
    return read_run(connection, round_id, run)


def read_run(connection, round_id, run):
    row = connection.execute('SELECT * FROM runs WHERE round_id = ? AND run = ?', (round_id, run)).fetchone()
    if row is None:
        raise ApiError(404, 'run_not_found')
    return _from_row(row)


def list_runs(connection, round_id):
    rows = connection.execute('SELECT * FROM runs WHERE round_id = ? ORDER BY run', (round_id,))
    return [_from_row(row) for row in rows]


def list_active_runs(connection, round_id):
    rows = connection.execute('SELECT * FROM runs WHERE round_id = ? AND stop_op IS NULL ORDER BY run', (round_id,))
    return [_from_row(row) for row in rows]


def mark_stopped(connection, run, op):
    connection.execute('UPDATE runs SET stop_op = ? WHERE round_id = ? AND run = ?', (op, run.round_id, run.run))


def mark_cutoff(connection, run, op):
    connection.execute('UPDATE runs SET stop_op = ?, cutoff_op = ? WHERE round_id = ? AND run = ?',
                       (op, op, run.round_id, run.run))
