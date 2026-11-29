from rounds.storage import ApiError, decode, encode, identifier
from rounds.beds import require_station
from rounds.lifecycle import require_open_round
from rounds.rounds import read_round

SCHEMA = '''
CREATE TABLE IF NOT EXISTS switch_runs (
    round_id TEXT NOT NULL,
    op TEXT NOT NULL,
    request TEXT NOT NULL,
    record TEXT NOT NULL,
    PRIMARY KEY (round_id, op)
);
CREATE TABLE IF NOT EXISTS switch_attempts (
    kind TEXT NOT NULL,
    round_id TEXT NOT NULL,
    op TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    PRIMARY KEY (kind, round_id, op)
);
'''

TERMINAL_STATUSES = ('ready', 'denied', 'opened')


def mark_attempt(connection, kind, round_id, op):
    connection.execute('''INSERT INTO switch_attempts VALUES (?, ?, ?, 1)
                          ON CONFLICT(kind, round_id, op)
                          DO UPDATE SET attempts = switch_attempts.attempts + 1''',
                       (kind, round_id, op))
    row = connection.execute('SELECT attempts FROM switch_attempts WHERE kind = ? AND round_id = ? AND op = ?',
                             (kind, round_id, op)).fetchone()
    return row['attempts']


def read_switch(connection, round_id, op):
    row = connection.execute('SELECT request, record FROM switch_runs WHERE round_id = ? AND op = ?',
                             (round_id, op)).fetchone()
    if row is None:
        return None
    return decode(row['request']), decode(row['record'])


def write_switch(connection, request, record):
    connection.execute('''INSERT INTO switch_runs VALUES (?, ?, ?, ?)
                          ON CONFLICT(round_id, op) DO UPDATE SET record = excluded.record''',
                       (request['round'], request['op'], encode(request), encode(record)))


def list_switches(connection, round_id):
    rows = connection.execute('SELECT record FROM switch_runs WHERE round_id = ? ORDER BY op', (round_id,))
    return [decode(row['record']) for row in rows]


def match_request(original, request):
    if original is None:
        return None
    saved_request, record = original
    if encode(saved_request) != encode(request):
        raise ApiError(409, 'original_request_conflict')
    return record


def find_blocking_switch(connection, round_id):
    for record in list_switches(connection, round_id):
        if record['status'] not in TERMINAL_STATUSES:
            return record
        if record['status'] == 'ready':
            return record
    return None


def register_switch(connection, request):
    round_id, op = identifier(request['round']), identifier(request['op'])
    identifier(request['run'])
    original = read_switch(connection, round_id, op)
    if original is not None:
        return match_request(original, request), False
    definition = read_round(connection, round_id)
    source = require_station(definition['stations'], request['source'])
    target = require_station(definition['stations'], request['target'])
    if source == target:
        raise ApiError(400, 'same_station')
    require_open_round(connection, round_id)
    blocking = find_blocking_switch(connection, round_id)
    if blocking is not None:
        return {**request, 'status': 'denied', 'reason': 'switch_in_progress'}, False
    record = {**request, 'status': 'pending'}
    write_switch(connection, request, record)
    return record, True


def register_resume(connection, request):
    round_id, op = identifier(request['round']), identifier(request['op'])
    original = read_switch(connection, round_id, op)
    if original is None:
        raise ApiError(404, 'switch_not_found')
    saved_request, record = original
    resume_request = {'round': round_id, 'op': op}
    if encode(request) != encode(resume_request):
        raise ApiError(409, 'original_request_conflict')
    return saved_request, record
