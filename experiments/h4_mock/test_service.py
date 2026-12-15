from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from .service import create_app, STATION, EVENTS, WATER, FOOD

BASE = f"/app/api/stations/{STATION}"
T = datetime(2026, 12, 15, tzinfo=timezone.utc)


def race(*calls):
    barrier = Barrier(len(calls), timeout=5)
    def run(call):
        barrier.wait()
        return call()
    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


class Lab:
    seconds = 0

    def __init__(self):
        self.app = create_app(lambda: T + timedelta(seconds=self.seconds))
        self.c = TestClient(self.app)

    def web(self, user, path="/binding", body=None):
        headers = {"X-Mock-User": user, "Origin": "http://127.0.0.1:18084",
                   "X-CSRF-Token": "mock-" + user}
        if body is None:
            return self.c.get(BASE + path, headers=headers)
        return self.c.post(BASE + path, headers=headers, json=body)

    def switch(self, user, version, rid=None, path="/switch"):
        return self.web(user, path, dict(expected_version=version, request_id=rid or str(uuid4())))

    def binding(self, device):
        return self.c.get(f"/internal/sensor/devices/{device}/binding",
                          headers={"X-Mock-Device": device}).json()

    def payload(self, device):
        b = self.binding(device)
        return dict(event_id=str(uuid4()), device_id=device, observed_at=T.isoformat(),
                    event_type="drink_candidate" if device == WATER else "food_weight",
                    expected_version=b["session_version"], expected_session_id=b["session_id"])

    def start(self, data):
        return self.c.post(EVENTS + "/start", json=data,
                           headers={"X-Mock-Device": data["device_id"]})

    def finish(self, data, grams=100):
        path, body = ("complete", dict(measurement=dict(net_g=grams), observed_at=T.isoformat()))
        if grams is None:
            path, body = "cancel", dict(reason="reset")
        return self.c.post(f"{EVENTS}/{data['event_id']}/{path}", json=body,
                           headers={"X-Mock-Device": data["device_id"]})


@pytest.fixture
def lab():
    obj = Lab()
    with obj.c:
        yield obj


def test_three_people_two_scales(lab):
    for version, user in enumerate(("U1", "U2", "U3")):
        assert lab.switch(user, version).status_code == 200
        assert lab.binding(WATER) == lab.binding(FOOD)
        for device in WATER, FOOD:
            data = lab.payload(device)
            assert lab.start(data).status_code == 201
            assert lab.finish(data).status_code == 201
    for version, user in enumerate(("U1", "U2", "U3"), 1):
        rows = lab.web(user, "/records").json()
        assert len(rows) == 2 and {r["device_id"] for r in rows} == {WATER, FOOD}
        assert all(r["owner"] == user and r["session_version"] == version for r in rows)


def test_unbound_release_aba(lab):
    assert lab.start(lab.payload(WATER)).json()["error"]["code"] == "UNBOUND"
    first = lab.switch("U1", 0).json()["binding"]
    assert lab.switch("U1", 1).json()["outcome"] == "unchanged"
    assert lab.switch("U2", 1, path="/release").status_code == 403
    lab.switch("U2", 1)
    assert lab.switch("U1", 2).json()["binding"]["session_id"] != first["session_id"]
    assert lab.switch("U1", 1).status_code == 409
    assert lab.switch("U1", 3, path="/release").json()["committed_version"] == 4
    assert lab.binding(FOOD)["state"] == "unbound"


def test_concurrent_switch(lab):
    results = race(lambda: lab.switch("U1", 0), lambda: lab.switch("U2", 0))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert lab.binding(WATER)["session_version"] == 1


def test_switch_replay(lab):
    rid = str(uuid4())
    first = lab.switch("U1", 0, rid).json()
    lab.switch("U2", 1)
    assert lab.switch("U1", 0, rid).json() == first
    assert lab.web("U1", "/switch-requests/" + rid).json() == first
    assert lab.web("U2", "/switch-requests/" + rid).status_code == 404
    assert lab.switch("U2", 2, rid).status_code == 409
    assert lab.binding(WATER)["session_version"] == 2


