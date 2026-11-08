#!/usr/bin/env python3
"""End-to-end test of the taiguan server v2, run ON ali-gz.
Two simulated phone clients connect through nginx (public IP),
create/join a room, start, and walk together all the way to the gate.
Checks: guest cannot start, both clients see identical state, state
arrives at ~30 Hz, the level is passable to WIN, reset works, and the
server snapshot carries the 雅 pickup + buff fields.
"""
import asyncio
import json
import time

import websockets

URI = "ws://8.138.204.11/taiguan/ws/"  # public IP so Host hits the fanzha80 block

PLATS = [(-200, 920, 0), (790, 420, 0), (1210, 630, 55), (1840, 380, 0),
         (2290, 310, 0), (2600, 370, 55), (3040, 260, 55), (3300, 900, 55)]


def ground_at(x):
    for (px, w, top) in PLATS:
        if px <= x <= px + w:
            return top
    return None


class Client:
    def __init__(self):
        self.ws = None
        self.states = []
        self.events = []
        self._task = None

    async def connect(self):
        self.ws = await websockets.connect(URI)
        self._task = asyncio.create_task(self._recv())

    async def _recv(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if msg.get("t") == "state":
                    self.states.append(msg["s"])
                else:
                    self.events.append(msg)
        except websockets.ConnectionClosed:
            pass

    async def send(self, obj):
        await self.ws.send(json.dumps(obj))

    async def wait_event(self, t, timeout=10):
        for _ in range(int(timeout * 20)):
            for e in self.events:
                if e.get("t") == t:
                    return e
            await asyncio.sleep(0.05)
        raise TimeoutError("no event %s, got %s" % (t, self.events))

    def last_state(self):
        return self.states[-1] if self.states else None


async def main():
    a, b = Client(), Client()
    await a.connect()
    await b.connect()
    await a.send({"t": "create"})
    created = await a.wait_event("created")
    code = created["code"]
    print("room code:", code)
    assert len(code) == 5
    await b.send({"t": "join", "code": code})
    joined = await b.wait_event("joined")
    assert joined["player"] == 1, joined
    await a.wait_event("peer_joined")
    print("join ok: A=host(player 0), B=guest(player 1)")

    # Guest tries to start: server must ignore (only host starts).
    await b.send({"t": "start"})
    await asyncio.sleep(0.5)
    s = a.last_state()
    assert s is None or s["ph"] != "play", "guest must not be able to start"
    print("guest start correctly ignored")

    # Ping/pong RTT (the client shows this number in the game).
    t0 = time.time()
    await a.send({"t": "ping", "ts": int(t0 * 1000)})
    pong = await a.wait_event("pong")
    print("ping/pong ok, server RTT ~%dms" % int((time.time() - t0) * 1000))

    await a.send({"t": "start"})
    await a.wait_event("started")
    await asyncio.sleep(0.3)
    s = a.last_state()
    assert s and s["ph"] == "play", s
    assert "ya" in s and "bf" in s, s
    print("started, phase=play, snapshot has ya/bf fields")

    # Walk together to the gate. Each player jumps at THEIR OWN bearer's
    # edge (like a human would): a shared jump makes the trailing bearer
    # land inside the gap, because the two are 195px apart and a jump
    # carries ~227px. Per-player timing is the intended way to play.
    jump_until = [-1.0, -1.0]
    states_before = len(a.states)
    t_start = time.time()
    saw_ya = False
    won = False
    while time.time() - t_start < 60:
        now = time.time()
        s = a.last_state()
        if not s:
            await asyncio.sleep(0.05)
            continue
        if s["ya"][2] == 1:
            saw_ya = True
        if s["ph"] == "win":
            won = True
            break
        if s["ph"] == "fail":
            raise AssertionError("failed mid-run: %s at %s" % (s["why"], s))
        jumps = [False, False]
        for i, (bx, bh, grounded) in enumerate(
                ((s["b0"][0], s["b0"][1], s["b0"][2]),
                 (s["b1"][0], s["b1"][1], s["b1"][2]))):
            if grounded:
                g = ground_at(bx + 46)
                if g is None or g > bh + 16:
                    if now >= jump_until[i]:
                        jump_until[i] = now + 0.15
            jumps[i] = now < jump_until[i]
        await a.send({"t": "input", "i": {"l": False, "r": True, "j": jumps[0]}})
        await b.send({"t": "input", "i": {"l": False, "r": True, "j": jumps[1]}})
        await asyncio.sleep(0.05)
    elapsed = time.time() - t_start
    rate = (len(a.states) - states_before) / elapsed
    sa, sb = a.last_state(), b.last_state()
    print("walked %.1fs: A sees b0.x=%.0f b1.x=%.0f ph=%s | B sees b0.x=%.0f b1.x=%.0f ph=%s"
          % (elapsed, sa["b0"][0], sa["b1"][0], sa["ph"], sb["b0"][0], sb["b1"][0], sb["ph"]))
    print("state rate: %.1f Hz (target ~30)" % rate)
    print("saw 雅 pickup active during the run:", saw_ya)
    assert won, "did not reach the gate (win) within 60s"
    assert abs(sa["b0"][0] - sb["b0"][0]) < 30, "clients out of sync"
    assert rate >= 25, "state rate too low: %.1f Hz" % rate
    assert saw_ya, "no 雅 pickup spawned during the run"
    print("WIN: level is passable end to end, clients in sync, 30Hz, 雅 spawns")

    # Reset returns both to ready.
    await a.send({"t": "reset"})
    await asyncio.sleep(0.5)
    s = a.last_state()
    assert s and s["ph"] == "ready" and abs(s["b0"][0] - 210) < 1, s
    print("reset ok")
    await a.ws.close()
    await b.ws.close()
    print("ALL TESTS PASSED")


asyncio.run(main())
