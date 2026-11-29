from allocation.delivery import credit_instruction, deliver_credit
from allocation.receipts import (GrantReceipt, list_original_receipts, match_original_request,
                                 read_original_receipt, store_original_receipt)
from rounds.beds import require_station
from rounds.capacity import parse_liters, remaining_grant_budget
from rounds.lifecycle import require_open_round
from rounds.rounds import read_round
from rounds.storage import identifier, transaction


def read_grant(connection, round_id, op):
    original = read_original_receipt(connection, 'grant', round_id, op)
    return None if original is None else original[1]


def summarize_initial_grants(connection, round_id):
    return list_original_receipts(connection, 'grant', round_id)


def issue_grant(database, peer, request):
    round_id = identifier(request['round'])
    op = identifier(request['op'])
    liters = parse_liters(request['liters'], allow_zero=True)
    with transaction(database) as connection:
        definition = read_round(connection, round_id)
        station = require_station(definition['stations'], request['station'])
        previous = read_grant(connection, round_id, op)
        if previous is not None:
            current = match_original_request(read_original_receipt(connection, 'grant', round_id, op), request)
            if current['status'] != 'pending_delivery':
                return current
        else:
            require_open_round(connection, round_id)
            grants = summarize_initial_grants(connection, round_id)
            if liters > remaining_grant_budget(definition['total'], grants):
                denied = GrantReceipt(**request, status='denied', reason='insufficient_budget')
                return store_original_receipt(connection, 'grant', request, denied)
            credit = credit_instruction('grant', round_id, station, op, liters)
            pending = GrantReceipt(**request, status='pending_delivery', credit=credit)
            store_original_receipt(connection, 'grant', request, pending)
    return deliver_credit(database, peer, 'grant', request)
