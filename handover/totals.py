from collections import Counter

from rounds.storage import encode


def tally_shift_water(definition, snapshots):
    actual = sum(event['liters'] for snapshot in snapshots for run in snapshot['runs'] for event in run['events'])
    return {'total': definition['total'], 'dispensed': actual, 'unused': definition['total'] - actual}


def _facts(items):
    return Counter(encode(item) for item in items)


def verify_shift_totals(definition, snapshots, grants, transfers, totals):
    if [snapshot['station'] for snapshot in snapshots] != definition['stations']:
        return False
    if totals['unused'] < 0:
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
            stopped = run['stop']
            measured = sum(event['liters'] for event in events)
            if (stopped is None or stopped['status'] != 'stopped' or stopped['dispensed'] != measured
                    or stopped['released'] != run['limit'] - measured or measured > run['limit']):
                return False
            if [event['sequence'] for event in events] != list(range(1, len(events) + 1)):
                return False
            consumed += measured
        net = sum(item['credit']['liters'] for item in expected_credits) - sum(item['debited'] for item in expected_returns)
        balance = snapshot['allowance']
        if balance != {'net': net, 'dispensed': consumed, 'committed': 0, 'available': net - consumed}:
            return False
        if balance['available'] < 0:
            return False
        available += balance['available']
    return totals['dispensed'] + available == issued
