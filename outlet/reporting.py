from outlet.balances import list_credits, list_return_debits, read_allowance
from outlet.switching import list_switch_holds
from rounds.storage import ApiError, decode, encode
from watering.history import list_run_events
from watering.runs import list_active_runs, list_runs
from watering.stop import read_stop_receipt

SCHEMA = '''
CREATE TABLE IF NOT EXISTS close_snapshots (
    round_id TEXT PRIMARY KEY,
    generation INTEGER NOT NULL,
    op TEXT NOT NULL,
    snapshot TEXT
);
'''


def _preparation(connection, round_id):
    return connection.execute('SELECT * FROM close_snapshots WHERE round_id = ?', (round_id,)).fetchone()


def require_station_writable(connection, round_id):
    row = _preparation(connection, round_id)
    if row is not None and row['snapshot'] is not None:
        raise ApiError(409, 'round_frozen')


def read_close_snapshot(connection, request):
    row = _preparation(connection, request['round'])
    if (row is not None and row['snapshot'] is not None
            and (row['generation'], row['op']) == (request['attempt'], request['op'])):
        return decode(row['snapshot'])
    return None


def _store(connection, request, snapshot):
    connection.execute('''INSERT INTO close_snapshots VALUES (?, ?, ?, ?)
                          ON CONFLICT(round_id) DO UPDATE SET generation = excluded.generation,
                              op = excluded.op, snapshot = excluded.snapshot''',
                       (request['round'], request['attempt'], request['op'], snapshot))


def prepare_close_snapshot(connection, request):
    original = read_close_snapshot(connection, request)
    if original is not None:
        return original
    round_id = request['round']
    row = _preparation(connection, round_id)
    if row is not None:
        if row['generation'] >= request['attempt']:
            return {**request, 'status': 'not_ready', 'reason': 'obsolete_attempt'}
        if row['snapshot'] is not None:
            return {**request, 'status': 'not_ready', 'reason': 'snapshot_busy'}
    active = list_active_runs(connection, round_id)
    if active:
        return {**request, 'status': 'not_ready', 'reason': 'active_runs', 'runs': [run.run for run in active]}
    runs = []
    for run in list_runs(connection, round_id):
        if run.cutoff_op is not None:
            original = connection.execute('''SELECT result FROM operations
                                           WHERE kind = 'cutoff' AND round_id = ? AND op = ?''',
                                          (round_id, run.cutoff_op)).fetchone()
            stop = None if original is None else decode(original['result'])
        else:
            stop = read_stop_receipt(connection, round_id, run.stop_op)
        runs.append({'run': run.run, 'order': run.order, 'bed': run.bed, 'limit': run.limit,
                     'continuation': run.continuation,
                     'events': list_run_events(connection, round_id, run.run), 'stop': stop})
    snapshot = {**request, 'status': 'ready', 'allowance': read_allowance(connection, round_id),
                'credits': list_credits(connection, round_id), 'returns': list_return_debits(connection, round_id),
                'switch_holds': list_switch_holds(connection, round_id), 'runs': runs}
    _store(connection, request, encode(snapshot))
    return snapshot


def release_close_snapshot(connection, request):
    row = _preparation(connection, request['round'])
    generation = request['attempt']
    if row is None or row['generation'] < generation:
        require_station_writable(connection, request['round'])
        _store(connection, request, None)
    elif row['generation'] == generation:
        if row['op'] != request['op']:
            raise ApiError(409, 'snapshot_owner_conflict')
        _store(connection, request, None)
    return {**request, 'status': 'released'}
