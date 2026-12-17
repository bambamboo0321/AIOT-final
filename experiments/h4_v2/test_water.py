from decimal import Decimal
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from .pg_fixture import cluster, connections, contend, psycopg
from .api import create_app, Jsonb

T = datetime.fromisoformat("2026-12-15T14:02:00+08:00")


def rpc(c, op, actor="worker", v=1, eid=None, seconds=0, rid=None, **extra):
    body = dict(action=op, version=v, device_id="water_scale_01", **extra)
    if eid:
        body["event_id"] = str(eid)
    return c.execute("SELECT h4_lab.operate(%s,%s,%s,%s)",
                     (actor, rid or uuid4(), Jsonb(body), T+timedelta(seconds=seconds))).fetchone()[0]


@pytest.fixture
def db(connections):
    c = connections[0]
    c.execute("TRUNCATE h4_lab.station,h4_lab.water_event,h4_lab.record,h4_lab.outbox,h4_lab.receipt")
    c.execute("INSERT INTO h4_lab.station(singleton) VALUES(true)")
    rpc(c,"switch","T1",0)
    rpc(c,"baseline",grams=450,stable=True)
    return c


@pytest.fixture
def lifted(db):
    eid = uuid4()
    assert rpc(db,"start",eid=eid)["outcome"] == "collecting"
    return eid


@pytest.mark.parametrize("after", [300,450,500])
def test_resume(db,lifted,after):
    rid = uuid4()
    for _ in range(2):
        assert rpc(db,"switch","T2",1,seconds=180,rid=rid)["version"] == 2
    assert db.execute("SELECT recipient,new_owner,event_id FROM h4_lab.outbox").fetchall() == [
        ("T1","T2",lifted)]
    assert rpc(db,"start",v=2,eid=uuid4())["outcome"] == "NO_BASELINE"
    assert rpc(db,"return",v=2,eid=lifted,stable=True,grams=50)["outcome"] == "EVENT_CONFLICT"
    assert rpc(db,"baseline",v=2,grams=90,stable=False)["outcome"] == "INVALID_SAMPLE"
    assert rpc(db,"baseline",v=2,grams=600,stable=True)["baseline_g"] == 600
    rpc(db,"switch","T1",2,seconds=4080)
    assert db.execute("SELECT count(*) FROM h4_lab.outbox WHERE recipient='T2' AND event_id IS NULL").fetchone()==(1,)
    assert rpc(db,"baseline",v=3,grams=590,stable=True)["outcome"] == "EVENT_CONFLICT"
    assert rpc(db,"return",v=1,eid=lifted,stable=True,grams=50)["outcome"] == "VERSION_CONFLICT"
    assert rpc(db,"return",v=3,eid=lifted,stable=False,grams=50)["outcome"] == "INVALID_SAMPLE"
    request = uuid4()
    for _ in range(2):
        out = rpc(db,"return",v=3,eid=lifted,stable=True,grams=after,seconds=4081,rid=request)
        assert out["baseline_g"] == after
    assert db.execute("SELECT owner,origin_version,before_g,after_g FROM h4_lab.water_event").fetchone()==("T1",1,450,after)
    records = db.execute("SELECT source_event_id,ml,status FROM h4_lab.record").fetchall()
    if after < 450:
        assert records == [(lifted,150,"pending")]
        assert rpc(db,"confirm","T2",eid=lifted)["outcome"]=="NOT_FOUND"
        assert rpc(db,"confirm","T1",eid=lifted)["outcome"]=="confirmed"
        assert rpc(db,"reject","T1",eid=lifted)["outcome"]=="EVENT_CONFLICT"
    else:
        assert not records


