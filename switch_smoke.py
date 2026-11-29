"""End-to-end smoke walk for /switch-run and /resume-run (kept outside the test suite)."""
import json
from tempfile import TemporaryDirectory

from demo import cluster
from rounds.http import post_json
from rounds.storage import ApiError


def main():
    with TemporaryDirectory() as directory, cluster(directory) as addresses:
        def call(owner, path, round_id, **fields):
            if owner != 'duty':
                fields['station'] = owner
            return post_json(addresses[owner], path, {'round': round_id, **fields})

        # Round R: total 4, all granted to A.
        call('duty', '/open', 'R', total=4, stations=['A', 'B'], beds=['east', 'west'])
        granted = call('duty', '/grant', 'R', station='A', op='GA', liters=4)
        assert granted['status'] == 'complete'
        # East order EA at A (limit 4), plus west queued orders on both stations (limit 2).
        call('A', '/queue', 'R', order='EA', bed='east', limit=4)
        call('A', '/queue', 'R', order='WA', bed='west', limit=2)
        call('B', '/queue', 'R', order='WB', bed='west', limit=2)
        opened = call('A', '/begin', 'R', order='EA', op='RA')
        assert opened['status'] == 'opened'
        call('A', '/meter', 'R', run='RA', op='M1', liters=2)

        switch = call('duty', '/switch-run', 'R', op='SW', source='A', run='RA', target='B')
        print('switch:', json.dumps(switch, ensure_ascii=False))
        assert switch['status'] == 'ready'
        assert switch['cutoff'] == {'dispensed': 2, 'remaining': 2, 'sequence': 1}
        assert (switch['bed'], switch['limit']) == ('east', 4)

        # Source segment is closed: no further meters, west order cannot open, transfer blocked.
        denied_meter = call('A', '/meter', 'R', run='RA', op='M2', liters=1)
        assert denied_meter['reason'] == 'run_stopped', denied_meter
        replay_m1 = call('A', '/meter', 'R', run='RA', op='M1', liters=2)
        assert replay_m1['status'] == 'dispensed' and replay_m1['sequence'] == 1
        west = call('A', '/begin', 'R', order='WA', op='A9')
        assert west['status'] == 'denied' and west['reason'] == 'insufficient_allowance', west
        transfer = call('duty', '/transfer', 'R', source='A', target='B', op='T1', liters=2)
        assert transfer['status'] == 'denied', transfer

        # B's ordinary west order cannot consume the reserved remainder either.
        b_west = call('B', '/begin', 'R', order='WB', op='B9')
        assert b_west['status'] == 'denied' and b_west['reason'] == 'insufficient_allowance', b_west

        # Replay the identical switch request: same ready receipt.
        replay = call('duty', '/switch-run', 'R', op='SW', source='A', run='RA', target='B')
        assert replay == switch
        # Same op, changed params -> 409.
        try:
            call('duty', '/switch-run', 'R', op='SW', source='A', run='OTHER', target='B')
            raise AssertionError('expected 409')
        except ApiError as error:
            assert (error.status, error.code) == (409, 'original_request_conflict')

        # One switch opportunity per round: another op cannot cut while this one is outstanding.
        second = call('duty', '/switch-run', 'R', op='SW2', source='A', run='RA', target='B')
        assert second['status'] == 'denied' and second['reason'] == 'switch_in_progress', second

        # Unknown resume op -> 404.
        try:
            call('duty', '/resume-run', 'R', op='NOPE')
            raise AssertionError('expected 404')
        except ApiError as error:
            assert (error.status, error.code) == (404, 'switch_not_found')

        # Resume: B opens one continuation order for the same bed, limit = cutoff remaining.
        resume = call('duty', '/resume-run', 'R', op='SW')
        print('resume:', json.dumps(resume, ensure_ascii=False))
        assert resume['status'] == 'opened'
        assert (resume['station'], resume['run'], resume['bed'], resume['limit']) == ('B', 'SW', 'east', 2)
        assert (resume['source'], resume['source_run']) == ('A', 'RA')
        replay_resume = call('duty', '/resume-run', 'R', op='SW')
        assert replay_resume == resume

        # Continuation meters through the original /meter entry; still no ordinary opening at B.
        b_west_again = call('B', '/begin', 'R', order='WB', op='B9')
        assert b_west_again['reason'] == 'insufficient_allowance'
        meter_b = call('B', '/meter', 'R', run='SW', op='BM1', liters=1)
        assert (meter_b['cumulative'], meter_b['remaining']) == (1, 1)

        # Close blocked until the continuation stops.
        not_ready = call('duty', '/closeout', 'R', op='H')
        assert not_ready['status'] == 'not_ready', not_ready
        stopped = call('B', '/stop', 'R', run='SW', op='BS')
        assert (stopped['dispensed'], stopped['released']) == (1, 1), stopped
        # After stop, the unused reserved liter becomes ordinary available at B.
        assert call('B', '/allowance', 'R')['available'] == 1
        record = call('duty', '/closeout', 'R', op='H')
        print('record:', json.dumps(record, ensure_ascii=False, indent=2))
        assert record['status'] == 'sealed'
        assert (record['dispensed'], record['unused']) == (3, 1)
        switch_record = record['switch']
        assert switch_record['op'] == 'SW'
        assert (switch_record['source'], switch_record['source_run'], switch_record['target'],
                switch_record['target_run']) == ('A', 'RA', 'B', 'SW')
        assert switch_record['cutoff'] == {'dispensed': 2, 'remaining': 2, 'sequence': 1}
        assert switch_record['dispensed'] == 3
        # Archive replay with the same closeout op.
        assert call('duty', '/archive', 'R', op='H') == record
        print('SMOKE OK')


if __name__ == '__main__':
    main()
