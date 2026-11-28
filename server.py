#!/usr/bin/env python3
"""taiguan server-authoritative game server (ali-gz).

Two phones are thin clients: they only send key input {l,r,j} and render
the state the server broadcasts. ALL physics runs here, 60 ticks/sec.
Transport: WebSocket, bound to 127.0.0.1:8765, exposed through nginx
location /taiguan/ws/ on port 80 (the only web port open in the SG).

Protocol (JSON text frames):
  client -> server:
    {"t":"create"}                  -> {"t":"created","code":"AB123"}
    {"t":"join","code":"AB123"}     -> {"t":"joined","player":1,"code":"AB123"}
                                       or {"t":"error","msg":"..."}
    {"t":"input","i":{"l":bool,"r":bool,"j":bool}}
    {"t":"start"}   (host / player 0 only, 2 players present)
    {"t":"reset"}   (either player)
    {"t":"ping","ts":123}           -> {"t":"pong","ts":123}
  server -> client:
    {"t":"peer_joined"}  {"t":"peer_left"}  {"t":"started"}  {"t":"reset"}
    {"t":"state","s":{b0:[x,h,ground,face,moving], b1:[...],
                      c:corpse, ti:tilt, tm:time, ph:phase, why:failWhy,
                      ya:[x,h,1|0], bf:buff_seconds_left}}
    broadcast at 30 Hz; simulation at 60 Hz with fixed dt=1/60.

Level design (2026-11-08 fix): every gap lands on the SAME height as its
take-off, and every step-up happens on flat ground with NO gap next to it.
The old level combined step-ups with gaps, which forced staggered solo
jumps, huge tilt and corpse slide -- the second/third pits were effectively
impassable even for a perfect bot. Difficulty is gentler now: the corpse
slides slower and settles faster, the flip limit is higher, jumps are a
little higher, and landing steadies the corpse.

Hidden feature: a golden "雅" floats in the air at random spots. Touch it
and both bearers get 2 seconds of invincible fast flight (no fails, 1.8x
speed, they hover over pits). It is deliberately not explained in the UI.
"""
import asyncio
import json
import math
import random
import time

import websockets

HOST = "127.0.0.1"
PORT = 8765
TICK_DT = 1.0 / 60.0
BROADCAST_EVERY_TICKS = 2          # 60/2 = 30 Hz (was 20 Hz: joiner stutter)
ROOM_IDLE_TIMEOUT = 600            # seconds, 1-player room with no activity
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# --- level: gaps are flat, steps are gap-free --------------------------------
# (x, width, top) -- top is the height of the platform surface
PLATS = [
    (-200, 920, 0),    # -200..720
    (790, 420, 0),     # 790..1210   gap 1: 720-790, flat
    (1210, 630, 55),   # 1210..1840  step up 55 at 1210, no gap
    (1840, 380, 0),    # 1840..2220  step down at 1840
    (2290, 310, 0),    # 2290..2600  gap 2: 2220-2290, flat
    (2600, 370, 55),   # 2600..2970  step up 55 at 2600, no gap
    (3040, 260, 55),   # 3040..3300  gap 3: 2970-3040, flat
    (3300, 900, 55),   # 3300..4200  run to the gate
]
GATE_X = 3980
WORLD_END = 4200
GRAV = 2100.0
SPEED = 265.0
JUMP = 900.0            # was 840: a little higher, more forgiving
COFFIN_LEN = 195.0
CORPSE_ACC = 1.1        # was 2.6: the corpse slides much slower now
CORPSE_DAMP = 0.30      # was 0.55: the corpse settles faster
CORPSE_FAIL = 1.15      # was 1.0
CORPSE_WARN = 0.85      # was 0.72
TILT_FAIL = 1.30        # was 1.05
BUFF_SPEED = 1.8
BUFF_TIME = 2.0         # seconds of invincible fast flight from 雅


def ground_at(x):
    for (px, w, top) in PLATS:
        if px <= x <= px + w:
            return float(top)
    return float("-inf")


# --- game state ------------------------------------------------------------
def new_bearer(x):
    return {"x": float(x), "h": 0.0, "vh": 0.0, "ground": True,
            "face": 1, "moving": False}


