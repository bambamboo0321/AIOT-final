from datetime import datetime, timedelta, timezone

import pytest

from .discord_sim import Simulator
from .service import WATER
from .test_service import Lab


@pytest.fixture
def sim():
    clock = [datetime(2026, 12, 15, tzinfo=timezone.utc)]
    bot = Simulator(lambda: clock[0])
    bot.advance = lambda seconds: clock.__setitem__(0, clock[0]+timedelta(seconds=seconds))
    with bot.client:
        yield bot


def prompt(sim, actor):
    return "confirm " + sim.send(actor, "/switch-user").split()[-1]


def test_three_actors_and_replay(sim):
    assert "未綁定" in sim.send("U1", "/scale-status")
    first = prompt(sim, "U1")
    assert sim.send("U2", first) == "FORBIDDEN"
    assert "changed v1" in sim.send("U1", first)
    assert "unchanged v1" in sim.send("U1", prompt(sim, "U1"))
    for user in ["U2", "U3"]:
        sim.send(user, prompt(sim, user))
    assert "共用 U3 · v3" in sim.send("U1", first)
    assert "共用 U3 · v3" in sim.send("U2", "/scale-status")


def test_stale_and_expired(sim):
    old = prompt(sim, "U1")
    sim.send("U2", prompt(sim, "U2"))
    assert "VERSION_CONFLICT" in sim.send("U1", old)
    new = prompt(sim, "U1")
    sim.advance(60)
    assert sim.send("U1", new) == "EXPIRED_BUTTON"
    assert "共用 U2 · v1" in sim.send("U3", "/scale-status")


def test_signed_interactions(sim):
    packet = sim.packet("U1", "/switch-user")
    receive = sim.receiver.receive
    assert receive(*packet) == receive(*packet)
    ts, raw, sig = packet
    assert receive(ts, raw+b" ", sig) == "INVALID_INTERACTION"
    assert receive(ts, raw, "") == "INVALID_INTERACTION"
    assert sim.send("U4", "/switch-user") == "FORBIDDEN"
    assert sim.send("U1", "/switch-user U2") == "INVALID_COMMAND"
    sim.advance(61)
    assert receive(*packet) == "EXPIRED_INTERACTION"


def test_busy_then_new_request(sim):
    sim.send("U1", prompt(sim, "U1"))
    lab = Lab()
    lab.c = sim.client
    data = lab.payload(WATER)
    assert lab.start(data).status_code == 201
    old = prompt(sim, "U2")
    assert "MEASUREMENT_IN_PROGRESS" in sim.send("U2", old)
    assert lab.finish(data).status_code == 201
    assert "MEASUREMENT_IN_PROGRESS" in sim.send("U2", old)
    assert "changed v2" in sim.send("U2", prompt(sim, "U2"))
    assert lab.web("U2", "/records").json() == []
    assert len(lab.web("U1", "/records").json()) == 1