def test_two_busy_and_cancel(lab):
    lab.switch("U1", 0)
    a, b = lab.payload(WATER), lab.payload(FOOD)
    for data in a, b:
        assert lab.start(data).status_code == 201
        assert lab.switch("U2", 1).status_code == 409
    lab.finish(a)
    rid = str(uuid4())
    assert lab.switch("U2", 1, rid).status_code == 409
    assert lab.finish(b, None).status_code == 200
    assert lab.finish(b, None).status_code == 200
    assert lab.switch("U2", 1, rid).status_code == 409
    assert lab.switch("U2", 1).status_code == 200
    assert lab.finish(b).status_code == 409


def test_stale_start_cannot_be_relabelled(lab):
    lab.switch("U1", 0)
    old = lab.payload(FOOD)
    lab.switch("U2", 1)
    assert lab.start(old).status_code == 409
    fresh = lab.payload(FOOD)
    assert lab.start(dict(fresh, event_id=old["event_id"])).status_code == 409
    assert lab.start(fresh).status_code == 201


def test_start_switch_race(lab):
    lab.switch("U1", 0)
    data = lab.payload(WATER)
    a, b = race(lambda: lab.start(data), lambda: lab.switch("U2", 1))
    assert (a.status_code, b.status_code) in [(201, 409), (409, 200)]
    assert lab.binding(WATER)["session_version"] == (1 if a.status_code == 201 else 2)


def test_pending_and_replay(lab):
    lab.switch("U1", 0)
    data = lab.payload(WATER)
    lab.start(data)
    a, b = race(lambda: lab.finish(data), lambda: lab.finish(data))
    assert sorted([a.status_code, b.status_code]) == [200, 201]
    assert a.json() == b.json()
    lab.switch("U2", 1)
    lab.seconds = 600
    assert lab.finish(data).json() == a.json()
    assert lab.finish(data, 99).status_code == 409
    assert lab.finish(dict(data, device_id=FOOD)).status_code == 404
    path = "/records/" + a.json()["record_id"]
    assert lab.web("U2", path, {"action": "confirm"}).status_code == 404
    assert lab.web("U1", path, {"action": "confirm"}).json()["owner"] == "U1"
    assert lab.web("U1", path, {"action": "reject"}).status_code == 409
    assert len(lab.web("U1", "/records").json()) == 1


@pytest.mark.parametrize("device,limit", [(WATER, 120), (FOOD, 300)])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_deadline(lab, device, limit, offset):
    lab.switch("U1", 0)
    data = lab.payload(device)
    first = lab.start(data).json()
    lab.seconds = 10
    assert lab.start(data).json() == first
    lab.seconds = limit + offset
    assert lab.finish(data).status_code == (201 if offset < 0 else 409)
    assert len(lab.web("U1", "/records").json()) == int(offset < 0)
    assert lab.switch("U2", 1).status_code == 200


def test_cancel_race(lab):
    lab.switch("U1", 0)
    data = lab.payload(FOOD)
    lab.start(data)
    a, b = race(lambda: lab.finish(data), lambda: lab.finish(data, None))
    assert (a.status_code, b.status_code) in [(201, 409), (409, 200)]
    assert len(lab.web("U1", "/records").json()) == int(a.status_code == 201)


def test_rollback(lab):
    def fail():
        raise OSError()
    lab.switch("U1", 0)
    data = lab.payload(WATER)
    lab.start(data)
    lab.app.state.before_commit = fail
    assert lab.finish(data).status_code == 503
    lab.app.state.before_commit = lambda: None
    assert lab.web("U1", "/records").json() == []
    assert lab.finish(data).status_code == 201
    lab.app.state.before_commit = fail
    assert lab.switch("U2", 1).status_code == 503
    lab.app.state.before_commit = lambda: None
    assert lab.web("U1").json()["active_user"]["is_self"]


