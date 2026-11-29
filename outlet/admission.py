from allocation.receipts import match_original_request, read_original_receipt, store_original_receipt
from outlet.balances import read_allowance
from outlet.queue import mark_order_started, read_order
from rounds.storage import identifier
from watering.runs import create_run


def read_begin_receipt(connection, round_id, op):
    return read_original_receipt(connection, 'begin', round_id, op)


def begin_order(connection, request, writable):
    round_id = request['round']
    op, order_id = identifier(request['op']), identifier(request['order'])
    previous = match_original_request(read_begin_receipt(connection, round_id, op), request)
    if previous is not None:
        return previous
    writable()
    order = read_order(connection, round_id, order_id)
    if order['run'] is not None:
        result = {**request, 'status': 'denied', 'reason': 'order_started'}
    else:
        available = read_allowance(connection, round_id)['available']
        if order['limit'] > available:
            result = {**request, 'status': 'denied', 'reason': 'insufficient_allowance', 'available': available}
        else:
            run = create_run(connection, round_id, request['station'], order, op)
            mark_order_started(connection, round_id, order_id, run.run)
            result = {**request, 'status': 'opened', 'run': run.run, 'limit': run.limit,
                      'available': available - run.limit}
    return store_original_receipt(connection, 'begin', request, result)