@pytest.mark.parametrize("paused",[True,False])
def test_reminder(db,lifted,paused):
    if paused:
        rpc(db,"switch","T2",1,seconds=100)
    for secs, count in [(599,0),(600,1),(601,1),(3600,1)]:
        rpc(db,"tick",seconds=secs)
        assert db.execute("SELECT count(*) FROM h4_lab.outbox WHERE kind='remind' AND recipient='T1'").fetchone()==(0 if paused else count,)
    assert rpc(db,"continue","T1",eid=lifted,seconds=3601)["outcome"] == ("suspended" if paused else "collecting")
    assert rpc(db,"cancel","T1",eid=lifted,seconds=3602)["outcome"]=="cancelled"
    assert not db.execute("SELECT FROM h4_lab.record").fetchall()


@pytest.mark.parametrize("tick",[True,False])
def test_day_boundary(db,lifted,tick):
    rpc(db,"switch","T2",1,seconds=5)
    day_boundary = 13*3600+58*60  # 14:02 → 04:00 Asia/Taipei
    rpc(db,"tick",seconds=day_boundary-1)
    assert db.execute("SELECT state FROM h4_lab.water_event").fetchone()==("suspended",)
    if tick:
        rpc(db,"tick",seconds=day_boundary)
    rpc(db,"switch","T1",2,seconds=day_boundary)
    assert db.execute("SELECT state FROM h4_lab.water_event").fetchone()==("incomplete",)
    assert rpc(db,"return",v=3,eid=lifted,stable=True,grams=150,seconds=day_boundary+1)["outcome"]=="EVENT_CONFLICT"
    assert not db.execute("SELECT FROM h4_lab.record").fetchall()


@pytest.mark.parametrize("start_first",[True,False])
def test_order(db,connections,start_first):
    eid=uuid4()
    def start(c):
        return rpc(c,"start",eid=eid)["outcome"]
    def switch(c):
        return rpc(c,"switch","T2",1)["outcome"]
    if start_first:
        assert contend(connections,start,switch)==("collecting","changed")
        assert db.execute("SELECT owner,state FROM h4_lab.water_event").fetchone()==("T1","suspended")
    else:
        assert contend(connections,switch,start)==("changed","VERSION_CONFLICT")
        assert not db.execute("SELECT FROM h4_lab.water_event").fetchall()


def test_http(db,cluster):
    def connect():
        return psycopg.connect(host=cluster,user="h4",dbname="postgres",port=5432)
    with TestClient(create_app(connect,{"a":"T1","b":"T2","c":"outsider"},"gateway")) as client:
        def post(key,action,**kw):
            return client.post("/h4",headers={"Authorization":"Bearer "+key},
                               json=dict(action=action,request_id=str(uuid4()),**kw))
        assert post("c","switch",version=1).status_code==403
        assert post("a","switch",version=1,owner="T2").status_code==422
        assert post("wrong","status").status_code==401
        assert post("gateway","start",device_id="fake",event_id=str(uuid4()),version=1).status_code==403
        event=str(uuid4())


@pytest.fixture
def worker(cluster, db):
    def connect():
        return psycopg.connect(host=cluster,user="h4",dbname="postgres",port=5432)
    with TestClient(create_app(connect,{"a":"T1","b":"T2"},"gateway"),
                    headers={"X-SmartIntake-Sensor-Key":"gateway"}) as client:
        yield client


DEVICE = "water_scale_01"
DEVICE_PATH = "/internal/sensor/devices/"+DEVICE
EVENTS = "/internal/sensor/events/"
NOW = T.isoformat()


def pickup(client, weight=450):
    binding = client.get(DEVICE_PATH+"/binding").json()
    return dict(event_id=str(uuid4()),device_id=DEVICE,event_type="drink_candidate",
                expected_session_id=binding["session_id"],expected_version=binding["session_version"],
                weight_before_g=weight,observed_at=NOW)


def baseline(version, weight):
    return dict(expected_version=version,weight_g=weight,observed_at=NOW,request_id=str(uuid4()))


def change(client, actor, version):
    response=client.post("/h4",headers={"Authorization":"Bearer "+actor},
                         json=dict(request_id=str(uuid4()),action="switch",version=version))
    assert response.json()["version"]==version+1


