import argparse
import json
import secrets
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Event

from outlet.service import OutletService, serve_outlet
from rounds.http import post_json, running
from rounds.service import DutyService, serve_duty


@contextmanager
def cluster(directory, hook=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(24)
    with ExitStack() as stack:
        stations = {}
        for station in ('A', 'B'):
            service = OutletService(directory / f'{station}.sqlite', station)
            server = serve_outlet(service, token, hook=hook)
            stations[station] = stack.enter_context(running(server))
        duty = DutyService(directory / 'duty.sqlite', stations, token)
        yield {'duty': stack.enter_context(running(serve_duty(duty))), **stations}


def initialize(endpoint):
    sample = json.loads(Path(__file__).with_name('sample.json').read_text(encoding='utf-8'))
    opened = post_json(endpoint, '/open', sample['open'])
    if opened['status'] != 'opened':
        raise RuntimeError(f'station registration is incomplete: {opened}')
    grants = [post_json(endpoint, '/grant', request) for request in sample['grants']]
    if any(grant['status'] != 'complete' for grant in grants):
        raise RuntimeError(f'initial grant delivery is incomplete: {grants}')
    return opened, grants


def demonstrate(addresses):
    def call(owner, route, **body):
        if owner != 'duty':
            body['station'] = owner
        return post_json(addresses[owner], route, {'round': 'R', **body})

    call('A', '/queue', order='EA', bed='east', limit=4)
    run_a = call('A', '/begin', order='EA', op='RA')['run']
    call('A', '/meter', run=run_a, op='Z1', liters=1)
    last = call('A', '/meter', run=run_a, op='A2', liters=2)
    stop = call('A', '/stop', run=run_a, op='SA')
    move = call('duty', '/transfer', source='A', target='B', op='M4', liters=4)
    call('B', '/queue', order='WB', bed='west', limit=2)
    run_b = call('B', '/begin', order='WB', op='RB')['run']
    call('B', '/meter', run=run_b, op='B1', liters=2)
    call('B', '/stop', run=run_b, op='SB')
    record = call('duty', '/closeout', op='H')
    reissued = call('duty', '/archive', op='H')
    expected = {'dispensed': 5, 'unused': 5, 'alpha_order': ['Z1', 'A2'], 'debit': 4, 'beta_available': 5}
    actual = {'dispensed': record['dispensed'], 'unused': record['unused'],
              'alpha_order': [event['op'] for event in record['stations'][0]['runs'][0]['events']],
              'debit': record['transfers'][0]['source_receipt']['debited'],
              'beta_available': record['stations'][1]['allowance']['available']}
    downstream = {'same_record': reissued == record, 'alpha_remaining_after_meter': last['remaining'],
                  'alpha_released': stop['released'], 'beta_delivery': move['delivery']['credit']['liters']}
    expected_downstream = {'same_record': True, 'alpha_remaining_after_meter': 1,
                           'alpha_released': 1, 'beta_delivery': 4}
    assert actual == expected, actual
    assert downstream == expected_downstream, downstream
    print(json.dumps(record, ensure_ascii=False, indent=2))
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v8.archive_original_order',
        'input': {'total': 10, 'grants': [7, 3], 'alpha_limit': 4,
                  'alpha_meter': [['Z1', 1], ['A2', 2]], 'transfer': 4, 'beta_meter': 2},
        'expected': expected, 'actual': actual, 'downstream_expected': expected_downstream,
        'downstream_actual': downstream,
        'code_paths': ['watering/history.py', 'watering/stop.py', 'outlet/reporting.py',
                       'handover/totals.py', 'handover/closeout.py', 'handover/archive.py'],
        'oracle': 'Hand calculation: 1 + 2 + 2 liters out, 10 - 5 unused, and 3 + 4 - 2 available at B.'
    }, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--serve', action='store_true')
    options = parser.parse_args()
    with ExitStack() as stack:
        directory = options.directory
        if directory is None:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix='greenhouse-'))
        addresses = stack.enter_context(cluster(directory))
        initialize(addresses['duty'])
        if options.serve:
            print(json.dumps(addresses, sort_keys=True), flush=True)
            try:
                Event().wait()
            except KeyboardInterrupt:
                return
        else:
            demonstrate(addresses)


if __name__ == '__main__':
    main()
