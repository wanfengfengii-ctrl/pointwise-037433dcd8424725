from demo import initialize
from tests.support import Harness


class RoundTests(Harness):
    def test_initial_grants_and_replay(self):
        opened = self.open()
        first = self.grant('A', 7)
        second = self.grant('B', 3)
        self.assertEqual((opened['status'], first['status'], second['status']), ('opened', 'complete', 'complete'))
        self.assertEqual((self.available('A'), self.available('B')), (7, 3))
        self.assertEqual(self.open(), opened)
        self.assertEqual(self.grant('A', 7), first)
        self.assertEqual(self.grant('B', 3), second)
        self.assertEqual((self.available('A'), self.available('B')), (7, 3))
        self.assert_error(409, 'original_request_conflict', self.grant, 'A', 6)

    def test_open_conflict(self):
        first = self.open()
        self.grant('A', 7)
        self.assert_error(409, 'original_request_conflict', self.open, 12)
        self.assertEqual(self.open(), first)
        self.assertEqual(self.call('duty', '/round')['total'], 10)
        self.assertEqual(self.available('A'), 7)
        self.assertEqual(self.grant('B', 4)['reason'], 'insufficient_budget')

    def test_init_preserves_activity(self):
        original = initialize(self.addresses['duty'])
        run = self.start_run()
        event = self.meter('A', 'K', 'E', 2)
        self.restart()
        self.assertEqual(initialize(self.addresses['duty']), original)
        self.assertEqual(self.begin('A', 'Q', 'K'), run)
        self.assertEqual(self.meter('A', 'K', 'E', 2), event)
        self.assertEqual(self.call('A', '/allowance'), {'net': 7, 'dispensed': 2, 'committed': 2, 'available': 3})
        self.assertEqual(self.available('B'), 3)

    def test_budget_rejects_overgrant(self):
        self.open()
        first = self.grant('A', 7)
        denied = self.grant('B', 4)
        self.assertEqual((denied['status'], denied['reason']), ('denied', 'insufficient_budget'))
        self.assertEqual((self.available('A'), self.available('B')), (7, 0))
        self.assertEqual(self.grant('A', 7), first)
        self.assertEqual(self.grant('B', 3, 'GB3')['status'], 'complete')

    def test_pending_grant_budget(self):
        self.open()
        gate = self.arm('/_/credit', 'after', station='A')
        self.assertEqual(self.grant('A', 7)['status'], 'pending_delivery')
        self.assertTrue(gate.reached.is_set())
        self.assertEqual(self.available('A'), 7)
        self.assertEqual(self.grant('B', 4)['reason'], 'insufficient_budget')
        self.assertEqual(self.available('B'), 0)
        self.restart()
        self.assertEqual(self.grant('A', 7)['status'], 'complete')
        self.assertEqual(self.available('A'), 7)

    def test_quantity_inputs(self):
        for invalid in (False, None, 1.5, -1, '0'):
            with self.subTest(invalid=invalid):
                self.assert_error(400, 'invalid_liters', self.open, invalid)
        self.assert_error(400, 'invalid_fields', self.call, 'duty', '/open', total=10)
        self.assertEqual(self.open(total=0)['status'], 'opened')
        self.assertEqual(self.grant('A', 0)['status'], 'complete')
        self.assertEqual(self.available('A'), 0)
        self.assert_error(400, 'invalid_liters', self.grant, 'B', True)

    def test_station_registration_replays_after_lost_reply(self):
        gate = self.arm('/_/register', 'after', station='B')
        first = self.open()
        self.assertTrue(gate.reached.is_set())
        self.assertEqual((first['status'], first['awaiting']), ('pending_registration', ['B']))
        self.assertEqual(self.open()['status'], 'opened')
        self.assertEqual(self.available('B'), 0)
