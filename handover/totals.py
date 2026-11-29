from collections import Counter

from rounds.storage import encode


def tally_shift_water(definition, snapshots):
    actual = sum(event['liters'] for snapshot in snapshots for run in snapshot['runs'] for event in run['events'])
    return {'total': definition['total'], 'dispensed': actual, 'unused': definition['total'] - actual}


def _facts(items):
    return Counter(encode(item) for item in items)


def _snapshot_by_station(snapshots):
    return {snapshot['station']: snapshot for snapshot in snapshots}


def build_switch_record(switches, snapshots):
    opened = [item for item in switches if item['status'] == 'opened']
    if not opened:
        return None
    switch = opened[-1]
    by_station = _snapshot_by_station(snapshots)
    source_snapshot = by_station[switch['source']]
    target_snapshot = by_station[switch['target']]
    source_run = next(run for run in source_snapshot['runs'] if run['run'] == switch['run'])
    target_run = next(run for run in target_snapshot['runs'] if run['run'] == switch['target_run'])
    dispensed = sum(event['liters'] for event in source_run['events'])
    dispensed += sum(event['liters'] for event in target_run['events'])
    return {'op': switch['op'], 'source': switch['source'], 'source_run': switch['run'],
            'target': switch['target'], 'target_run': switch['target_run'], 'bed': switch['bed'],
            'order': switch['order'], 'limit': switch['limit'], 'cutoff': switch['cutoff'],
            'dispensed': dispensed}


def _verify_switch(switch, snapshots):
    if switch is None:
        return True
    by_station = _snapshot_by_station(snapshots)
    if switch['source'] not in by_station or switch['target'] not in by_station:
        return False
    source_snapshot = by_station[switch['source']]
    target_snapshot = by_station[switch['target']]
    source_run = next((run for run in source_snapshot['runs'] if run['run'] == switch['source_run']), None)
    target_run = next((run for run in target_snapshot['runs'] if run['run'] == switch['target_run']), None)
    if source_run is None or target_run is None:
        return False
    cutoff = switch['cutoff']
    source_measured = sum(event['liters'] for event in source_run['events'])
    target_measured = sum(event['liters'] for event in target_run['events'])
    if (source_run['order'] != switch['order'] or source_run['bed'] != switch['bed']
            or source_run['limit'] != switch['limit']):
        return False
    stop = source_run['stop']
    if (stop is None or stop.get('status') != 'cutoff' or stop['dispensed'] != cutoff['dispensed']
            or stop['remaining'] != cutoff['remaining'] or stop['sequence'] != cutoff['sequence']
            or cutoff['dispensed'] != source_measured
            or cutoff['remaining'] != switch['limit'] - source_measured):
        return False
    if [event['sequence'] for event in source_run['events']] != list(range(1, len(source_run['events']) + 1)):
        return False
    if (not target_run['continuation'] or target_run['order'] != switch['order']
            or target_run['bed'] != switch['bed'] or target_run['limit'] != cutoff['remaining']):
        return False
    if target_measured > target_run['limit']:
        return False
    if [event['sequence'] for event in target_run['events']] != list(range(1, len(target_run['events']) + 1)):
        return False
    target_stop = target_run['stop']
    if (target_stop is None or target_stop.get('status') != 'stopped'
            or target_stop['dispensed'] != target_measured
            or target_stop['released'] != target_run['limit'] - target_measured):
        return False
    if switch['dispensed'] != source_measured + target_measured:
        return False
    # The two segments of one original order must never dispense more than the original limit.
    if switch['dispensed'] > switch['limit']:
        return False
    holds = {item['op']: item for item in source_snapshot['switch_holds']}
    if switch['op'] not in holds or holds[switch['op']]['role'] != 'out':
        return False
    target_holds = {item['op']: item for item in target_snapshot['switch_holds']}
    if switch['op'] not in target_holds or target_holds[switch['op']]['role'] != 'in':
        return False
    return True


def verify_shift_totals(definition, snapshots, grants, transfers, totals, switch=None):
    if [snapshot['station'] for snapshot in snapshots] != definition['stations']:
        return False
    if totals['unused'] < 0:
        return False
    if not _verify_switch(switch, snapshots):
        return False
    completed_grants = [grant for grant in grants if grant['status'] == 'complete']
    completed_transfers = [transfer for transfer in transfers if transfer['status'] == 'complete']
    issued = sum(item['liters'] for item in completed_grants)
    if issued > definition['total']:
        return False
    available = 0
    for snapshot in snapshots:
        station = snapshot['station']
        expected_credits = [grant['delivery'] for grant in completed_grants if grant['station'] == station]
        expected_credits.extend(item['delivery'] for item in completed_transfers if item['target'] == station)
        expected_returns = [item['source_receipt'] for item in completed_transfers if item['source'] == station]
        if _facts(snapshot['credits']) != _facts(expected_credits) or _facts(snapshot['returns']) != _facts(expected_returns):
            return False
        consumed = 0
        for run in snapshot['runs']:
            events = run['events']
            measured = sum(event['liters'] for event in events)
            if measured > run['limit']:
                return False
            if [event['sequence'] for event in events] != list(range(1, len(events) + 1)):
                return False
            stopped = run['stop']
            if run.get('continuation'):
                if (stopped is None or stopped.get('status') != 'stopped'
                        or stopped['dispensed'] != measured
                        or stopped['released'] != run['limit'] - measured):
                    return False
            elif stopped is not None and stopped.get('status') == 'cutoff':
                if (stopped['dispensed'] != measured
                        or stopped['remaining'] != run['limit'] - measured):
                    return False
            else:
                if (stopped is None or stopped['status'] != 'stopped' or stopped['dispensed'] != measured
                        or stopped['released'] != run['limit'] - measured):
                    return False
            consumed += measured
        net = sum(item['credit']['liters'] for item in expected_credits) - sum(item['debited'] for item in expected_returns)
        balance = snapshot['allowance']
        switch_in = sum(item['remaining'] for item in snapshot['switch_holds'] if item['role'] == 'in')
        switch_out = sum(item['remaining'] for item in snapshot['switch_holds'] if item['role'] == 'out')
        if switch_in == 0 and switch_out == 0:
            if balance != {'net': net, 'dispensed': consumed, 'committed': 0, 'available': net - consumed}:
                return False
        else:
            expected_balance = {'net': net, 'dispensed': consumed, 'committed': 0,
                                'switch_in': switch_in, 'switch_out': switch_out, 'reserved': switch_in,
                                'available': net - consumed + switch_in - switch_out}
            if balance != expected_balance:
                return False
        if balance['available'] < 0:
            return False
        available += balance['available']
    return totals['dispensed'] + available == issued