@pytest.mark.parametrize("after",[300,450,500])
def test_worker_resume(worker,db,after):
    data=pickup(worker)
    event=EVENTS+data["event_id"]
    original=worker.post(EVENTS+"start",json=data)
    assert original.status_code==201
    change(worker,"b",1)
    assert worker.post(EVENTS+"start",json=data).json()==original.json()
    state=worker.get(event).json()
    assert state["state"]=="suspended" and state["recipient_discord_id"]=="100000000000000001"
    late=dict(weight_after_g=100,observed_at=NOW)
    assert worker.post(event+"/complete",json=late).json()=={"outcome":"suspended"}
    assert worker.post(DEVICE_PATH+"/baseline",json=baseline(2,620)).json()=={"resumed":None}
    change(worker,"a",2)
    body=baseline(3,after)
    result=worker.post(DEVICE_PATH+"/baseline",json=body).json()
    assert worker.post(DEVICE_PATH+"/baseline",json=body).json()==result
    assert worker.post(event+"/complete",json=late).json()=={"outcome":"suspended"}
    assert worker.post(DEVICE_PATH+"/baseline",json=dict(body,weight_g=250)).status_code==409
    if after==300:
        assert result["resumed"]["event_id"]==data["event_id"]
        assert result["resumed"]["recipient_discord_id"]==state["recipient_discord_id"]
        assert result["resumed"]["amount_ml"]==150
    else:
        assert result=={"resumed":None}
    assert db.execute("SELECT count(*) FROM h4_lab.record").fetchone()==(int(after==300),)
    assert db.execute("SELECT baseline FROM h4_lab.station").fetchone()==(after,)


def test_first_pickup_and_auth(worker,db):
    assert worker.get(DEVICE_PATH+"/binding",headers={"X-SmartIntake-Sensor-Key":"wrong"}).status_code==403
    assert worker.get("/internal/sensor/devices/fake/binding").status_code==403
    stale=pickup(worker)
    change(worker,"b",1)
    assert worker.post(EVENTS+"start",json=stale).json()["detail"]=="VERSION_CONFLICT"
    assert worker.post(EVENTS+"start",json=pickup(worker)).json()["detail"]=="NO_BASELINE"
    assert not db.execute("SELECT FROM h4_lab.water_event").fetchall()
    assert worker.post(DEVICE_PATH+"/baseline",json=baseline(1,550)).status_code==409
    assert worker.post(DEVICE_PATH+"/baseline",json=baseline(2,550)).status_code==200
    assert worker.post(EVENTS+"start",json=pickup(worker,550)).status_code==201


@pytest.mark.parametrize("weight,reason",[(300,None),(450,"refill"),(448,"out_of_range")])
def test_direct_complete(worker,db,weight,reason):
    data=pickup(worker)
    assert worker.post(EVENTS+"start",json=data).status_code==201
    path=EVENTS+data["event_id"]+"/complete"
    body=dict(weight_after_g=weight,observed_at=NOW)
    first=worker.post(path,json=body).json()
    change(worker,"b",1)
    assert worker.post(path,json=body).json()==first
    assert worker.post(path,json=dict(body,weight_after_g=123)).status_code==409
    if reason:
        assert first==dict(outcome="no_record",reason=reason)
    else:
        assert first["amount_ml"]==150 and first["outcome"]=="pending"
        assert first["recipient_discord_id"]=="100000000000000001"
        assert first["record_id"]==str(db.execute("SELECT id FROM h4_lab.record").fetchone()[0])


