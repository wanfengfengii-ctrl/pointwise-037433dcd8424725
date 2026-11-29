from allocation.receipts import match_original_request, read_original_receipt, store_original_receipt
from rounds.storage import ApiError, decode, encode, identifier
from watering.history import list_run_events, sum_run_dispensed
from watering.runs import create_continuation_run, mark_cutoff, read_run

SCHEMA = '''
CREATE TABLE IF NOT EXISTS switch_holds (
    round_id TEXT NOT NULL,
    op TEXT NOT NULL,
    role TEXT NOT NULL,
    record TEXT NOT NULL,
    PRIMARY KEY (round_id, op)
);
'''


def _store_hold(connection, record):
    connection.execute('INSERT INTO switch_holds VALUES (?, ?, ?, ?)',
                       (record['round'], record['op'], record['role'], encode(record)))


def list_switch_holds(connection, round_id):
    rows = connection.execute('SELECT record FROM switch_holds WHERE round_id = ? ORDER BY op', (round_id,))
    return [decode(row['record']) for row in rows]


def switch_in_total(connection, round_id):
    return sum(item['remaining'] for item in list_switch_holds(connection, round_id) if item['role'] == 'in')


def switch_out_total(connection, round_id):
    return sum(item['remaining'] for item in list_switch_holds(connection, round_id) if item['role'] == 'out')


def _cutoff_receipt(connection, round_id, op):
    return read_original_receipt(connection, 'cutoff', round_id, op)


def _resume_receipt(connection, round_id, op):
    return read_original_receipt(connection, 'resume', round_id, op)


def read_cutoff_receipt(connection, request):
    original = _cutoff_receipt(connection, request['round'], identifier(request['op']))
    return match_original_request(original, request)


def read_resume_receipt(connection, request):
    original = _resume_receipt(connection, request['round'], identifier(request['op']))
    return match_original_request(original, request)


def cutoff_run(connection, request, writable):
    round_id = request['round']
    op, run_id = identifier(request['op']), identifier(request['run'])
    previous = match_original_request(_cutoff_receipt(connection, round_id, op), request)
    if previous is not None:
        return previous
    writable()
    run = read_run(connection, round_id, run_id)
    if run.station != request['station']:
        raise ApiError(400, 'wrong_station')
    events = list_run_events(connection, round_id, run_id)
    dispensed = sum_run_dispensed(events)
    remaining = run.limit - dispensed
    if run.stop_op is not None:
        result = {**request, 'status': 'denied', 'reason': 'run_stopped'}
    elif remaining <= 0:
        result = {**request, 'status': 'denied', 'reason': 'no_remaining'}
    else:
        sequence = events[-1]['sequence'] if events else 0
        result = {**request, 'status': 'cutoff', 'order': run.order, 'bed': run.bed, 'limit': run.limit,
                  'dispensed': dispensed, 'remaining': remaining, 'sequence': sequence}
        mark_cutoff(connection, run, op)
        _store_hold(connection, {'round': round_id, 'op': op, 'role': 'out', 'source_run': run.run,
                                 'order': run.order, 'bed': run.bed, 'limit': run.limit,
                                 'dispensed': dispensed, 'remaining': remaining, 'sequence': sequence})
    return store_original_receipt(connection, 'cutoff', request, result)


def resume_switch(connection, request, writable):
    round_id = request['round']
    op = identifier(request['op'])
    previous = match_original_request(_resume_receipt(connection, round_id, op), request)
    if previous is not None:
        return previous
    writable()
    try:
        run = read_run(connection, round_id, op)
    except ApiError as error:
        if error.code != 'run_not_found':
            raise
        run = None
    if run is not None:
        result = {**request, 'status': 'denied', 'reason': 'run_taken'}
    else:
        created = create_continuation_run(connection, round_id, request['station'], request['order'],
                                          request['bed'], request['limit'], op)
        _store_hold(connection, {'round': round_id, 'op': op, 'role': 'in', 'target_run': op,
                                 'order': request['order'], 'bed': request['bed'], 'limit': request['limit'],
                                 'remaining': request['limit']})
        result = {**request, 'status': 'opened', 'run': created.run, 'order': created.order,
                  'bed': created.bed, 'limit': created.limit}
    return store_original_receipt(connection, 'resume', request, result)
