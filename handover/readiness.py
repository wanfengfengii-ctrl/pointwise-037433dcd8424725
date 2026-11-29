from allocation.delivery import list_unconfirmed_deliveries
from allocation.grants import summarize_initial_grants
from allocation.redistribute import list_transfer_outcomes
from switching.state import list_switches


def check_close_readiness(connection, round_id):
    grants = summarize_initial_grants(connection, round_id)
    transfers = list_transfer_outcomes(connection, round_id)
    if any(transfer['status'] == 'pending_source' for transfer in transfers):
        return 'pending_transfer', grants, transfers
    if list_unconfirmed_deliveries(connection, round_id):
        return 'pending_delivery', grants, transfers
    for switch in list_switches(connection, round_id):
        if switch['status'] == 'pending':
            return 'pending_switch', grants, transfers
        if switch['status'] == 'ready':
            return 'switch_not_resumed', grants, transfers
    return None, grants, transfers


def _station_request(round_id, station, op, attempt):
    return {'round': round_id, 'station': station, 'op': op, 'attempt': attempt}


def _matches(request, reply):
    return reply is not None and all(reply.get(key) == value for key, value in request.items())


def collect_station_snapshots(peer, definition, op, attempt):
    snapshots = []
    reason = None
    unknown = False
    for station in definition['stations']:
        request = _station_request(definition['round'], station, op, attempt)
        reply = peer(station, '/_/read-close', request)
        if reply is None:
            reply = peer(station, '/_/prepare-close', request)
        if not _matches(request, reply):
            unknown = True
        elif reply.get('status') == 'ready':
            snapshots.append(reply)
        elif reply.get('status') == 'not_ready':
            reason = reply['reason']
        else:
            unknown = True
    return reason, unknown, snapshots


def release_station_snapshots(peer, definition, op, attempt):
    confirmed = True
    for station in definition['stations']:
        request = _station_request(definition['round'], station, op, attempt)
        reply = peer(station, '/_/release-close', request)
        if not _matches(request, reply) or reply.get('status') != 'released':
            confirmed = False
    return confirmed
