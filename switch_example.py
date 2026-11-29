import json
from tempfile import TemporaryDirectory

from demo import cluster
from rounds.http import post_json


def prepare(call, round_id):
    opened = call("duty", round_id, "/open", total=4, stations=["A", "B"], beds=["east", "west"])
    granted = call("duty", round_id, "/grant", station="A", op="GA", liters=4)
    assert (opened["status"], granted["status"]) == ("opened", "complete")
    for station, order, bed, limit in (("A", "EA", "east", 4), ("A", "WA", "west", 2),
                                       ("B", "WB", "west", 2), ("B", "EB", "east", 2)):
        queued = call(station, round_id, "/queue", order=order, bed=bed, limit=limit)
        assert queued["status"] == "queued"
    opened = call("A", round_id, "/begin", order="EA", op="RA")
    counted = call("A", round_id, "/meter", run=opened["run"], op="M1", liters=2)
    stopped = call("A", round_id, "/stop", run=opened["run"], op="SA")
    assert (counted["cumulative"], stopped["released"]) == (2, 2)


def compare(call):
    prepare(call, "source-window")
    west_at_source = call("A", "source-window", "/begin", order="WA", op="A2")
    source_transfer = call("duty", "source-window", "/transfer", source="A", target="B", op="T", liters=2)

    prepare(call, "target-window")
    target_transfer = call("duty", "target-window", "/transfer", source="A", target="B", op="T", liters=2)
    west_at_target = call("B", "target-window", "/begin", order="WB", op="B2")
    east_at_target = call("B", "target-window", "/begin", order="EB", op="B3")
    actual = {
        "source_window": [west_at_source["status"], source_transfer["status"]],
        "target_window": [target_transfer["status"], west_at_target["status"], east_at_target["status"]],
    }
    expected = {"source_window": ["opened", "denied"], "target_window": ["complete", "opened", "denied"]}
    assert actual == expected, actual
    return actual


def main():
    with TemporaryDirectory() as directory, cluster(directory) as addresses:
        def call(owner, round_id, path, **fields):
            if owner != "duty":
                fields["station"] = owner
            return post_json(addresses[owner], path, {"round": round_id, **fields})

        print(json.dumps(compare(call), sort_keys=True))


if __name__ == "__main__":
    main()
