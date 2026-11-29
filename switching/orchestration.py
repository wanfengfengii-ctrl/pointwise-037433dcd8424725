from rounds.storage import transaction
from switching.state import mark_attempt, read_switch, register_resume, register_switch, write_switch


def _cutoff_request(record):
    return {'round': record['round'], 'station': record['source'], 'target': record['target'],
            'op': record['op'], 'run': record['run']}


def _resume_request(record):
    return {'round': record['round'], 'station': record['target'], 'source': record['source'],
            'op': record['op'], 'order': record['order'], 'bed': record['bed'],
            'limit': record['cutoff']['remaining']}


def _apply_cutoff_reply(database, request, reply):
    round_id, op = request['round'], request['op']
    with transaction(database) as connection:
        _, record = read_switch(connection, round_id, op)
        if record['status'] != 'pending':
            return record
        if reply is None:
            return record
        if reply.get('status') == 'denied':
            record = {**record, 'status': 'denied', 'reason': reply.get('reason', 'cutoff_refused')}
        elif reply.get('status') != 'cutoff':
            return record
        else:
            cutoff = {'dispensed': reply['dispensed'], 'remaining': reply['remaining'],
                      'sequence': reply['sequence']}
            record = {**record, 'status': 'ready', 'order': reply['order'], 'bed': reply['bed'],
                      'limit': reply['limit'], 'cutoff': cutoff}
        write_switch(connection, request, record)
        return record


def _cutoff_round_trip(database, peer, strict_peer, request, record, probe):
    if probe:
        reply = peer(request['source'], '/_/cutoff-receipt', _cutoff_request(record))
        if reply is None:
            reply = strict_peer(request['source'], '/_/cutoff', _cutoff_request(record))
    else:
        reply = strict_peer(request['source'], '/_/cutoff', _cutoff_request(record))
    return _apply_cutoff_reply(database, request, reply)


def request_switch(database, peer, strict_peer, request):
    with transaction(database) as connection:
        record, _ = register_switch(connection, request)
        attempts = mark_attempt(connection, 'switch', request['round'], request['op'])
    if record['status'] != 'pending':
        return record
    return _cutoff_round_trip(database, peer, strict_peer, request, record, probe=attempts > 1)


def _apply_resume_reply(database, saved_request, reply):
    round_id, op = saved_request['round'], saved_request['op']
    with transaction(database) as connection:
        _, record = read_switch(connection, round_id, op)
        if record['status'] == 'opened' or reply is None or reply.get('status') != 'opened':
            return record
        if (reply.get('run') != op or reply.get('order') != record['order']
                or reply.get('bed') != record['bed']
                or reply.get('limit') != record['cutoff']['remaining']):
            return record
        record = {**record, 'status': 'opened', 'target_run': reply['run']}
        write_switch(connection, saved_request, record)
        return record


def _resume_round_trip(database, peer, strict_peer, saved_request, record, probe):
    request_body = _resume_request(record)
    if probe:
        reply = peer(record['target'], '/_/resume-receipt', request_body)
        if reply is None:
            reply = strict_peer(record['target'], '/_/resume', request_body)
    else:
        reply = strict_peer(record['target'], '/_/resume', request_body)
    return _apply_resume_reply(database, saved_request, reply)


def request_resume(database, peer, strict_peer, request):
    with transaction(database) as connection:
        saved_request, record = register_resume(connection, request)
        mark_attempt(connection, 'resume', request['round'], request['op'])
    if record['status'] in ('opened', 'denied'):
        return record
    if record['status'] == 'pending':
        # The cutoff station call is idempotent: probe for its receipt first, then drive it directly.
        record = _cutoff_round_trip(database, peer, strict_peer, saved_request, record, probe=True)
        if record['status'] != 'ready':
            return record
    # The target station call is idempotent too; breakpoints arm the main (non-receipt) route.
    return _resume_round_trip(database, peer, strict_peer, saved_request, record, probe=True)


def switch_response(record):
    base = {'round': record['round'], 'op': record['op'], 'status': record['status']}
    if record['status'] == 'ready':
        base.update(source=record['source'], source_run=record['run'], target=record['target'],
                    bed=record['bed'], limit=record['limit'], cutoff=record['cutoff'])
    elif record['status'] == 'denied' and 'reason' in record:
        base['reason'] = record['reason']
    return base


def resume_response(record):
    base = {'round': record['round'], 'op': record['op'], 'status': record['status']}
    if record['status'] == 'opened':
        base.update(station=record['target'], run=record['target_run'], bed=record['bed'],
                    limit=record['cutoff']['remaining'], source=record['source'],
                    source_run=record['run'])
    elif record['status'] == 'ready' or record['status'] == 'pending':
        # Cutoff confirmed (or still being confirmed) but the target opening is not yet verified.
        base['status'] = 'pending'
    elif record['status'] == 'denied' and 'reason' in record:
        base['reason'] = record['reason']
    return base