def new_state():
    return {
        "phase": "ready",  # ready | play | fail | win
        "b": [new_bearer(210), new_bearer(210 + COFFIN_LEN)],
        "corpse": 0.0, "corpseV": 0.0,
        "tilt": 0.0, "time": 0.0, "failWhy": "",
        "buff_until": 0.0,
        "ya": {"x": 0.0, "h": 0.0, "active": False, "next": 3.0},
    }


def step_bearer(b, inp, dt, speed=SPEED, fly=False):
    """Returns 'pit' if the bearer fell into a gap, else None.
    fly=True (雅 buff): the bearer hovers instead of falling."""
    direction = (1 if inp.get("r") else 0) - (1 if inp.get("l") else 0)
    b["moving"] = direction != 0 and (b["ground"] or fly)
    if direction != 0:
        b["face"] = direction
    if direction != 0:
        nx = b["x"] + direction * speed * dt
        g_ahead = ground_at(nx + direction * 14)
        if not (g_ahead > b["h"] + 16):
            b["x"] = nx
    if fly:
        # Hover: rise to ~120 above the ground (or hold height over a pit).
        b["ground"] = False
        b["vh"] = 0.0
        g = ground_at(b["x"])
        target = g + 120.0 if g != float("-inf") else b["h"]
        b["h"] += (target - b["h"]) * min(1.0, dt * 6)
        b["x"] = max(-60.0, min(b["x"], float(WORLD_END)))
        return None
    if inp.get("j") and b["ground"]:
        b["vh"] = JUMP
        b["ground"] = False
    if not b["ground"]:
        prev_h = b["h"]
        b["vh"] -= GRAV * dt
        b["h"] += b["vh"] * dt
        g = ground_at(b["x"])
        if b["vh"] <= 0 and prev_h >= g and b["h"] <= g:
            b["h"] = g
            b["vh"] = 0.0
            b["ground"] = True
        if b["h"] < -320:
            return "pit"
    else:
        g2 = ground_at(b["x"])
        if g2 == float("-inf"):
            b["ground"] = False
            b["vh"] = 0.0
        elif g2 < b["h"]:
            b["ground"] = False
            b["vh"] = 0.0
        else:
            b["h"] = g2
    b["x"] = max(-60.0, min(b["x"], float(WORLD_END)))
    return None


