import tempfile
import unittest
from threading import Event, Lock

from demo import cluster
from rounds.http import post_json
from rounds.storage import ApiError


class Breakpoint:
    def __init__(self, route, phase, *, hold=False, drop=True, station=None):
        self.route = route
        self.phase = phase
        self.hold = hold
        self.drop = drop
        self.station = station
        self.reached = Event()
        self.release = Event()
        self.used = False

    def matches(self, route, phase, body):
        if self.used or (route, phase) != (self.route, self.phase):
            return False
        if not self.route.endswith('-receipt') and route.endswith('-receipt'):
            return False
        address = body.get('station') or body.get('source') or body.get('credit', {}).get('station')
        return self.station is None or self.station == address

class Harness(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.lock = Lock()
        self.breakpoints = []
        self.session = None
        self.addCleanup(self.shutdown)
        self.restart()

    def arm(self, route, phase='before', **options):
        gate = Breakpoint(route, phase, **options)
        with self.lock:
            self.breakpoints.append(gate)
        self.addCleanup(gate.release.set)
        return gate

    def hook(self, route, phase, body):
        with self.lock:
            gate = next((item for item in self.breakpoints if item.matches(route, phase, body)), None)
            if gate is not None:
                gate.used = True
        if gate is None:
            return False
        gate.reached.set()
        if gate.hold and not gate.release.wait(8):
            raise RuntimeError('test did not release the request')
        return gate.drop

    def shutdown(self):
        if self.session is not None:
            self.session.__exit__(None, None, None)
            self.session = None

    def restart(self):
        self.shutdown()
        self.session = cluster(self.directory, hook=self.hook)
        self.addresses = self.session.__enter__()

    def call(self, owner, route, round_id='R', **body):
        if owner != 'duty':
            body.setdefault('station', owner)
        return post_json(self.addresses[owner], route, {'round': round_id, **body}, timeout=5)

    def open(self, total=10, round_id='R'):
        return self.call('duty', '/open', round_id, total=total, stations=['A', 'B'], beds=['east', 'west'])

    def grant(self, station, liters, op=None):
        return self.call('duty', '/grant', station=station, op=op or 'G' + station, liters=liters)

    def available(self, station):
        return self.call(station, '/allowance')['available']

    def queue(self, station, order, limit, bed='east'):
        return self.call(station, '/queue', order=order, limit=limit, bed=bed)

    def begin(self, station, order, op):
        return self.call(station, '/begin', order=order, op=op)

    def meter(self, station, run, op, liters):
        return self.call(station, '/meter', run=run, op=op, liters=liters)

    def stop(self, station, run, op):
        return self.call(station, '/stop', run=run, op=op)

    def transfer(self, op, liters):
        return self.call('duty', '/transfer', source='A', target='B', op=op, liters=liters)

    def lookup(self, op):
        return self.call('duty', '/lookup', op=op)

    def close(self, op='H'):
        return self.call('duty', '/closeout', op=op)

    def assert_error(self, status, code, call, *args, **kwargs):
        with self.assertRaises(ApiError) as error:
            call(*args, **kwargs)
        self.assertEqual((error.exception.status, error.exception.code), (status, code))

    def start_run(self, station='A', order='Q', run='K', limit=4):
        self.queue(station, order, limit)
        result = self.begin(station, order, run)
        self.assertEqual(result['status'], 'opened')
        return result
