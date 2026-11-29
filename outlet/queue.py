from rounds.beds import require_bed
from rounds.capacity import parse_liters
from rounds.storage import ApiError, decode, encode, identifier

SCHEMA = '''
CREATE TABLE IF NOT EXISTS orders (
    round_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    ticket TEXT NOT NULL,
    run TEXT,
    PRIMARY KEY (round_id, order_id)
);
'''


def _find(connection, round_id, order):
    return connection.execute('SELECT ticket, run FROM orders WHERE round_id = ? AND order_id = ?',
                              (round_id, order)).fetchone()


def read_order(connection, round_id, order):
    row = _find(connection, round_id, identifier(order))
    if row is None:
        raise ApiError(404, 'order_not_found')
    return {**decode(row['ticket']), 'status': 'queued' if row['run'] is None else 'started', 'run': row['run']}


def enqueue_order(connection, request, beds, writable):
    round_id, order = request['round'], identifier(request['order'])
    require_bed(beds, request['bed'])
    parse_liters(request['limit'])
    row = _find(connection, round_id, order)
    if row is not None:
        if decode(row['ticket']) != request:
            raise ApiError(409, 'original_request_conflict')
    else:
        writable()
        connection.execute('INSERT INTO orders (round_id, order_id, ticket) VALUES (?, ?, ?)',
                           (round_id, order, encode(request)))
    return {**request, 'status': 'queued'}


def mark_order_started(connection, round_id, order, run):
    connection.execute('UPDATE orders SET run = ? WHERE round_id = ? AND order_id = ?', (run, round_id, order))
