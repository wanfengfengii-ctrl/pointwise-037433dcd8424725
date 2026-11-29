from allocation.receipts import match_original_request, store_original_receipt
from rounds.capacity import parse_liters
from rounds.storage import identifier
from watering.history import (append_dispense_event, list_run_events, read_meter_operation,
                              sum_run_dispensed)
from watering.runs import read_run


def meter_run(connection, request, writable):
    round_id = request['round']
    op, run_id = identifier(request['op']), identifier(request['run'])
    liters = parse_liters(request['liters'])
    previous = match_original_request(read_meter_operation(connection, round_id, op), request)
    if previous is not None:
        return previous
    writable()
    run = read_run(connection, round_id, run_id)
    events = list_run_events(connection, round_id, run_id)
    cumulative = sum_run_dispensed(events) + liters
    if run.stop_op is not None:
        result = {**request, 'status': 'denied', 'reason': 'run_stopped'}
    elif cumulative > run.limit:
        result = {**request, 'status': 'denied', 'reason': 'run_limit'}
    else:
        result = {**request, 'status': 'dispensed', 'sequence': len(events) + 1,
                  'cumulative': cumulative, 'remaining': run.limit - cumulative}
        append_dispense_event(connection, result)
    return store_original_receipt(connection, 'meter', request, result)
