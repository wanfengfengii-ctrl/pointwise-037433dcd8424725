from rounds.storage import ApiError


def parse_liters(value, *, allow_zero=False):
    minimum = 0 if allow_zero else 1
    if type(value) is not int or value < minimum:
        raise ApiError(400, 'invalid_liters')
    return value


def remaining_grant_budget(total, initial_grants):
    reserved = sum(grant['liters'] for grant in initial_grants if grant['status'] != 'denied')
    return total - reserved
