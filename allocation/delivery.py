from allocation.receipts import list_original_receipts, read_original_receipt, store_original_receipt
from rounds.storage import encode, transaction


def credit_instruction(kind, round_id, station, op, liters):
    return {'kind': kind, 'round': round_id, 'station': station, 'op': op, 'liters': liters}


def read_credit_delivery(connection, kind, round_id, op):
    original = read_original_receipt(connection, kind, round_id, op)
    return None if original is None else original[1].get('delivery')


def list_unconfirmed_deliveries(connection, round_id):
    return [receipt for kind in ('grant', 'transfer')
            for receipt in list_original_receipts(connection, kind, round_id)
            if receipt['status'] == 'pending_delivery']


def deliver_credit(database, peer, kind, request):
    round_id, op = request['round'], request['op']
    with transaction(database) as connection:
        _, current = read_original_receipt(connection, kind, round_id, op)
        if current['status'] != 'pending_delivery':
            return current
        credit = current['credit']
    body = {'credit': credit}
    reply = peer(credit['station'], '/_/credit-receipt', body)
    if reply is None:
        reply = peer(credit['station'], '/_/credit', body)
    with transaction(database) as connection:
        _, current = read_original_receipt(connection, kind, round_id, op)
        if read_credit_delivery(connection, kind, round_id, op) is not None:
            return current
        if (reply is None or reply.get('status') != 'applied'
                or encode(reply.get('credit')) != encode(credit)
                or type(reply.get('available')) is not int or reply['available'] < 0):
            return current
        completed = {**current, 'status': 'complete', 'delivery': reply}
        return store_original_receipt(connection, kind, request, completed)
