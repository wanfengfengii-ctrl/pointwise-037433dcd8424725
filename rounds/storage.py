import json
import sqlite3
from contextlib import contextmanager


class ApiError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def identifier(value):
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, 'invalid_identifier')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise ApiError(400, 'invalid_identifier') from error
    return value


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def decode(value):
    return json.loads(value)


def install(database, *schemas):
    connection = sqlite3.connect(database, timeout=10)
    try:
        connection.executescript('\n'.join(schemas))
    finally:
        connection.close()


@contextmanager
def transaction(database):
    connection = sqlite3.connect(database, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('BEGIN IMMEDIATE')
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
