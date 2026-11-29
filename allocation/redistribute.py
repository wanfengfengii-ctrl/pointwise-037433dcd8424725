from allocation.receipts import (TransferReceipt, list_original_receipts, match_original_request,
                                 read_original_receipt, store_original_receipt)
from allocation.reconcile import reconcile_transfer
from rounds.beds import require_station
from rounds.capacity import parse_liters
from rounds.lifecycle import require_open_round
from rounds.rounds import read_round
from rounds.storage import ApiError, identifier, transaction


def lookup_transfer(connection, round_id, op):
    original = read_original_receipt(connection, 'transfer', round_id, op)
    if original is None:
        raise ApiError(404, 'transfer_not_found')
    return original[1]


def list_transfer_outcomes(connection, round_id):
    return list_original_receipts(connection, 'transfer', round_id)


def request_transfer(database, peer, request):
    round_id, op = identifier(request['round']), identifier(request['op'])
    parse_liters(request['liters'])
    with transaction(database) as connection:
        definition = read_round(connection, round_id)
        source = require_station(definition['stations'], request['source'])
        target = require_station(definition['stations'], request['target'])
        if source == target:
            raise ApiError(400, 'same_station')
        original = read_original_receipt(connection, 'transfer', round_id, op)
        current = match_original_request(original, request)
        if current is None:
            require_open_round(connection, round_id)
            pending = TransferReceipt(**request, status='pending_source')
            store_original_receipt(connection, 'transfer', request, pending)
        elif current['status'] in ('complete', 'denied'):
            return current
    return reconcile_transfer(database, peer, request)
