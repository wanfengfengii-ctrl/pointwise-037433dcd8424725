from allocation.receipts import match_original_request, read_original_receipt, store_original_receipt
from outlet.balances import read_allowance, record_return_debit
from rounds.capacity import parse_liters
from rounds.storage import identifier


def read_return_receipt(connection, request):
    op = identifier(request['op'])
    parse_liters(request['liters'])
    original = read_original_receipt(connection, 'return', request['round'], op)
    return match_original_request(original, request)


def return_allowance(connection, request, writable):
    previous = read_return_receipt(connection, request)
    if previous is not None:
        return previous
    writable()
    available = read_allowance(connection, request['round'])['available']
    if available >= request['liters']:
        return record_return_debit(connection, request, available)
    denied = {**request, 'status': 'denied', 'reason': 'insufficient_allowance',
              'debited': 0, 'available': available}
    return store_original_receipt(connection, 'return', request, denied)
