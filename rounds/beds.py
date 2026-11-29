from rounds.storage import ApiError, identifier


def _unique_names(values):
    if not isinstance(values, list) or not values:
        raise ApiError(400, 'invalid_round_scope')
    names = sorted(identifier(value) for value in values)
    if len(set(names)) != len(names):
        raise ApiError(400, 'invalid_round_scope')
    return names


def normalize_round_scope(stations, beds):
    stations = _unique_names(stations)
    if len(stations) != 2:
        raise ApiError(400, 'expected_two_stations')
    return stations, _unique_names(beds)


def require_station(stations, station):
    station = identifier(station)
    if station not in stations:
        raise ApiError(400, 'wrong_station')
    return station


def require_bed(beds, bed):
    bed = identifier(bed)
    if bed not in beds:
        raise ApiError(400, 'wrong_bed')
    return bed
