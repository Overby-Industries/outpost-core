"""Every packet outpost-core sends must be valid against the schemas the rest
of the fleet uses: OTF-1 (telemetry-protocol) and ADV-1 (ai-roundtable).

The schemas are found through $OTF1_SCHEMA / $ADV1_SCHEMA, else sibling
checkouts (../telemetry-protocol, ../ai-roundtable). Without them these tests
skip; CI checks out both repositories so they always run there.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from outpost_core import (DockRequest, DockingCoordinator, OutpostNode, Port, PowerBudget,
                          contention_to_advisory)
from outpost_core.timeutil import parse_ms

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)


def _load(env, sibling):
    for c in (os.environ.get(env), ROOT.parent / sibling):
        if c and Path(c).exists():
            return json.loads(Path(c).read_text(encoding="utf-8"))
    pytest.skip(f"schema not found (set {env})")


def validate(pkt, env, sibling):
    import jsonschema
    jsonschema.Draft202012Validator(_load(env, sibling)).validate(pkt)
    for key in ("timestamp", "acceptBy", "decideBy"):
        if key in pkt:   # the pattern fixes the shape; the date must also be real
            assert parse_ms(pkt[key]) is not None, (key, pkt[key])


def otf1(pkt):
    validate(pkt, "OTF1_SCHEMA", "telemetry-protocol/schema/otf-1.schema.json")


def adv1(pkt):
    validate(pkt, "ADV1_SCHEMA", "ai-roundtable/schemas/advisory-request.schema.json")


def offer(task_id="T-1", action="process", accept_by="2026-11-21T12:00:10Z"):
    return {"version": "OTF-1", "kind": "assignment", "timestamp": "2026-11-21T12:00:00Z",
            "source": {"id": "fleet-coordinator", "role": "coordinator"},
            "destination": "depot-1", "seq": 7,
            "task": {"id": task_id, "action": action, "location": {"zone": "surface"}},
            "acceptBy": accept_by}


def test_test_offers_are_themselves_valid_otf1():
    otf1(offer())


@pytest.mark.parametrize("soc", [900, 400, 100])     # nominal, degraded, safe
def test_status_is_valid_otf1_in_every_power_mode(soc):
    otf1(OutpostNode("depot-1", PowerBudget(1000, soc)).status(NOW))


def test_status_with_each_task_state_is_valid_otf1():
    node = OutpostNode("depot-1", PowerBudget(1000, 900))
    node.handle_assignment(offer(), NOW)
    otf1(node.status(NOW))                       # active
    node.complete_task()
    otf1(node.status(NOW))                       # completed
    node.handle_assignment(offer("T-2"), NOW)
    node.complete_task(progress=0.4, failed=True)
    otf1(node.status(NOW))                       # failed


@pytest.mark.parametrize("node,pkt,now", [
    (lambda: OutpostNode("depot-1", PowerBudget(1000, 900)), offer(), NOW),                     # accepted
    (lambda: OutpostNode("depot-1", PowerBudget(1000, 900)), offer(), NOW + timedelta(minutes=1)),  # expired
    (lambda: OutpostNode("depot-1", PowerBudget(1000, 900)), offer(action="capture"), NOW),     # unsupported
    (lambda: OutpostNode("depot-1", PowerBudget(1000, 400)), offer(), NOW),                     # degraded
    (lambda: OutpostNode("depot-1", PowerBudget(1000, 100)), offer(), NOW),                     # safe-mode
])
def test_every_ack_is_valid_otf1(node, pkt, now):
    otf1(node().handle_assignment(pkt, now))


def test_busy_ack_is_valid_otf1():
    node = OutpostNode("depot-1", PowerBudget(1000, 900))
    node.handle_assignment(offer(), NOW)
    ack = node.handle_assignment(offer("T-2"), NOW)
    assert ack["reason"] == "busy"
    otf1(ack)


def test_sub_second_now_is_written_in_canonical_form():
    st = OutpostNode("depot-1", PowerBudget(1000, 900)).status(NOW + timedelta(microseconds=250900))
    assert st["timestamp"] == "2026-11-21T12:00:00.250Z"
    otf1(st)


def test_accept_by_with_an_offset_is_compared_as_an_instant():
    node = OutpostNode("depot-1", PowerBudget(1000, 900))
    # 06:00:10-06:00 is 12:00:10Z: still open at 12:00:00Z.
    assert node.handle_assignment(offer(accept_by="2026-11-21T06:00:10-06:00"), NOW)["result"] == "accepted"


def test_accept_by_in_year_zero_is_simply_expired():
    ack = OutpostNode("depot-1", PowerBudget(1000, 900)).handle_assignment(
        offer(accept_by="0000-01-01T00:00:00Z"), NOW)
    assert ack["reason"] == "expired"


@pytest.mark.parametrize("bad", ["9999-12-31T23:59:59-01:00", "2026-11-21", "soon", None])
def test_invalid_accept_by_is_refused_not_crashed_on(bad):
    pkt = offer(accept_by=bad)
    if bad is None:
        del pkt["acceptBy"]
    node = OutpostNode("depot-1", PowerBudget(1000, 900))
    with pytest.raises(ValueError):
        node.handle_assignment(pkt, NOW)
    assert node.task is None and node.status(NOW)["seq"] == 0   # no ack, no seq spent


def test_advisory_request_is_valid_adv1():
    s = DockingCoordinator([Port("P0")]).schedule([DockRequest("A", "dock", 5, 0, 100),
                                                   DockRequest("B", "dock", 5, 0, 100)])
    adv = contention_to_advisory(s.contentions[0], "depot-1", NOW, NOW + timedelta(hours=1))
    adv1(adv)
    # ADV-1 rules JSON Schema cannot express (ai-roundtable tools/validate.py):
    assert adv["defaultChoice"] in {o["id"] for o in adv["options"]}
    assert parse_ms(adv["decideBy"]) > parse_ms(adv["timestamp"])