def simulate(st, in0, in1, dt):
    """Advance one tick. Mutates st; sets phase to fail/win when decided."""
    if st["phase"] != "play":
        return
    st["time"] += dt
    buff = st["time"] < st["buff_until"]
    speed = SPEED * (BUFF_SPEED if buff else 1.0)
    prev_ground = [st["b"][0]["ground"], st["b"][1]["ground"]]

    if step_bearer(st["b"][0], in0, dt, speed, buff) == "pit":
        st["phase"] = "fail"
        st["failWhy"] = "后位抬棺人掉进了坑里。两人一具棺材，谁都不能少。"
        return
    if step_bearer(st["b"][1], in1, dt, speed, buff) == "pit":
        st["phase"] = "fail"
        st["failWhy"] = "前位抬棺人掉进了坑里。两人一具棺材，谁都不能少。"
        return
    b0, b1 = st["b"]
    gap = b1["x"] - b0["x"]
    if gap > COFFIN_LEN + 26:
        pull = (gap - COFFIN_LEN - 26) / 2
        b0["x"] += pull
        b1["x"] -= pull
    if gap < COFFIN_LEN - 70:
        push = (COFFIN_LEN - 70 - gap) / 2
        b0["x"] -= push
        b1["x"] += push
    sh0 = b0["h"] + 150
    sh1 = b1["h"] + 150
    ang = math.atan2(sh0 - sh1, max(60.0, b1["x"] - b0["x"]))
    st["tilt"] = ang

    # Landing steadies the corpse a little.
    for i in (0, 1):
        if not prev_ground[i] and st["b"][i]["ground"]:
            st["corpseV"] *= 0.6

    if buff:
        # Invincible: the corpse drifts back to the middle, no fail checks.
        st["corpseV"] = 0.0
        st["corpse"] += (0.0 - st["corpse"]) * min(1.0, dt * 8)
    else:
        if abs(ang) > TILT_FAIL:
            st["phase"] = "fail"
            st["failWhy"] = "棺材翻了个底朝天。步调差太多，棺材撑不住这样的倾斜。"
            return
        acc = math.sin(ang) * CORPSE_ACC
        st["corpseV"] += acc * dt
        st["corpseV"] *= math.pow(CORPSE_DAMP, dt)
        st["corpse"] += st["corpseV"] * dt
        if abs(st["corpse"]) > CORPSE_FAIL:
            st["phase"] = "fail"
            side = "后面" if st["corpse"] > 0 else "前面"
            st["failWhy"] = ("棺材上那位从%s滑了下去。棺材一歪，他就往低处滑——"
                             "跳台阶、过断口时务必两人同时起跳。" % side)
            return

    # --- 雅 pickup ---------------------------------------------------------
    ya = st["ya"]
    mid = (b0["x"] + b1["x"]) / 2
    if not ya["active"] and st["time"] >= ya["next"]:
        x = min(mid + random.uniform(350, 800), 3900.0)
        while ground_at(x) == float("-inf") and x < 3950:
            x += 40
        ya["x"] = x
        ya["h"] = ground_at(x) + random.uniform(130, 210)
        ya["active"] = True
    if ya["active"]:
        if mid > ya["x"] + 200:
            ya["active"] = False
            ya["next"] = st["time"] + random.uniform(6, 12)
        else:
            for b in (b0, b1):
                dx = b["x"] - ya["x"]
                dy = (b["h"] + 75) - ya["h"]
                if dx * dx + dy * dy < 75 * 75:
                    ya["active"] = False
                    ya["next"] = st["time"] + random.uniform(9, 15)
                    st["buff_until"] = st["time"] + BUFF_TIME
                    break
            else:
                cmidx = mid - ya["x"]
                cmidy = ((sh0 + sh1) / 2 - 8) - ya["h"]
                if cmidx * cmidx + cmidy * cmidy < 85 * 85:
                    ya["active"] = False
                    ya["next"] = st["time"] + random.uniform(9, 15)
                    st["buff_until"] = st["time"] + BUFF_TIME

    if b0["x"] > GATE_X and b1["x"] > GATE_X:
        st["phase"] = "win"


def snapshot(st):
    def pack(b):
        return [round(b["x"], 2), round(b["h"], 2), b["ground"],
                b["face"], b["moving"]]
    ya = st["ya"]
    return {"b0": pack(st["b"][0]), "b1": pack(st["b"][1]),
            "c": round(st["corpse"], 4), "ti": round(st["tilt"], 4),
            "tm": round(st["time"], 2), "ph": st["phase"],
            "why": st["failWhy"],
            "ya": [round(ya["x"], 1), round(ya["h"], 1),
                   1 if ya["active"] else 0],
            "bf": round(max(0.0, st["buff_until"] - st["time"]), 2)}


# --- rooms -----------------------------------------------------------------
class Room:
    def __init__(self, code):
        self.code = code
        self.state = new_state()
        self.players = [None, None]      # websockets, index = player 0/1
        self.inputs = [{"l": False, "r": False, "j": False},
                       {"l": False, "r": False, "j": False}]
        self.last_active = time.time()
        self.tick_count = 0

    def touch(self):
        self.last_active = time.time()

    async def send(self, player, msg):
        ws = self.players[player]
        if ws is not None:
            try:
                await ws.send(json.dumps(msg))
            except websockets.ConnectionClosed:
                pass

    async def broadcast(self, msg):
        for p in (0, 1):
            await self.send(p, msg)

    async def broadcast_state(self):
        await self.broadcast({"t": "state", "s": snapshot(self.state)})


ROOMS = {}   # code -> Room


def make_code():
    while True:
        code = "".join(random.choice(CODE_CHARS) for _ in range(5))
        if code not in ROOMS:
            return code


