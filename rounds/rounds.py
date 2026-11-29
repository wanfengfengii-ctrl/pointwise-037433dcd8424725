from dataclasses import dataclass

from rounds.beds import normalize_round_scope
from rounds.capacity import parse_liters
from rounds.storage import ApiError, decode, encode, identifier

SCHEMA = '''
CREATE TABLE IF NOT EXISTS rounds (
    round_id TEXT PRIMARY KEY,
    definition TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'open',
    close_attempt INTEGER NOT NULL DEFAULT 0,
    close_op TEXT,
    release_reason TEXT
);
'''


@dataclass(frozen=True)
class RoundDefinition:
    round_id: str
    total: int
    stations: tuple[str, ...]
    beds: tuple[str, ...]

    @classmethod
    def from_request(cls, request):
        stations, beds = normalize_round_scope(request['stations'], request['beds'])
        return cls(identifier(request['round']), parse_liters(request['total'], allow_zero=True),
                   tuple(stations), tuple(beds))

    def as_payload(self):
        return {'round': self.round_id, 'total': self.total,
                'stations': list(self.stations), 'beds': list(self.beds)}


def round_row(connection, round_id):
    row = connection.execute('SELECT * FROM rounds WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        raise ApiError(404, 'round_not_found')
    return row


def read_round(connection, round_id):
    return decode(round_row(connection, round_id)['definition'])


def open_round(connection, definition):
    payload = definition.as_payload()
    connection.execute('INSERT OR IGNORE INTO rounds(round_id, definition) VALUES (?, ?)',
                       (definition.round_id, encode(payload)))
    original = read_round(connection, definition.round_id)
    if original != payload:
        raise ApiError(409, 'original_request_conflict')
    return original
