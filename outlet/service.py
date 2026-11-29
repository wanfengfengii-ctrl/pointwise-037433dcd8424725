from allocation import receipts
from outlet import balances, queue, reporting, returns, switching
from outlet.admission import begin_order
from rounds.beds import require_station
from rounds.capacity import parse_liters
from rounds.http import fields, make_server
from rounds.rounds import RoundDefinition
from rounds.storage import ApiError, decode, encode, identifier, install, transaction
from watering import history, runs
from watering.dispense import meter_run
from watering.stop import stop_run

SCHEMA = '''
CREATE TABLE IF NOT EXISTS station_rounds (
    round_id TEXT PRIMARY KEY,
    definition TEXT NOT NULL
);
'''

PUBLIC_FIELDS = {
    '/allowance': 'round station',
    '/queue': 'round station order bed limit',
    '/order': 'round station order',
    '/begin': 'round station order op',
    '/meter': 'round station run op liters',
    '/stop': 'round station run op',
}
SNAPSHOT_ROUTES = {
    '/_/prepare-close': reporting.prepare_close_snapshot,
    '/_/read-close': reporting.read_close_snapshot,
    '/_/release-close': reporting.release_close_snapshot,
}


def _station_round(connection, round_id):
    row = connection.execute('SELECT definition FROM station_rounds WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        raise ApiError(404, 'round_not_found')
    return decode(row['definition'])


def register_station_round(connection, station, definition):
    require_station(definition.stations, station)
    payload = definition.as_payload()
    connection.execute('INSERT OR IGNORE INTO station_rounds VALUES (?, ?)', (definition.round_id, encode(payload)))
    if _station_round(connection, definition.round_id) != payload:
        raise ApiError(409, 'original_request_conflict')
    return {**payload, 'station': station, 'status': 'registered'}


def _found(result, code):
    if result is None:
        raise ApiError(404, code)
    return result


class OutletService:
    def __init__(self, database, station):
        self.database = database
        self.station = identifier(station)
        install(database, SCHEMA, receipts.SCHEMA, queue.SCHEMA, runs.SCHEMA, history.SCHEMA, reporting.SCHEMA,
                switching.SCHEMA)
        with transaction(self.database) as connection:
            runs._ensure_cutoff_column(connection)

    def dispatch(self, route, body):
        with transaction(self.database) as connection:
            if route.startswith('/_/'):
                return self._internal(connection, route, body)
            if route not in PUBLIC_FIELDS:
                raise ApiError(404, 'route_not_found')
            request = fields(body, PUBLIC_FIELDS[route])
            round_id, definition = self._scope(connection, request['round'], request['station'])

            def writable():
                reporting.require_station_writable(connection, round_id)

            if route == '/allowance':
                return balances.read_allowance(connection, round_id)
            if route == '/queue':
                return queue.enqueue_order(connection, request, definition['beds'], writable)
            if route == '/order':
                return queue.read_order(connection, round_id, request['order'])
            operations = {'/begin': begin_order, '/meter': meter_run, '/stop': stop_run}
            return operations[route](connection, request, writable)

    def _scope(self, connection, round_id, addressed_station):
        round_id = identifier(round_id)
        require_station((self.station,), addressed_station)
        definition = _station_round(connection, round_id)
        require_station(definition['stations'], self.station)
        return round_id, definition

    def _internal(self, connection, route, body):
        if route == '/_/register':
            request = fields(body, 'round station total stations beds')
            require_station((self.station,), request['station'])
            return register_station_round(connection, self.station, RoundDefinition.from_request(request))
        if route in ('/_/credit', '/_/credit-receipt'):
            credit = balances.check_credit(fields(body, 'credit')['credit'])
            round_id, _ = self._scope(connection, credit['round'], credit['station'])
            if route == '/_/credit-receipt':
                return _found(balances.read_credit_receipt(connection, credit), 'credit_not_found')
            return balances.apply_credit(connection, credit, lambda: reporting.require_station_writable(connection, round_id))
        if route in ('/_/return', '/_/return-receipt'):
            request = fields(body, 'round source target op liters')
            round_id, definition = self._scope(connection, request['round'], request['source'])
            target = require_station(definition['stations'], request['target'])
            if target == self.station:
                raise ApiError(400, 'same_station')
            if route == '/_/return-receipt':
                return _found(returns.read_return_receipt(connection, request), 'return_not_found')
            return returns.return_allowance(connection, request, lambda: reporting.require_station_writable(connection, round_id))
        if route in ('/_/cutoff', '/_/cutoff-receipt'):
            request = fields(body, 'round station target op run')
            round_id, definition = self._scope(connection, request['round'], request['station'])
            require_station(definition['stations'], request['target'])
            if route == '/_/cutoff-receipt':
                return _found(switching.read_cutoff_receipt(connection, request), 'cutoff_not_found')
            return switching.cutoff_run(connection, request,
                                        lambda: reporting.require_station_writable(connection, round_id))
        if route in ('/_/resume', '/_/resume-receipt'):
            request = fields(body, 'round station source op order bed limit')
            round_id, definition = self._scope(connection, request['round'], request['station'])
            require_station(definition['stations'], request['source'])
            parse_liters(request['limit'])
            if route == '/_/resume-receipt':
                return _found(switching.read_resume_receipt(connection, request), 'resume_not_found')
            return switching.resume_switch(connection, request,
                                           lambda: reporting.require_station_writable(connection, round_id))
        if route in SNAPSHOT_ROUTES:
            request = fields(body, 'round station op attempt')
            self._scope(connection, request['round'], request['station'])
            identifier(request['op'])
            parse_liters(request['attempt'])
            return _found(SNAPSHOT_ROUTES[route](connection, request), 'snapshot_not_found')
        raise ApiError(404, 'route_not_found')


def serve_outlet(service, token, *, port=0, hook=None):
    return make_server(service, port, token=token, hook=hook)
