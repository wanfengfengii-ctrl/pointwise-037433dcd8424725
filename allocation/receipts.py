from typing import TypedDict

from rounds.storage import ApiError, decode, encode

SCHEMA = '''
CREATE TABLE IF NOT EXISTS operations (
    kind TEXT NOT NULL,
    round_id TEXT NOT NULL,
    op TEXT NOT NULL,
    request TEXT NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY (kind, round_id, op)
);
'''


class GrantReceipt(TypedDict, total=False):
    round: str
    station: str
    op: str
    liters: int
    status: str
    reason: str
    credit: dict
    delivery: dict


class TransferReceipt(TypedDict, total=False):
    round: str
    source: str
    target: str
    op: str
    liters: int
    status: str
    reason: str
    source_receipt: dict
    credit: dict
    delivery: dict


def read_original_receipt(connection, kind, round_id, op):
    row = connection.execute('''SELECT request, result FROM operations
                               WHERE kind = ? AND round_id = ? AND op = ?''', (kind, round_id, op)).fetchone()
    if row is None:
        return None
    return decode(row['request']), decode(row['result'])


def match_original_request(original, request):
    if original is None:
        return None
    saved_request, result = original
    if encode(saved_request) != encode(request):
        raise ApiError(409, 'original_request_conflict')
    return result


def store_original_receipt(connection, kind, request, result):
    cursor = connection.execute('''INSERT INTO operations VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(kind, round_id, op) DO UPDATE SET result = excluded.result
        WHERE operations.request = excluded.request''',
        (kind, request['round'], request['op'], encode(request), encode(result)))
    if cursor.rowcount != 1:
        raise ApiError(409, 'original_request_conflict')
    return result


def list_original_receipts(connection, kind, round_id):
    rows = connection.execute('SELECT result FROM operations WHERE kind = ? AND round_id = ? ORDER BY op',
                              (kind, round_id))
    return [decode(row['result']) for row in rows]
