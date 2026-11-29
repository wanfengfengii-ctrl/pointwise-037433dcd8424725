from concurrent.futures import ThreadPoolExecutor

from tests.support import Harness


class SwitchTests(Harness):
    def setUp(self):
        super().setUp()
        self.open(total=4)
        self.assertEqual(self.grant('A', 4, op='GA')['status'], 'complete')
        # East order EA on A with limit 4; west queued orders on both stations, limit 2 each.
        self.queue('A', 'EA', 4, bed='east')
        self.queue('A', 'WA', 2, bed='west')
        self.queue('B', 'WB', 2, bed='west')
        self.assertEqual(self.begin('A', 'EA', 'RA')['status'], 'opened')
        self.assertEqual(self.meter('A', 'RA', 'M1', 2)['cumulative'], 2)

    def switch(self, op='SW', **body):
        body.setdefault('source', 'A')
        body.setdefault('run', 'RA')
        body.setdefault('target', 'B')
        return self.call('duty', '/switch-run', op=op, **body)

    def resume(self, op='SW'):
        return self.call('duty', '/resume-run', op=op)

    def test_ready_cutoff_and_reservation_windows(self):
        ready = self.switch()
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['cutoff'], {'dispensed': 2, 'remaining': 2, 'sequence': 1})
        self.assertEqual((ready['bed'], ready['limit'], ready['source_run']), ('east', 4, 'RA'))
        # Replay returns the same ready receipt.
        self.assertEqual(self.switch(), ready)
        # Source segment is closed: meters are rejected but the original receipt is replayable.
        self.assertEqual(self.meter('A', 'RA', 'M2', 1)['reason'], 'run_stopped')
        self.assertEqual(self.meter('A', 'RA', 'M1', 2)['status'], 'dispensed')
        # Neither station can spend the reserved remainder on ordinary work.
        self.assertEqual(self.begin('A', 'WA', 'A9')['reason'], 'insufficient_allowance')
        self.assertEqual(self.begin('B', 'WB', 'B9')['reason'], 'insufficient_allowance')
        self.assertEqual(self.call('duty', '/transfer', source='A', target='B', op='T', liters=2)['status'],
                         'denied')

        opened = self.resume()
        self.assertEqual(opened['status'], 'opened')
        self.assertEqual((opened['station'], opened['run'], opened['bed'], opened['limit']),
                         ('B', 'SW', 'east', 2))
        self.assertEqual((opened['source'], opened['source_run']), ('A', 'RA'))
        self.assertEqual(self.resume(), opened)
        # Still no ordinary opening while the continuation is active.
        self.assertEqual(self.begin('B', 'WB', 'B9')['reason'], 'insufficient_allowance')
        meter = self.meter('B', 'SW', 'BM1', 1)
        self.assertEqual((meter['cumulative'], meter['remaining']), (1, 1))
        self.assertEqual(self.close()['reason'], 'active_runs')
        stopped = self.stop('B', 'SW', 'BS')
        self.assertEqual((stopped['dispensed'], stopped['released']), (1, 1))
        # After the continuation stops, the unused reserved liter become ordinary availability at B.
        self.assertEqual(self.available('B'), 1)
        record = self.close()
        self.assertEqual((record['dispensed'], record['unused']), (3, 1))
        switch_record = record['switch']
        self.assertEqual((switch_record['source'], switch_record['source_run'], switch_record['target'],
                          switch_record['target_run'], switch_record['bed']), ('A', 'RA', 'B', 'SW', 'east'))
        self.assertEqual(switch_record['cutoff'], {'dispensed': 2, 'remaining': 2, 'sequence': 1})
        self.assertEqual(switch_record['dispensed'], 3)
        self.assertEqual(self.call('duty', '/archive', op='H'), record)

    def test_cutoff_reply_lost_then_reopen_replays(self):
        gate = self.arm('/_/cutoff', 'after', station='A')
        pending = self.switch()
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(pending['status'], 'pending')
        # The cutoff already landed on A: the west order and new meters are blocked.
        self.assertEqual(self.begin('A', 'WA', 'A9')['reason'], 'insufficient_allowance')
        self.assertEqual(self.meter('A', 'RA', 'M2', 1)['reason'], 'run_stopped')
        self.assertEqual(self.meter('A', 'RA', 'M1', 2)['sequence'], 1)
        self.assertEqual(self.close()['reason'], 'pending_switch')
        self.restart()
        ready = self.switch()
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['cutoff'], {'dispensed': 2, 'remaining': 2, 'sequence': 1})
        # Ordinary transfer and B's west opening still cannot touch the reserved two liters.
        self.assertEqual(self.call('duty', '/transfer', source='A', target='B', op='T', liters=2)['status'],
                         'denied')
        self.assertEqual(self.begin('B', 'WB', 'B9')['reason'], 'insufficient_allowance')
        opened = self.resume()
        self.assertEqual((opened['status'], opened['run'], opened['limit']), ('opened', 'SW', 2))
        self.stop('B', 'SW', 'BS')
        record = self.close()
        self.assertEqual((record['dispensed'], record['unused']), (2, 2))
        self.restart()
        self.assertEqual(self.call('duty', '/archive', op='H'), record)
        self.assertEqual(self.resume(), opened)
        self.assertEqual(self.switch()['status'], 'opened')

    def test_resume_reply_lost_then_reopen_replays(self):
        self.assertEqual(self.switch()['status'], 'ready')
        gate = self.arm('/_/resume', 'after', station='B')
        pending = self.resume()
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(pending['status'], 'pending')
        self.restart()
        opened = self.resume()
        self.assertEqual(opened['status'], 'opened')
        # Only one continuation order exists on B, for the original east bed.
        self.assertEqual((opened['run'], opened['bed'], opened['limit']), ('SW', 'east', 2))
        self.assertEqual(self.resume(), opened)
        self.assertEqual(self.meter('B', 'SW', 'BM1', 1)['cumulative'], 1)
        self.assertEqual(self.close()['reason'], 'active_runs')
        self.assertEqual(self.stop('B', 'SW', 'BS')['released'], 1)
        record = self.close()
        self.assertEqual((record['dispensed'], record['unused']), (3, 1))
        self.assertEqual(record['switch']['dispensed'], 3)

    def test_same_op_changed_params_conflicts(self):
        ready = self.switch()
        self.assert_error(409, 'original_request_conflict', self.switch, run='OTHER')
        self.assert_error(409, 'original_request_conflict', self.switch, target='A')
        self.assertEqual(self.switch(), ready)
        self.assert_error(404, 'switch_not_found', self.resume, 'UNKNOWN')

    def test_one_switch_opportunity_per_round(self):
        # A second switch op is refused while the first is still outstanding (ready, not yet resumed).
        self.assertEqual(self.switch()['status'], 'ready')
        second = self.switch(op='SW2')
        self.assertEqual((second['status'], second['reason']), ('denied', 'switch_in_progress'))
        self.assertEqual(self.resume()['status'], 'opened')
        self.stop('B', 'SW', 'BS')
        # After completion the source segment is already cut: any further handover request is a
        # deterministic refusal, never a second switch.
        another = self.switch(op='SW3')
        self.assertEqual(another['status'], 'denied')
        self.assertIn(another['reason'], ('switch_in_progress', 'run_stopped'))

    def test_denied_switch_without_cutoff_keeps_opportunity(self):
        # Stop the run first: cutoff is deterministically refused and nothing is cut.
        self.assertEqual(self.stop('A', 'RA', 'SA')['status'], 'stopped')
        denied = self.switch()
        self.assertEqual((denied['status'], denied['reason']), ('denied', 'run_stopped'))
        # A different op can still apply later (the refusal consumed no opportunity).
        denied_again = self.switch(op='SW2')
        self.assertEqual(denied_again['status'], 'denied')

    def test_refused_cutoff_keeps_opportunity_for_another_live_run(self):
        self.open(total=8, round_id='T')
        self.assertEqual(self.call('duty', '/grant', 'T', station='A', op='GAT', liters=8)['status'], 'complete')
        self.call('A', '/queue', 'T', order='E1', bed='east', limit=3)
        self.call('A', '/queue', 'T', order='E2', bed='east', limit=3)
        self.assertEqual(self.call('A', '/begin', 'T', order='E1', op='R1')['status'], 'opened')
        self.assertEqual(self.call('A', '/begin', 'T', order='E2', op='R2')['status'], 'opened')
        self.assertEqual(self.call('A', '/meter', 'T', run='R1', op='M', liters=3)['remaining'], 0)
        refused = self.call('duty', '/switch-run', 'T', op='SW', source='A', run='R1', target='B')
        self.assertEqual((refused['status'], refused['reason']), ('denied', 'no_remaining'))
        # The opportunity is untouched: a second op against the still-live R2 is accepted.
        accepted = self.call('duty', '/switch-run', 'T', op='SW2', source='A', run='R2', target='B')
        self.assertEqual(accepted['status'], 'ready')
        self.assertEqual(accepted['cutoff'], {'dispensed': 0, 'remaining': 3, 'sequence': 0})

    def test_exhausted_run_cannot_be_handed_over(self):
        self.assertEqual(self.meter('A', 'RA', 'M2', 2)['remaining'], 0)
        denied = self.switch()
        self.assertEqual((denied['status'], denied['reason']), ('denied', 'no_remaining'))
        # The run is still open (no cutoff happened), so ordinary stop still works.
        self.assertEqual(self.stop('A', 'RA', 'SA')['released'], 0)
        record = self.close()
        self.assertNotIn('switch', record)
        self.assertEqual((record['dispensed'], record['unused']), (4, 0))

    def test_cutoff_without_meters_uses_sequence_zero(self):
        # Separate round with enough budget for a fresh, never-metered run.
        self.open(total=5, round_id='Z')
        grant = self.call('duty', '/grant', 'Z', station='A', op='GAZ', liters=5)
        self.assertEqual(grant['status'], 'complete')
        self.assertEqual(self.call('A', '/queue', 'Z', order='EZ', bed='east', limit=3)['status'], 'queued')
        self.assertEqual(self.call('A', '/begin', 'Z', order='EZ', op='RZ')['status'], 'opened')
        ready = self.call('duty', '/switch-run', 'Z', op='SW0', source='A', run='RZ', target='B')
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['cutoff'], {'dispensed': 0, 'remaining': 3, 'sequence': 0})
        opened = self.call('duty', '/resume-run', 'Z', op='SW0')
        self.assertEqual((opened['run'], opened['limit']), ('SW0', 3))
        self.assertEqual(self.call('B', '/meter', 'Z', run='SW0', op='BM', liters=3)['remaining'], 0)
        self.assertEqual(self.call('B', '/stop', 'Z', run='SW0', op='BS')['released'], 0)
        record = self.close_round('Z')
        self.assertEqual((record['dispensed'], record['unused']), (3, 2))
        self.assertEqual(record['switch']['cutoff']['sequence'], 0)

    def close_round(self, round_id):
        return self.call('duty', '/closeout', round_id, op='H')

    def test_extra_meter_before_cutoff_shrinks_remainder(self):
        self.assertEqual(self.meter('A', 'RA', 'M2', 1)['cumulative'], 3)
        ready = self.switch()
        self.assertEqual(ready['cutoff'], {'dispensed': 3, 'remaining': 1, 'sequence': 2})
        opened = self.resume()
        self.assertEqual(opened['limit'], 1)
        # Over-limit meter on the continuation is rejected.
        self.assertEqual(self.meter('B', 'SW', 'BM2', 2)['reason'], 'run_limit')
        self.assertEqual(self.meter('B', 'SW', 'BM1', 1)['remaining'], 0)
        self.stop('B', 'SW', 'BS')
        record = self.close()
        self.assertEqual((record['dispensed'], record['unused']), (4, 0))

    def test_closeout_blocks_until_switch_settled(self):
        pending_ready = self.switch()
        self.assertEqual(pending_ready['status'], 'ready')
        self.assertEqual(self.close()['reason'], 'switch_not_resumed')
        opened = self.resume()
        self.assertEqual(opened['status'], 'opened')
        self.assertEqual(self.close()['reason'], 'active_runs')
        self.stop('B', 'SW', 'BS')
        record = self.close()
        self.assertEqual(record['status'], 'sealed')

    def test_station_validation(self):
        self.assert_error(400, 'same_station', self.switch, target='A')
        self.assert_error(400, 'wrong_station', self.switch, source='X')
        # A definite unknown run is a business refusal (the switch is denied, nothing cut).
        missing = self.switch(run='MISSING')
        self.assertEqual((missing['status'], missing['reason']), ('denied', 'run_not_found'))

    def test_replay_with_original_request_after_restart(self):
        ready = self.switch()
        self.restart()
        self.assertEqual(self.switch(), ready)
        opened = self.resume()
        self.restart()
        self.assertEqual(self.resume(), opened)
        self.assertEqual(self.stop('B', 'SW', 'BS')['dispensed'], 0)
        record = self.close()
        self.assertEqual(record['switch']['target_run'], 'SW')

    def test_concurrent_replay_returns_one_receipt(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.switch(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]['status'], 'ready')
        with ThreadPoolExecutor(max_workers=2) as pool:
            resumed = list(pool.map(lambda _: self.resume(), range(2)))
        self.assertEqual(resumed[0], resumed[1])
        self.assertEqual(resumed[0]['status'], 'opened')
        self.stop('B', 'SW', 'BS')

    def test_allowance_shape_unchanged_without_switch(self):
        # A round with no switch keeps the original four-field allowance payload.
        self.assertEqual(self.call('A', '/allowance'),
                         {'net': 4, 'dispensed': 2, 'committed': 2, 'available': 0})
        self.assertEqual(self.call('B', '/allowance'),
                         {'net': 0, 'dispensed': 0, 'committed': 0, 'available': 0})

    def test_reservation_accounting_across_both_stations(self):
        self.assertEqual(self.switch()['status'], 'ready')
        # A: 4 net, 2 dispensed, remainder 2 reserved out -> nothing available for ordinary work.
        allowance_a = self.call('A', '/allowance')
        self.assertEqual((allowance_a['switch_out'], allowance_a['available']), (2, 0))
        # B has no switch ledger entry until the continuation opens, so its allowance stays ordinary.
        self.assertEqual(self.call('B', '/allowance'),
                         {'net': 0, 'dispensed': 0, 'committed': 0, 'available': 0})
        self.assertEqual(self.resume()['status'], 'opened')
        # Now B carries the 2-liter switch-in reservation, fully committed to the active continuation,
        # so nothing remains open to ordinary begins.
        allowance_b = self.call('B', '/allowance')
        self.assertEqual((allowance_b['switch_in'], allowance_b['available'], allowance_b['reserved']), (2, 0, 0))
        self.assertEqual(self.begin('B', 'WB', 'B9')['reason'], 'insufficient_allowance')
        self.meter('B', 'SW', 'BM1', 1)
        self.stop('B', 'SW', 'BS')
        # After stop the continuation commitment clears: the full reservation is idle again and one
        # unused liter is open to ordinary begins at B.
        settled = self.call('B', '/allowance')
        self.assertEqual((settled['available'], settled['reserved']), (1, 2))
        record = self.close()
        self.assertEqual((record['dispensed'], record['unused']), (3, 1))