async def close_room(room, notify=True):
    ROOMS.pop(room.code, None)
    if notify:
        for p in (0, 1):
            ws = room.players[p]
            if ws is not None:
                try:
                    await ws.send(json.dumps({"t": "peer_left"}))
                    await ws.close()
                except websockets.ConnectionClosed:
                    pass


# --- connection handler ----------------------------------------------------
async def handler(ws, path=None):
    room = None
    player = None
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):
                continue
            # A frame may be valid JSON yet not a JSON object (e.g. "[1,2]" or
            # "null"). Calling .get() on it would raise AttributeError and kill
            # this connection -- which in turn tears down the paired player's
            # socket via the finally block below. Ignore such frames instead.
            if not isinstance(msg, dict):
                continue
            t = msg.get("t")
            if t == "create":
                if room is not None:
                    continue
                code = make_code()
                room = Room(code)
                ROOMS[code] = room
                player = 0
                room.players[0] = ws
                room.touch()
                await ws.send(json.dumps({"t": "created", "code": code}))
            elif t == "join":
                if room is not None:
                    continue
                code = str(msg.get("code", "")).strip().upper()
                target = ROOMS.get(code)
                if target is None:
                    await ws.send(json.dumps({"t": "error",
                                              "msg": "找不到这个房间，确认房间码没输错、房主还开着页面。"}))
                elif target.players[1] is not None:
                    await ws.send(json.dumps({"t": "error",
                                              "msg": "这个房间已经满了（两个人）。"}))
                else:
                    room, player = target, 1
                    room.players[1] = ws
                    room.touch()
                    await ws.send(json.dumps({"t": "joined", "player": 1,
                                              "code": code}))
                    await room.send(0, {"t": "peer_joined"})
                    await room.broadcast_state()
            elif t == "input":
                if room is None:
                    continue
                # "i" must be a JSON object; a string/number/list here would
                # raise AttributeError on i.get() and crash the handler (and
                # with it both players). Fall back to neutral input instead.
                i = msg.get("i")
                if not isinstance(i, dict):
                    i = {}
                room.inputs[player] = {"l": bool(i.get("l")),
                                       "r": bool(i.get("r")),
                                       "j": bool(i.get("j"))}
                room.touch()
            elif t == "start":
                if room is None or player != 0:
                    continue
                if room.players[1] is None:
                    await ws.send(json.dumps({"t": "error",
                                              "msg": "还没人加入，等对方进来再开始。"}))
                    continue
                room.state = new_state()
                room.state["phase"] = "play"
                room.touch()
                await room.broadcast({"t": "started"})
                await room.broadcast_state()
            elif t == "reset":
                if room is None:
                    continue
                room.state = new_state()
                room.touch()
                await room.broadcast({"t": "reset"})
                await room.broadcast_state()
            elif t == "ping":
                await ws.send(json.dumps({"t": "pong", "ts": msg.get("ts")}))
    except websockets.ConnectionClosed:
        pass
    finally:
        if room is not None and player is not None:
            room.players[player] = None
            room.inputs[player] = {"l": False, "r": False, "j": False}
            other = 1 - player
            if room.players[other] is not None:
                # The other player is still connected: close the room.
                await close_room(room)
            else:
                # Last player left: drop the room.
                ROOMS.pop(room.code, None)


# --- main loop ---------------------------------------------------------------
async def game_loop():
    while True:
        await asyncio.sleep(TICK_DT)
        now = time.time()
        for code in list(ROOMS.keys()):
            room = ROOMS.get(code)
            if room is None:
                continue
            if now - room.last_active > ROOM_IDLE_TIMEOUT:
                await close_room(room, notify=False)
                continue
            if room.players[0] is not None and room.players[1] is not None:
                if room.state["phase"] == "play":
                    simulate(room.state, room.inputs[0], room.inputs[1],
                             TICK_DT)
                room.tick_count += 1
                if room.tick_count % BROADCAST_EVERY_TICKS == 0:
                    await room.broadcast_state()


async def main():
    async with websockets.serve(handler, HOST, PORT, ping_interval=20,
                                ping_timeout=20, max_size=1 << 16):
        print("taiguan server listening on %s:%d" % (HOST, PORT), flush=True)
        await game_loop()


if __name__ == "__main__":
    asyncio.run(main())