def test_auth_and_missing_start(lab):
    body = dict(request_id=str(uuid4()), expected_version=0)
    assert lab.c.post(BASE + "/switch", json=body).status_code == 401
    assert lab.c.post(BASE + "/switch", json=body, headers={"X-Mock-User":"U1"}).status_code == 403
    assert lab.switch("U4", 0).status_code == 403
    assert lab.web("U1", "/switch", dict(body, user_id="U3")).status_code == 422
    assert lab.binding(WATER)["state"] == "unbound"
    lab.switch("U1", 0)
    data = lab.payload(WATER)
    assert lab.finish(data).status_code == 409
    assert lab.start(data).status_code == 409
    assert lab.web("U1", "/records").json() == []


def test_quarantine_replay_and_device_scope(lab):
    lab.switch("U1", 0)
    data = lab.payload(FOOD)
    for _ in range(2):
        assert lab.finish(data).status_code == 409
    assert len(lab.app.state.data["quarantine"]) == 1
    data = lab.payload(WATER)
    assert lab.c.post(EVENTS + "/start", json=data, headers={"X-Mock-Device": FOOD}).status_code == 401
    lab.start(data)
    path = EVENTS + "/" + data["event_id"]
    assert lab.c.get(path, headers={"X-Mock-Device": FOOD}).status_code == 404
    assert "owner" not in lab.c.get(path, headers={"X-Mock-Device": WATER}).json()
    assert lab.finish(data, 501).status_code == 422
    lab.seconds = 120
    assert lab.switch("U2", 1).status_code == 200
    assert lab.finish(data).status_code == 409
    assert lab.web("U2", "/records").json() == []


def test_device_retries_and_same_scale_busy(lab):
    lab.switch("U1", 0)
    event = lab.payload(FOOD)
    assert lab.start(event).status_code == 201
    assert lab.start(lab.payload(FOOD)).json()["error"]["code"] == "MEASUREMENT_IN_PROGRESS"
    assert lab.start(dict(event, expected_version=0)).status_code == 409
    assert lab.switch("U1", 1).json()["outcome"] == "unchanged"
    assert lab.switch("U1", 1, path="/release").status_code == 409
    assert lab.finish(event, None).status_code == 200
    assert lab.finish(event).status_code == 409


def test_csrf_and_request_identity(lab):
    rid = str(uuid4())
    for origin, token in [("https://example.invalid", "mock-U1"),
                          ("http://127.0.0.1:18084", "mock-U2")]:
        response = lab.c.post(BASE + "/switch", headers={
            "Origin": origin, "X-Mock-User": "U1", "X-CSRF-Token": token
        }, json={"expected_version": 0, "request_id": rid})
        assert response.status_code == 403
    assert lab.switch("U1", 0, rid).status_code == 200
    assert lab.switch("U1", 0, rid, "/release").status_code == 409
    assert lab.binding(WATER)["session_version"] == 1


def test_lost_start_recovered_by_get(lab):
    lab.switch("U1", 0)
    event = lab.payload(WATER)
    lab.start(event)
    url = EVENTS + "/" + event["event_id"]
    headers = {"X-Mock-Device": WATER}
    assert lab.c.get(url, headers=headers).json()["state"] == "collecting"
    lab.seconds = 120
    assert lab.c.get(url, headers=headers).json()["state"] == "expired"
    assert lab.switch("U2", 1).status_code == 200
    assert lab.start(event).json()["state"] == "expired"
    assert lab.finish(event).status_code == 409


def test_parallel_same_request(lab):
    rid = str(uuid4())
    results = race(*(lambda: lab.switch("U1", 0, rid) for _ in range(4)))
    assert all(r.status_code == 200 and r.json() == results[0].json() for r in results)
    assert len(lab.app.state.data["history"]) == 1
