from tests.support import Harness


class WateringTests(Harness):
    def setUp(self):
        super().setUp()
        self.open()
        self.grant('A', 7)

    def test_ordered_meter_replay(self):
        self.start_run()
        first = self.meter('A', 'K', 'Z1', 1)
        second = self.meter('A', 'K', 'A2', 2)
        self.assertEqual((first['sequence'], second['sequence'], second['cumulative'], second['remaining']),
                         (1, 2, 3, 1))
        self.assertEqual(self.meter('A', 'K', 'A2', 2), second)
        self.assertEqual(self.call('A', '/allowance'), {'net': 7, 'dispensed': 3, 'committed': 1, 'available': 3})
        self.assert_error(409, 'original_request_conflict', self.meter, 'A', 'K', 'A2', 1)

    def test_queue_scope(self):
        self.assert_error(400, 'wrong_bed', self.queue, 'A', 'Q', 4, 'north')
        original = self.queue('A', 'Q', 4)
        self.assertEqual(self.available('A'), 7)
        self.assert_error(409, 'original_request_conflict', self.queue, 'A', 'Q', 3)
        self.assertEqual(self.call('A', '/order', order='Q')['limit'], 4)
        self.assertEqual(self.queue('A', 'Q', 4), original)
        self.assert_error(400, 'wrong_station', self.call, 'A', '/order', order='Q', station='B')

    def test_meter_replay_with_room(self):
        self.start_run(limit=6)
        self.meter('A', 'K', 'Z1', 1)
        second = self.meter('A', 'K', 'A2', 2)
        self.assertEqual(self.meter('A', 'K', 'A2', 2), second)
        self.assertEqual((second['cumulative'], second['remaining']), (3, 3))
        self.assertEqual(self.stop('A', 'K', 'S')['dispensed'], 3)
        record = self.close()
        events = record['stations'][0]['runs'][0]['events']
        self.assertEqual([(item['op'], item['sequence']) for item in events], [('Z1', 1), ('A2', 2)])

    def test_over_limit_and_exact_limit(self):
        self.start_run()
        self.meter('A', 'K', 'E1', 3)
        denied = self.meter('A', 'K', 'E2', 2)
        self.assertEqual((denied['status'], denied['reason']), ('denied', 'run_limit'))
        self.assertEqual(self.call('A', '/allowance')['dispensed'], 3)
        exact = self.meter('A', 'K', 'E3', 1)
        self.assertEqual((exact['status'], exact['cumulative'], exact['remaining'], exact['sequence']),
                         ('dispensed', 4, 0, 2))
        self.assertEqual(self.meter('A', 'K', 'E2', 2), denied)

    def test_stop_releases_remaining_commitment(self):
        self.start_run()
        self.meter('A', 'K', 'E', 2)
        self.queue('A', 'Q2', 5)
        no_room = self.begin('A', 'Q2', 'K2')
        self.assertEqual(no_room['reason'], 'insufficient_allowance')
        stopped = self.stop('A', 'K', 'S')
        self.assertEqual((stopped['dispensed'], stopped['released'], self.available('A')), (2, 2, 5))
        self.assertEqual(self.begin('A', 'Q2', 'K2'), no_room)
        self.assertEqual(self.begin('A', 'Q2', 'K3')['status'], 'opened')
        self.assertEqual(self.stop('A', 'K', 'S'), stopped)
        self.assertEqual(self.meter('A', 'K', 'new', 1)['reason'], 'run_stopped')
        self.assertEqual(self.available('A'), 0)

    def test_stop_keeps_spent(self):
        self.open(round_id='S')
        self.call('duty', '/grant', 'S', station='A', op='GA', liters=4)
        self.call('A', '/queue', 'S', order='Q', bed='east', limit=4)
        self.call('A', '/begin', 'S', order='Q', op='K')
        self.call('A', '/meter', 'S', run='K', op='E', liters=2)
        stopped = self.call('A', '/stop', 'S', run='K', op='S1')
        self.assertEqual((stopped['dispensed'], stopped['released']), (2, 2))
        self.call('A', '/queue', 'S', order='Q3', bed='east', limit=3)
        self.assertEqual(self.call('A', '/begin', 'S', order='Q3', op='K3')['reason'], 'insufficient_allowance')
        self.call('A', '/queue', 'S', order='Q2', bed='east', limit=2)
        self.assertEqual(self.call('A', '/begin', 'S', order='Q2', op='K2')['status'], 'opened')

    def test_watering_errors_preserve_amount(self):
        self.start_run()
        self.assert_error(404, 'run_not_found', self.stop, 'A', 'missing', 'S')
        self.assert_error(400, 'invalid_liters', self.meter, 'A', 'K', 'E', 0)
        self.assert_error(400, 'invalid_liters', self.queue, 'A', 'Q2', False)
        self.assertEqual(self.call('A', '/allowance')['dispensed'], 0)
        self.assertEqual(self.stop('A', 'K', 'S')['released'], 4)
