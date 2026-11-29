import json
from concurrent.futures import ThreadPoolExecutor

from rounds.http import PeerUnavailable
from tests.support import Harness


class TransferTests(Harness):
    def setUp(self):
        super().setUp()
        self.open()

    def prepare_race(self):
        self.grant('A', 10)
        self.queue('A', 'Q4', 4)
        gate = self.arm('/begin', 'after', station='A')
        with self.assertRaises(PeerUnavailable):
            self.begin('A', 'Q4', 'K')
        self.assertTrue(gate.reached.is_set())
        opened = self.begin('A', 'Q4', 'K')
        self.assertEqual((opened['status'], opened['available']), ('opened', 6))
        self.queue('A', 'Q3', 3)

    def test_debit_first_preserves_open_run(self):
        self.prepare_race()
        self.assertEqual(self.meter('A', 'K', 'E1', 2)['remaining'], 2)
        moved = self.transfer('T', 6)
        self.assertEqual((moved['status'], moved['source_receipt']['debited']), ('complete', 6))
        self.assertEqual((self.available('A'), self.available('B')), (0, 6))
        denied = self.begin('A', 'Q3', 'K3')
        self.assertEqual((denied['status'], denied['reason']), ('denied', 'insufficient_allowance'))
        self.assertEqual(self.meter('A', 'K', 'E2', 2)['cumulative'], 4)
        self.stop('A', 'K', 'SA')
        self.start_run('B', 'QB', 'KB', 6)
        self.meter('B', 'KB', 'EB', 6)
        self.stop('B', 'KB', 'SB')
        record = self.close()
        self.assertEqual((record['dispensed'], record['unused']), (10, 0))
        self.assertEqual(record['transfers'], [moved])
        self.assertEqual(self.call('duty', '/archive', op='H'), record)

    def test_begin_first_refuses_transfer(self):
        self.prepare_race()
        gate = self.arm('/_/return', hold=True, drop=False, station='A')
        with ThreadPoolExecutor(max_workers=1) as pool:
            waiting = pool.submit(self.transfer, 'T', 6)
            try:
                self.assertTrue(gate.reached.wait(2))
                self.assertEqual(self.lookup('T')['status'], 'pending_source')
                self.assertEqual(self.begin('A', 'Q3', 'K3')['status'], 'opened')
                self.assertEqual((self.available('A'), self.available('B')), (3, 0))
            finally:
                gate.release.set()
            denied = waiting.result(timeout=5)
        self.assertEqual((denied['status'], denied['reason'], denied['source_receipt']['debited']),
                         ('denied', 'insufficient_allowance', 0))
        self.assertEqual(self.available('B'), 0)
        self.assertEqual(self.transfer('T', 6), denied)

    def test_begin_reply_lost_replays_after_restart(self):
        self.grant('A', 10)
        self.queue('A', 'Q', 4)
        gate = self.arm('/begin', 'after', station='A')
        with self.assertRaises(PeerUnavailable):
            self.begin('A', 'Q', 'K')
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(self.available('A'), 6)
        self.restart()
        result = self.begin('A', 'Q', 'K')
        self.assertEqual((result['run'], result['limit'], result['available']), ('K', 4, 6))
        self.assertEqual(self.begin('A', 'Q', 'new')['reason'], 'order_started')
        self.assertEqual(self.call('A', '/allowance')['committed'], 4)

    def test_stop_changes_returnable_amount(self):
        self.grant('A', 10)
        self.start_run()
        self.meter('A', 'K', 'E', 2)
        rejected = self.transfer('M1', 8)
        self.assertEqual((rejected['status'], rejected['source_receipt']['available']), ('denied', 6))
        self.assertEqual(self.stop('A', 'K', 'S')['released'], 2)
        self.assertEqual(self.transfer('M1', 8), rejected)
        approved = self.transfer('M2', 8)
        self.assertEqual((approved['status'], approved['source_receipt']['debited']), ('complete', 8))
        self.assertEqual((self.available('A'), self.available('B')), (0, 8))
        self.assertEqual(self.close()['dispensed'], 2)

    def test_before_debit_allows_only_original_credit(self):
        self.grant('A', 7)
        self.grant('B', 3)
        gate = self.arm('/_/return', station='A')
        result = self.transfer('T', 6)
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(result['status'], 'pending_source')
        self.assertEqual((self.available('A'), self.available('B')), (7, 3))
        self.restart()
        self.assertEqual(self.lookup('T'), result)
        self.queue('B', 'too-large', 4)
        self.assertEqual(self.begin('B', 'too-large', 'B4')['reason'], 'insufficient_allowance')
        self.start_run('B', 'original', 'B3', 3)
        self.meter('B', 'B3', 'B1', 1)
        self.assertEqual(self.transfer('T', 6)['status'], 'complete')
        self.assertEqual((self.available('A'), self.available('B')), (1, 6))

    def test_after_debit_lost_reply_recovers_once(self):
        self.grant('A', 10)
        self.start_run()
        self.meter('A', 'K', 'E1', 2)
        self.queue('A', 'Q3', 3)
        gate = self.arm('/_/return', 'after', station='A')
        pending = self.transfer('T', 6)
        self.assertTrue(gate.reached.is_set())
        before = {'status': pending['status'], 'alpha_available': self.available('A'),
                  'beta_available': self.available('B'), 'committed': self.call('A', '/allowance')['committed']}
        expected = {'status': 'pending_source', 'alpha_available': 0, 'beta_available': 0, 'committed': 2}
        self.assertEqual(before, expected)
        self.restart()
        self.assertEqual(self.lookup('T'), pending)
        old_order = self.begin('A', 'Q3', 'K3')
        self.assertEqual(old_order['reason'], 'insufficient_allowance')
        self.assertEqual(self.meter('A', 'K', 'E2', 2)['cumulative'], 4)
        self.stop('A', 'K', 'S')
        completed = self.transfer('T', 6)
        self.assertEqual(self.transfer('T', 6), completed)
        self.assertEqual(self.lookup('T'), completed)
        record = self.close()
        after = {'status': completed['status'], 'beta_available': self.available('B'),
                 'debit': record['transfers'][0]['source_receipt']['debited'], 'dispensed': record['dispensed']}
        expected_after = {'status': 'complete', 'beta_available': 6, 'debit': 6, 'dispensed': 4}
        self.assertEqual(after, expected_after)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'v7', 'input': {'total': 10, 'alpha_limit': 4, 'dispensed_before': 2, 'transfer': 6},
            'expected': expected, 'actual': before, 'downstream_expected': expected_after, 'downstream_actual': after,
            'code_paths': ['outlet/returns.py', 'outlet/admission.py', 'allocation/reconcile.py',
                           'allocation/delivery.py', 'handover/closeout.py'],
            'oracle': 'At source commit, 10 - 6 - 2 - 2 = 0 at A. B gains six liters only on delivery.'
        }, sort_keys=True))

    def test_receipt_identity(self):
        self.grant('A', 10)
        first = self.transfer('M1', 2)
        self.assertEqual(first['status'], 'complete')
        gate = self.arm('/_/return', station='A')
        second = self.transfer('M2', 2)
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(self.lookup('M1'), first)
        self.assertEqual(self.lookup('M2'), second)
        self.assertEqual((second['status'], self.available('B')), ('pending_source', 2))
        solid = self.transfer('M2', 2)
        self.assertEqual((solid['status'], solid['source_receipt']['op'], self.available('B')), ('complete', 'M2', 4))

    def test_changed_params_after_restart(self):
        self.grant('A', 10)
        first = self.transfer('T', 6)
        self.restart()
        self.assert_error(409, 'original_request_conflict', self.transfer, 'T', 5)
        self.assertEqual(self.lookup('T'), first)
        self.assertEqual(self.transfer('T', 6), first)
        self.assert_error(404, 'transfer_not_found', self.lookup, 'unknown')

    def test_target_reply_lost(self):
        self.grant('A', 10)
        gate = self.arm('/_/credit', 'after', station='B')
        pending = self.transfer('T', 6)
        self.assertTrue(gate.reached.is_set())
        self.assertEqual((pending['status'], pending['source_receipt']['debited']), ('pending_delivery', 6))
        self.assertEqual((self.available('A'), self.available('B')), (4, 6))
        self.restart()
        done = self.transfer('T', 6)
        self.assertEqual((done['status'], done['delivery']['available']), ('complete', 6))
        self.assertEqual(self.transfer('T', 6), done)
        self.assertEqual(self.available('B'), 6)

    def test_concurrent_replay_of_one_transfer(self):
        self.grant('A', 10)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.transfer('T', 6), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]['status'], 'complete')
        self.assertEqual((self.available('A'), self.available('B')), (4, 6))