@pytest.mark.parametrize("old_cup", [False, True])
def test_h4_26_worker_trace(worker, db, old_cup):
    """Synthetic Worker samples after a version change. No GPIO or real polling."""
    change(worker,"b",1)
    version=worker.get(DEVICE_PATH+"/binding").json()["session_version"]
    waiting_for_empty=old_cup
    samples=([(450,True),(0,True)] if old_cup else [])+[(320,False),(520,True)]
    for grams, stable in samples:
        if waiting_for_empty:
            if stable and grams==0:
                waiting_for_empty=False
            continue
        if stable and grams>0:
            assert worker.post(DEVICE_PATH+"/baseline",json=baseline(version,grams)).json()=={"resumed":None}
    assert db.execute("SELECT owner,baseline FROM h4_lab.station").fetchone()==("T2",520)
    assert not db.execute("SELECT FROM h4_lab.water_event").fetchall()
    assert not db.execute("SELECT FROM h4_lab.record").fetchall()
    data=pickup(worker,520)
    assert worker.post(EVENTS+"start",json=data).status_code==201
    assert db.execute("SELECT owner,before_g FROM h4_lab.water_event").fetchall()==[("T2",520)]


def test_unbound_and_repeat(worker,db):
    db.execute("UPDATE h4_lab.station SET owner=NULL,session_id=NULL,baseline=NULL,version=0")
    data=pickup(worker)
    assert worker.post(EVENTS+"start",json=data).json()["detail"]=="UNBOUND"
    change(worker,"a",0)
    assert worker.post(EVENTS+"start",json=data).json()["detail"]=="UNBOUND"
    assert worker.post(DEVICE_PATH+"/baseline",json=baseline(1,420)).status_code==200
    wrong=dict(pickup(worker),expected_session_id=str(uuid4()))
    assert worker.post(EVENTS+"start",json=wrong).json()["detail"]=="VERSION_CONFLICT"
    assert worker.post(EVENTS+"start",json=dict(wrong,weight_before_g=412)).json()["detail"]=="IDEMPOTENCY_CONFLICT"


@pytest.mark.parametrize("resume", [False, True], ids=["complete", "resume"])
@pytest.mark.parametrize("after,amount", [(790.001, None), (790, 10), (300, 500), (199, 601)])
def test_raw_delta_threshold(worker, db, resume, after, amount):
    db.execute("UPDATE h4_lab.station SET baseline=800")
    data = pickup(worker, 800)
    assert worker.post(EVENTS+"start", json=data).status_code == 201
    if resume:
        change(worker, "b", 1)
        change(worker, "a", 2)
        path, body = DEVICE_PATH+"/baseline", baseline(3, after)
    else:
        path = EVENTS+data["event_id"]+"/complete"
        body = dict(weight_after_g=after, observed_at=NOW)
    result = worker.post(path, json=body).raise_for_status().json()
    assert worker.post(path, json=body).json() == result
    if amount is None:
        assert result == ({"resumed": None} if resume else
                          {"outcome": "no_record", "reason": "out_of_range"})
    else:
        record = result["resumed"] if resume else result
        assert record["amount_ml"] == amount
        assert record["recipient_discord_id"] == "100000000000000001"
    rows = db.execute("SELECT ml,status FROM h4_lab.record").fetchall()
    assert rows == ([] if amount is None else [(amount, "pending")])
    assert db.execute("SELECT baseline FROM h4_lab.station").fetchone() == (Decimal(str(after)),)


@pytest.mark.parametrize("key", [None, "", "wrong"])
def test_all_sensor_routes_forbid_invalid_key(worker, db, key):
    header = "X-SmartIntake-Sensor-Key"
    data = pickup(worker)
    event = EVENTS+data["event_id"]
    del worker.headers[header]
    headers = {} if key is None else {header: key}
    for method, path, body in [
        ("GET", DEVICE_PATH+"/binding", None),
        ("POST", EVENTS+"start", data),
        ("POST", event+"/complete", dict(weight_after_g=300, observed_at=NOW)),
        ("POST", DEVICE_PATH+"/baseline", baseline(1, 300)),
        ("GET", event, None),
    ]:
        response = worker.request(method, path, headers=headers, json=body)
        assert response.status_code == 403 and response.json() == {"detail": "Forbidden"}
    assert not db.execute("SELECT FROM h4_lab.water_event").fetchall()
