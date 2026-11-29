from allocation import receipts
from allocation.grants import issue_grant
from allocation.redistribute import lookup_transfer, request_transfer
from handover import archive
from handover.closeout import close_shift
from rounds import rounds
from rounds.http import PeerUnavailable, fields, make_server, post_json
from rounds.rounds import RoundDefinition, open_round, read_round, round_row
from rounds.storage import ApiError, identifier, install, transaction

ROUTES = {
    '/open': 'round total stations beds',
    '/round': 'round',
    '/grant': 'round station op liters',
    '/transfer': 'round source target op liters',
    '/lookup': 'round op',
    '/closeout': 'round op',
    '/archive': 'round op',
}


class DutyService:
    def __init__(self, database, stations, token):
        self.database = database
        self.stations = dict(stations)
        self.token = token
        install(database, rounds.SCHEMA, receipts.SCHEMA, archive.SCHEMA)

    def _peer(self, station, route, request):
        try:
            return post_json(self.stations[station], route, request, token=self.token)
        except PeerUnavailable:
            return None
        except ApiError as error:
            if error.status in (404, 409):
                return None
            raise

    def _open(self, request):
        definition = RoundDefinition.from_request(request)
        if set(definition.stations) != self.stations.keys():
            raise ApiError(400, 'station_configuration_mismatch')
        with transaction(self.database) as connection:
            original = open_round(connection, definition)
        awaiting = []
        for station in definition.stations:
            registration = {**original, 'station': station}
            response = self._peer(station, '/_/register', registration)
            if response != {**registration, 'status': 'registered'}:
                awaiting.append(station)
        if awaiting:
            return {**original, 'status': 'pending_registration', 'awaiting': awaiting}
        return {**original, 'status': 'opened'}

    def dispatch(self, route, body):
        if route not in ROUTES:
            raise ApiError(404, 'route_not_found')
        request = fields(body, ROUTES[route])
        round_id = identifier(request['round'])
        if route == '/open':
            return self._open(request)
        if route == '/grant':
            return issue_grant(self.database, self._peer, request)
        if route == '/transfer':
            return request_transfer(self.database, self._peer, request)
        if route == '/closeout':
            return close_shift(self.database, self._peer, round_id, identifier(request['op']))
        with transaction(self.database) as connection:
            if route == '/round':
                return {**read_round(connection, round_id), 'status': round_row(connection, round_id)['state']}
            op = identifier(request['op'])
            if route == '/lookup':
                return lookup_transfer(connection, round_id, op)
            return archive.read_shift_record(connection, round_id, op)


def serve_duty(service, *, port=0):
    return make_server(service, port)
