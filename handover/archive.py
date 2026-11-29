from rounds.storage import ApiError, decode, encode

SCHEMA = '''
CREATE TABLE IF NOT EXISTS shift_records (
    round_id TEXT NOT NULL,
    op TEXT NOT NULL,
    record TEXT NOT NULL,
    PRIMARY KEY (round_id, op)
);
'''


def store_shift_record(connection, record):
    connection.execute('INSERT INTO shift_records VALUES (?, ?, ?)', (record['round'], record['op'], encode(record)))


def read_shift_record(connection, round_id, op, *, required=True):
    row = connection.execute('SELECT record FROM shift_records WHERE round_id = ? AND op = ?',
                             (round_id, op)).fetchone()
    if row is not None:
        return decode(row['record'])
    if required:
        raise ApiError(404, 'shift_record_not_found')
    return None
