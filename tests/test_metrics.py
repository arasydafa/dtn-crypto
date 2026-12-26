def test_json_export_is_valid_and_keeps_the_event_log(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import json

    from simulator.metrics import MetricsCollector

    events = [{"t": 1, "type": "A", "x": [1, 2]}, {"t": 2, "type": "B"}]
    collector = MetricsCollector(router_name="r", duration=10, num_nodes=2)
    collector._event_log = list(events)
    data = json.loads(open(collector.export_json(str(tmp_path)), encoding="utf-8").read())
    assert data["event_log"] == events and data["router"] == "r"
