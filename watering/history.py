from allocation.receipts import read_original_receipt
from rounds.storage import decode, encode
from watering.runs import list_runs

SCHEMA = '''
CREATE TABLE IF NOT EXISTS meter_events (
    round_id TEXT NOT NULL,
    run TEXT NOT NULL,
    position INTEGER NOT NULL,
    event TEXT NOT NULL,
    PRIMARY KEY (round_id, run, position)
);
'''


def read_meter_operation(connection, round_id, op):
    return read_original_receipt(connection, 'meter', round_id, op)


def append_dispense_event(connection, event):
    connection.execute('INSERT INTO meter_events VALUES (?, ?, ?, ?)',
                       (event['round'], event['run'], event['sequence'], encode(event)))


def list_run_events(connection, round_id, run):
    rows = connection.execute('SELECT event FROM meter_events WHERE round_id = ? AND run = ? ORDER BY position',
                              (round_id, run))
    return [decode(row['event']) for row in rows]


def sum_run_dispensed(events):
    return sum(event['liters'] for event in events)


def summarize_station_runs(connection, round_id):
    dispensed = 0
    committed = 0
    continuation_committed = 0
    for run in list_runs(connection, round_id):
        spent = sum_run_dispensed(list_run_events(connection, round_id, run.run))
        dispensed += spent
        if run.stop_op is None:
            outstanding = run.limit - spent
            committed += outstanding
            if run.continuation:
                continuation_committed += outstanding
    return {'dispensed': dispensed, 'committed': committed,
            'continuation_committed': continuation_committed}
