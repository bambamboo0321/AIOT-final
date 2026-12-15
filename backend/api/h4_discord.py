"""Internal H4 API for a single isolated test station, using the H4 draft schema."""
import os
import secrets
import json
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Interaction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discord_user_id: str = Field(pattern=r"^[0-9]{17,20}$")
    interaction_id: str = Field(pattern=r"^[0-9]{17,20}$")
    action: Literal["switch-user", "scale-status", "release-scale", "confirm", "cancel"]
    token: UUID | None = None


def handle(conn, station, actor, names, data):
    # One station lock orders the prompt, its consumption and the binding snapshot.
    row = conn.execute("SELECT version FROM h4_demo.station WHERE id=%s FOR UPDATE",
                       (station,)).fetchone()
    if not row or not conn.execute(
        "SELECT 1 FROM h4_demo.member WHERE station_id=%s AND actor=%s",
        (station, actor)).fetchone():
        raise HTTPException(403)
    version = row[0]

    def binding():
        owner, busy = conn.execute("""
            SELECT (SELECT actor FROM h4_demo.session WHERE station_id=%s AND ended_at IS NULL),
                   EXISTS(SELECT FROM h4_demo.event WHERE station_id=%s
                          AND state='collecting' AND expires_at>clock_timestamp())
        """, (station, station)).fetchone()
        return dict(version=version, owner=names.get(owner, "其他成員") if owner else None, busy=busy)

    if data.action == "scale-status":
        return dict(outcome="status", binding=binding())
    if data.action in ("switch-user", "release-scale"):
        state = binding()
        if data.action == "release-scale" and not conn.execute(
            "SELECT 1 FROM h4_demo.session WHERE station_id=%s AND actor=%s AND ended_at IS NULL",
            (station, actor)
        ).fetchone():
            raise HTTPException(403)
        conn.execute("""INSERT INTO h4_demo.discord_prompt
            (interaction_id,station_id,actor,action,version) VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (interaction_id) DO NOTHING""",
            (data.interaction_id, station, actor, data.action, version))
        prompt = conn.execute("""SELECT token FROM h4_demo.discord_prompt
            WHERE interaction_id=%s AND station_id=%s AND actor=%s AND action=%s
            AND version=%s AND result IS NULL AND expires_at>clock_timestamp()""",
            (data.interaction_id, station, actor, data.action, version)).fetchone()
        if not prompt:
            raise HTTPException(409)
        return dict(outcome="prompt", token=str(prompt[0]), action=data.action, binding=state)
    prompt = conn.execute("""SELECT action,version,result,expires_at<=clock_timestamp()
        FROM h4_demo.discord_prompt WHERE token=%s AND station_id=%s AND actor=%s FOR UPDATE""",
        (data.token, station, actor)).fetchone()
    if not prompt:
        raise HTTPException(404)
    action, expected, result, expired = prompt
    if not result:
        if expired:
            result = "expired"
        elif data.action == "cancel":
            result = "cancelled"
        else:
            reply = conn.execute("SELECT h4_demo.change_binding(%s,%s,%s,%s,%s)",
                                 (station, actor, expected, data.token, action == "release-scale")).fetchone()[0]
            result = reply["outcome"]
            version = reply["version"]
        conn.execute("UPDATE h4_demo.discord_prompt SET result=%s WHERE token=%s",
                     (result, data.token))
    return dict(outcome=result, binding=binding())


def create_app(connect, station, members, key):
    if not key or not members or len(set(members.values())) != len(members):
        raise ValueError("Require a key and distinct member UUIDs")
    app = FastAPI(title="SmartIntake H4 test API")
    names = {user: f"U{i}" for i, user in enumerate(members.values(), 1)}

    @app.post("/internal/discord/h4")
    def interact(data: Interaction, x_smartintake_internal_key: str = Header(default="")):
        if not secrets.compare_digest(key, x_smartintake_internal_key):
            raise HTTPException(403)
        actor = members.get(data.discord_user_id)
        if not actor:
            raise HTTPException(403)
        try:
            with connect() as conn, conn.transaction():
                conn.execute("SET LOCAL lock_timeout = '750ms'")
                conn.execute("SET LOCAL statement_timeout = '1200ms'")
                return handle(conn, station, actor, names, data)
        except psycopg.Error:
            raise HTTPException(503, "H4 unavailable") from None
    return app


def from_env():
    dsn = os.environ["H4_TEST_DSN"]
    members = {k: UUID(v) for k, v in json.loads(os.environ["H4_TEST_MEMBERS"]).items()}
    return create_app(lambda: psycopg.connect(dsn, connect_timeout=2),
                      UUID(os.environ["H4_STATION_ID"]), members, os.environ["H4_INTERNAL_KEY"])
