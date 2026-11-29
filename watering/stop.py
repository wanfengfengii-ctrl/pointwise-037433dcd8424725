from allocation.receipts import match_original_request, read_original_receipt, store_original_receipt
from rounds.storage import identifier
from watering.history import list_run_events, sum_run_dispensed
from watering.runs import mark_stopped, read_run


def read_stop_receipt(connection, round_id, op):
    original = read_original_receipt(connection, 'stop', round_id, op)
    return None if original is None else original[1]


def stop_run(connection, request, writable):
    round_id = request['round']
    op, run_id = identifier(request['op']), identifier(request['run'])
    previous = match_original_request(read_original_receipt(connection, 'stop', round_id, op), request)
    if previous is not None:
        return previous
    writable()
    run = read_run(connection, round_id, run_id)
    if run.stop_op is not None:
        result = {**request, 'status': 'denied', 'reason': 'run_stopped'}
    else:
        spent = sum_run_dispensed(list_run_events(connection, round_id, run_id))
        result = {**request, 'status': 'stopped', 'dispensed': spent, 'released': run.limit - spent}
        mark_stopped(connection, run, op)
    return store_original_receipt(connection, 'stop', request, result)
