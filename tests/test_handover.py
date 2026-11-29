from concurrent.futures import ThreadPoolExecutor

from tests.support import Harness


class HandoverTests(Harness):
    def setUp(self):
        super().setUp()
        self.open()

    def test_close_after_stop_and_reopen(self):
        self.grant('A', 7)
        self.start_run()
        event = self.meter('A', 'K', 'E', 2)
        self.assertEqual(self.close()['reason'], 'active_runs')
        self.assert_error(404, 'shift_record_not_found', self.call, 'duty', '/archive', op='H')
        stop = self.stop('A', 'K', 'S')
        record = self.close()
        run = record['stations'][0]['runs'][0]
        self.assertEqual((record['status'], record['dispensed'], record['unused']), ('sealed', 2, 8))
        self.assertEqual((run['order'], run['bed'], run['events'], run['stop']), ('Q', 'east', [event], stop))
        self.restart()
        self.assertEqual(self.call('duty', '/archive', op='H'), record)
        self.assertEqual(self.close(), record)
        self.assertEqual(self.stop('A', 'K', 'S'), stop)
        self.assert_error(409, 'round_frozen', self.queue, 'A', 'late', 1)
        self.assert_error(409, 'round_not_open', self.grant, 'B', 1)

    def test_exhausted_run_still_needs_stop(self):
        self.grant('A', 4)
        self.start_run()
        self.assertEqual(self.meter('A', 'K', 'E', 4)['remaining'], 0)
        self.assertEqual(self.close()['reason'], 'active_runs')
        self.assert_error(404, 'shift_record_not_found', self.call, 'duty', '/archive', op='H')
        self.assertEqual(self.stop('A', 'K', 'S')['released'], 0)
        self.assertEqual(self.close()['dispensed'], 4)

    def test_pending_transfer_blocks_close(self):
        self.grant('A', 10)
        gate = self.arm('/_/return', 'after', station='A')
        self.assertEqual(self.transfer('T', 4)['status'], 'pending_source')
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(self.close()['reason'], 'pending_transfer')
        self.assert_error(404, 'shift_record_not_found', self.call, 'duty', '/archive', op='H')
        self.assertEqual(self.transfer('T', 4)['status'], 'complete')
        self.assertEqual(self.close()['status'], 'sealed')

    def test_archive_original_order(self):
        self.grant('A', 10)
        self.start_run()
        self.meter('A', 'K', 'Z1', 1)
        self.meter('A', 'K', 'A2', 2)
        stop = self.stop('A', 'K', 'S')
        transfer = self.transfer('T', 6)
        record = self.close()
        self.restart()
        fetched = self.call('duty', '/archive', op='H')
        self.assertEqual(fetched, record)
        actual = fetched['stations'][0]['runs'][0]
        self.assertEqual([(event['op'], event['sequence']) for event in actual['events']], [('Z1', 1), ('A2', 2)])
        self.assertEqual(actual['stop'], stop)
        self.assertEqual(fetched['transfers'], [transfer])
        self.assertEqual(fetched['stations'][0]['returns'], [transfer['source_receipt']])
        self.assertEqual(fetched['stations'][1]['credits'], [transfer['delivery']])

    def test_empty_shift(self):
        self.queue('A', 'unstarted', 3)
        record = self.close()
        self.assertEqual((record['status'], record['dispensed'], record['unused']), ('sealed', 0, 10))
        self.assertEqual([station['runs'] for station in record['stations']], [[], []])
        self.assertEqual((record['grants'], record['transfers']), ([], []))

    def test_wrong_round_and_unsigned_archive(self):
        self.assert_error(404, 'shift_record_not_found', self.call, 'duty', '/archive', op='H')
        record = self.close()
        self.open(round_id='R2')
        self.assert_error(404, 'shift_record_not_found', self.call, 'duty', '/archive', 'R2', op='H')
        self.assert_error(404, 'shift_record_not_found', self.call, 'duty', '/archive', op='unused')
        self.assertEqual(self.call('duty', '/archive', op='H'), record)

    def test_recover_prepared_snapshot_after_reply_loss(self):
        gate = self.arm('/_/prepare-close', 'after', station='A')
        self.assertEqual(self.close()['reason'], 'station_unconfirmed')
        self.assertTrue(gate.reached.is_set())
        self.assert_error(409, 'round_frozen', self.queue, 'A', 'late', 1)
        self.assert_error(409, 'close_in_progress', self.close, 'another')
        self.restart()
        record = self.close()
        self.assertEqual((record['status'], record['unused']), ('sealed', 10))

    def test_release_reply_lost_and_resume_same_number(self):
        self.grant('A', 4)
        self.start_run()
        gate = self.arm('/_/release-close', 'after', station='B')
        self.assertEqual(self.close()['reason'], 'release_unconfirmed')
        self.assertTrue(gate.reached.is_set())
        self.restart()
        self.assertEqual(self.close()['reason'], 'active_runs')
        self.assertEqual(self.queue('B', 'Q2', 1)['status'], 'queued')
        self.stop('A', 'K', 'S')
        self.assertEqual(self.close()['status'], 'sealed')

    def test_late_preparation_cannot_refreeze_released_attempt(self):
        self.grant('A', 4)
        self.start_run()
        gate = self.arm('/_/prepare-close', hold=True, drop=False, station='B')
        with ThreadPoolExecutor(max_workers=1) as pool:
            waiting = pool.submit(self.close)
            try:
                self.assertTrue(gate.reached.wait(2))
                self.assertEqual(self.close()['reason'], 'active_runs')
                self.assertEqual(self.queue('B', 'Q2', 1)['status'], 'queued')
            finally:
                gate.release.set()
            self.assertEqual(waiting.result(timeout=5)['status'], 'not_ready')
        self.assertEqual(self.queue('B', 'Q3', 1)['status'], 'queued')
        self.stop('A', 'K', 'S')
        self.assertEqual(self.close()['status'], 'sealed')
