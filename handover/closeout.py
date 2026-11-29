from handover.archive import read_shift_record, store_shift_record
from handover.readiness import check_close_readiness, collect_station_snapshots, release_station_snapshots
from handover.totals import build_switch_record, tally_shift_water, verify_shift_totals
from rounds.lifecycle import mark_round_release, prepare_round_close, release_round_close, seal_round
from rounds.rounds import read_round
from rounds.storage import identifier, transaction
from switching.state import list_switches


def build_shift_record(definition, op, snapshots, grants, transfers, totals, switch):
    stations = [{'station': snapshot['station'], 'allowance': snapshot['allowance'],
                 'runs': snapshot['runs'], 'credits': snapshot['credits'], 'returns': snapshot['returns']}
                for snapshot in snapshots]
    record = {'status': 'sealed', 'round': definition['round'], 'op': op, **totals,
              'stations': stations, 'grants': grants, 'transfers': transfers}
    if switch is not None:
        record['switch'] = switch
    return record


def _not_ready(round_id, op, reason):
    return {'status': 'not_ready', 'round': round_id, 'op': op, 'reason': reason}


def _finish_release(database, peer, definition, op, attempt, reason):
    round_id = definition['round']
    if not release_station_snapshots(peer, definition, op, attempt):
        return _not_ready(round_id, op, 'release_unconfirmed')
    with transaction(database) as connection:
        release_round_close(connection, round_id, op, attempt)
    return _not_ready(round_id, op, reason)


def close_shift(database, peer, round_id, op):
    identifier(round_id)
    identifier(op)
    with transaction(database) as connection:
        original = read_shift_record(connection, round_id, op, required=False)
        if original is not None:
            return original
        definition = read_round(connection, round_id)
        reason, grants, transfers = check_close_readiness(connection, round_id)
        if reason is not None:
            return _not_ready(round_id, op, reason)
        switches = list_switches(connection, round_id)
        attempt, release_reason = prepare_round_close(connection, round_id, op)
    if release_reason is not None:
        return _finish_release(database, peer, definition, op, attempt, release_reason)
    reason, unknown, snapshots = collect_station_snapshots(peer, definition, op, attempt)
    if reason is None and unknown:
        return _not_ready(round_id, op, 'station_unconfirmed')
    if reason is None:
        totals = tally_shift_water(definition, snapshots)
        switch = build_switch_record(switches, snapshots)
        if verify_shift_totals(definition, snapshots, grants, transfers, totals, switch):
            record = build_shift_record(definition, op, snapshots, grants, transfers, totals, switch)
            with transaction(database) as connection:
                if seal_round(connection, round_id, op, attempt):
                    store_shift_record(connection, record)
                    return record
                original = read_shift_record(connection, round_id, op, required=False)
                if original is not None:
                    return original
            return _not_ready(round_id, op, 'attempt_superseded')
        reason = 'evidence_mismatch'
    with transaction(database) as connection:
        original = read_shift_record(connection, round_id, op, required=False)
        if original is not None:
            return original
        release_reason = mark_round_release(connection, round_id, op, attempt, reason)
    if release_reason is None:
        return _not_ready(round_id, op, 'attempt_superseded')
    return _finish_release(database, peer, definition, op, attempt, release_reason)
