from allocation.delivery import credit_instruction, deliver_credit
from allocation.receipts import read_original_receipt, store_original_receipt
from rounds.storage import encode, transaction


def verify_return_receipt(request, reply):
    if reply is None:
        return None
    identity = {key: reply.get(key) for key in request}
    if encode(identity) != encode(request) or type(reply.get('debited')) is not int:
        return None
    if reply.get('status') == 'debited' and reply['debited'] == request['liters']:
        return 'debited'
    if (reply.get('status') == 'denied' and reply['debited'] == 0
            and reply.get('reason') == 'insufficient_allowance'):
        return 'denied'
    return None


def reconcile_transfer(database, peer, request):
    round_id, op = request['round'], request['op']
    with transaction(database) as connection:
        _, current = read_original_receipt(connection, 'transfer', round_id, op)
    if current['status'] == 'pending_source':
        source = request['source']
        reply = peer(source, '/_/return-receipt', request)
        if reply is None:
            reply = peer(source, '/_/return', request)
        verdict = verify_return_receipt(request, reply)
        with transaction(database) as connection:
            _, current = read_original_receipt(connection, 'transfer', round_id, op)
            if current['status'] == 'pending_source' and verdict is not None:
                current = {**current, 'source_receipt': reply}
                if verdict == 'denied':
                    current.update(status='denied', reason=reply['reason'])
                else:
                    credit = credit_instruction('transfer', round_id, request['target'], op, reply['debited'])
                    current.update(status='pending_delivery', credit=credit)
                store_original_receipt(connection, 'transfer', request, current)
    if current['status'] == 'pending_delivery':
        return deliver_credit(database, peer, 'transfer', request)
    return current
