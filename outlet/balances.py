from allocation.receipts import (list_original_receipts, match_original_request, read_original_receipt,
                                 store_original_receipt)
from outlet.switching import switch_in_total, switch_out_total
from rounds.capacity import parse_liters
from rounds.http import fields
from rounds.storage import ApiError, identifier
from watering.history import summarize_station_runs


def check_credit(credit):
    fields(credit, 'kind round station op liters')
    if credit['kind'] not in ('grant', 'transfer'):
        raise ApiError(400, 'invalid_credit_kind')
    for key in ('round', 'station', 'op'):
        identifier(credit[key])
    parse_liters(credit['liters'], allow_zero=credit['kind'] == 'grant')
    return credit


def _credit_kind(credit):
    return 'credit_' + credit['kind']


def read_credit_receipt(connection, credit):
    original = read_original_receipt(connection, _credit_kind(credit), credit['round'], credit['op'])
    return match_original_request(original, credit)


def list_credits(connection, round_id):
    return [credit for kind in ('credit_grant', 'credit_transfer')
            for credit in list_original_receipts(connection, kind, round_id)]


def list_return_debits(connection, round_id):
    return [item for item in list_original_receipts(connection, 'return', round_id)
            if item['status'] == 'debited']


def read_allowance(connection, round_id):
    credited = sum(item['credit']['liters'] for item in list_credits(connection, round_id))
    returned = sum(item['debited'] for item in list_return_debits(connection, round_id))
    net = credited - returned
    usage = summarize_station_runs(connection, round_id)
    switch_in = switch_in_total(connection, round_id)
    switch_out = switch_out_total(connection, round_id)
    if switch_in == 0 and switch_out == 0:
        return {'net': net, **{key: usage[key] for key in ('dispensed', 'committed')},
                'available': net - usage['dispensed'] - usage['committed']}
    # The continuation run is funded by the switch-in reservation, not by ordinary water, so its
    # outstanding commitment is added back when computing the amount open to ordinary begins.
    reserved = switch_in - usage['continuation_committed']
    available = (net - usage['dispensed'] - usage['committed']
                 + usage['continuation_committed'] + reserved - switch_out)
    return {'net': net, 'dispensed': usage['dispensed'], 'committed': usage['committed'],
            'switch_in': switch_in, 'switch_out': switch_out, 'reserved': reserved,
            'available': available}


def apply_credit(connection, credit, writable):
    previous = read_credit_receipt(connection, credit)
    if previous is not None:
        return previous
    writable()
    available = read_allowance(connection, credit['round'])['available'] + credit['liters']
    result = {'status': 'applied', 'credit': credit, 'available': available}
    return store_original_receipt(connection, _credit_kind(credit), credit, result)


def record_return_debit(connection, request, available):
    liters = request['liters']
    result = {**request, 'status': 'debited', 'debited': liters, 'available': available - liters}
    return store_original_receipt(connection, 'return', request, result)
