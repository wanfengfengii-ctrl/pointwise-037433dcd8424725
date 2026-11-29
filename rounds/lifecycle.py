from rounds.rounds import round_row
from rounds.storage import ApiError


def require_open_round(connection, round_id):
    if round_row(connection, round_id)['state'] != 'open':
        raise ApiError(409, 'round_not_open')


def prepare_round_close(connection, round_id, op):
    row = round_row(connection, round_id)
    if row['state'] == 'sealed':
        raise ApiError(409, 'round_sealed')
    if row['state'] == 'checking':
        if row['close_op'] != op:
            raise ApiError(409, 'close_in_progress')
        return row['close_attempt'], row['release_reason']
    attempt = row['close_attempt'] + 1
    connection.execute('''UPDATE rounds SET state = 'checking', close_attempt = ?, close_op = ?
                          WHERE round_id = ?''', (attempt, op, round_id))
    return attempt, None


def mark_round_release(connection, round_id, op, attempt, reason):
    current = round_row(connection, round_id)
    if current['state'] != 'checking' or (current['close_op'], current['close_attempt']) != (op, attempt):
        return None
    if current['release_reason'] is not None:
        return current['release_reason']
    connection.execute('UPDATE rounds SET release_reason = ? WHERE round_id = ?', (reason, round_id))
    return reason


def release_round_close(connection, round_id, op, attempt):
    connection.execute('''UPDATE rounds SET state = 'open', close_op = NULL, release_reason = NULL
                          WHERE round_id = ? AND state = 'checking' AND close_op = ?
                          AND close_attempt = ? AND release_reason IS NOT NULL''', (round_id, op, attempt))


def seal_round(connection, round_id, op, attempt):
    return connection.execute('''UPDATE rounds SET state = 'sealed'
                                 WHERE round_id = ? AND state = 'checking' AND close_op = ?
                                 AND close_attempt = ? AND release_reason IS NULL''',
                              (round_id, op, attempt)).rowcount == 1
