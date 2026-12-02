#!/usr/bin/env python3
"""Headless checks for Hide the Spoon (spoon.py, route.py).

* route.py: walking distances are sane (straight in an open room, round
  through the doors when a wall is in the way, up the stairs, symmetric,
  every room reachable).
* the hot / cold grading.
* a computer-hides game played through zen.App with a synthetic Xbox pad:
  the title, the mode select, a checkpoint walking towards the spoon
  (Warmer / Hot), one walking away (Colder / Freezing), a check that doesn't
  count, "Not here", then walking up to it and picking it up (the win).
* a player-hides game on the keyboard: look away, the hider walks to another
  room and drops it, the handover, then all five checkpoints used, the last
  chance runs out and the camera reveals the spoon.

The player is walked by an autopilot on the real tank controls (turn a
quarter, walk forward), following the route map, so doorways and stairs are
crossed exactly as a player would.

    SDL_VIDEODRIVER=dummy python3 spoon_test.py [shots_dir]
"""
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import pygame  # noqa: E402

import dog as dogmod  # noqa: E402
import game  # noqa: E402
import house  # noqa: E402
import pads  # noqa: E402
import route  # noqa: E402
import screenfit  # noqa: E402
import spoon as spoonmod  # noqa: E402
import zen  # noqa: E402
import zenbuild  # noqa: E402

SHOTS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "shots", "spoon")
FAIL = []
DT = 1 / 60


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAIL.append(what)


def shot(app, name):
    os.makedirs(SHOTS, exist_ok=True)
    pygame.image.save(app.surf, os.path.join(SHOTS, name))


def key(k):
    return pygame.event.Event(pygame.KEYDOWN, key=k)


def btn(pad, b, down=True):
    t = pygame.CONTROLLERBUTTONDOWN if down else pygame.CONTROLLERBUTTONUP
    return pygame.event.Event(t, instance_id=pad.instance_id, button=b)


def press(app, pad, b):
    app.frame(DT, [btn(pad, b)])
    app.frame(DT, [btn(pad, b, False)])


def run(app, n=1, events=()):
    app.frame(DT, list(events))
    for _ in range(n - 1):
        app.frame(DT, [])


# ------------------------------------------------------------------ route
def route_checks():
    rm = route.shared()
    hall = rm.field("hall", 2.5, 1.0)
    d = rm.dist(hall, "hall", 2.5, 6.0)
    check(abs(d - 5.0) < 0.4, f"open hall: 5 tiles straight is about 5 by route ({d:.2f})")
    # Utility and the Office share a wall: the route goes round by the Boot Room
    a = ("utility", 3.0, 3.0)
    b = ("office", 1.5, 3.0)
    straight = math.dist(house.house_xy(*a), house.house_xy(*b))
    fa = rm.field(*a)
    dab = rm.dist(fa, *b)
    check(dab > 2 * straight and dab < 15, f"Utility -> Office through the Boot Room ({dab:.1f}) not through "
                                           f"the wall ({straight:.1f})")
    dba = rm.dist(rm.field(*b), *a)
    check(abs(dab - dba) < 0.3, f"route is symmetric ({dab:.2f} vs {dba:.2f})")
    # Archie's room is above the Kitchen: the route has to use the stairs
    up = ("archie", 3.0, 3.5)
    kd = ("kd", 9.0, 3.0)
    dk = rm.dist(rm.field(*up), *kd)
    hk = math.dist(house.house_xy(*up), house.house_xy(*kd))
    check(dk > route.STAIR_COST + 5 and dk > 3 * hk, f"Archie's room -> Kitchen via the stairs ({dk:.1f}, "
                                                     f"plan distance {hk:.1f})")
    # every room is reachable from the start, and a sane distance away
    start = rm.field(*spoonmod.START[:3])
    for room in house.ROOMS:
        cells = rm.reachable(start, room)
        far = max((rm.dist(start, room, x, y) for x, y in cells), default=float("inf"))
        check(cells and far < 45, f"{room}: {len(cells)} reachable spots, furthest {far:.1f} tiles")
    # triangle inequality on a few random spots
    rnd = random.Random(3)
    pts = []
    for _ in range(6):
        room = rnd.choice(sorted(house.ROOMS))
        pts.append((room, *rnd.choice(rm.reachable(start, room))))
    fields = [rm.field(*p) for p in pts]
    ok = True
    for i in range(len(pts)):
        for j in range(len(pts)):
            for k in range(len(pts)):
                if rm.dist(fields[i], *pts[k]) > rm.dist(fields[i], *pts[j]) + rm.dist(fields[j], *pts[k]) + 0.5:
                    ok = False
    check(ok, "triangle inequality holds between six random spots")
    # through a doorway vs next to it: hall <-> sitting room door
    dd = rm.dist(rm.field("hall", 0.5, 1.3), "sitting", 6.6, 1.3)
    check(dd < 2.0, f"either side of the Hall / Sitting Room doorway is close ({dd:.2f})")


def grade_checks():
    g = spoonmod.grade
    check(g(10, 5)[0] == "hot", "5 tiles closer, still far: Hot")
    check(g(4, 1)[0] == "boiling", "3 tiles closer and nearly there: Boiling")
    check(g(10, 9)[0] == "warmer", "1 tile closer: Warmer")
    check(g(10, 10.1)[0] == "same", "about the same: No Change")
    check(g(10, 11)[0] == "colder", "1 tile further: Colder")
    check(g(10, 14)[0] == "freezing", "4 tiles further: Freezing")


# ------------------------------------------------------------------ autopilot
class Pilot:
    """Tank controls towards the bottom of a route field."""

    def __init__(self, app, field):
        self.app = app
        self.rm = route.shared()
        self.field = field
        self.released = True
        self.hist = []
        self.alt = 0

    def target(self):
        g = self.app.game
        rm = self.rm
        f = self.field
        cur = rm.node_near(g.room, g.x, g.y)
        tgt = rm.nodes[cur][1:]
        for _ in range(4):
            nxt = min(rm.adj[cur], key=lambda e: f[e[0]])[0]
            if f[nxt] >= f[cur]:
                break
            if rm.nodes[nxt][0] != g.room:
                # a doorway: aim just through the middle of it; the stairs / arch: across the zone
                to = rm.nodes[nxt][0]
                for wall, a, b, (troom, *_r) in house.portals_of(g.room):
                    if troom == to:
                        return dogmod._portal_point(g.room, wall, a, b, 0.35)
                for lk in list(house.STAIR_LINKS) + list(house.ARCH_LINKS):
                    if lk["room"] == g.room and lk["dest"] == to:
                        return (lk["x0"] + lk["x1"]) / 2, (lk["y0"] + lk["y1"]) / 2
                return rm.nodes[cur][1:]
            cur = nxt
            tgt = rm.nodes[cur][1:]
        return tgt

    def __call__(self):
        g = self.app.game
        self.hist.append((g.room, round(g.x, 3), round(g.y, 3)))
        tx, ty = self.target()
        dx, dy = tx - g.x, ty - g.y
        if math.hypot(dx, dy) < 0.04:
            return 0, 0
        stuck = len(self.hist) > 30 and len(set(self.hist[-30:])) == 1
        if stuck:
            self.alt = 30                        # blocked: go along the other axis for a bit
            self.alt_x = game.DIRS[g.facing][1] != 0
            self.hist.clear()
        want_x = abs(dx) >= abs(dy)
        cur = game.DIRS[g.facing]
        if self.alt > 0:
            self.alt -= 1
            want_x = self.alt_x
            if want_x:
                want = "E" if dx > 0.02 else "W" if dx < -0.02 else ("E" if self.alt % 60 < 30 else "W")
            else:
                want = "S" if dy > 0.02 else "N" if dy < -0.02 else ("S" if self.alt % 60 < 30 else "N")
        elif cur[0] * dx + cur[1] * dy > 0.08:
            want = g.facing
        elif want_x:
            want = "E" if dx > 0 else "W"
        else:
            want = "S" if dy > 0 else "N"
        if g.facing != want:
            if self.released:
                self.released = False
                i, j = game.FACING_ORDER.index(g.facing), game.FACING_ORDER.index(want)
                return (1 if (j - i) % 4 <= 2 else -1), 0
            self.released = True
            return 0, 0
        return 0, 1


def drive(app, field, seconds, until=None):
    pilot = Pilot(app, field)
    app.game.read_input = pilot
    n = 0
    for n in range(int(seconds * 60)):
        app.frame(DT, [])
        if until and until():
            break
    app.game.read_input = lambda: (0, 0)
    return n / 60


def make_app(pad="xbox"):
    args = zen.parse_args(["--pad", pad] if pad else [])
    args.headless = True
    view = screenfit.open_display((zen.WIN_W, zen.WIN_H), fullscreen=False, headless=True)
    return zen.App(game.Game, args, view)


# ------------------------------------------------------------------ games
def computer_game():
    app = make_app("xbox")
    pad = app.pads.player(0)
    run(app, 2)
    app.frame(DT, [btn(pad, pads.DPAD_DOWN)])
    app.frame(DT, [btn(pad, pads.DPAD_DOWN, False)])
    check(app.game_choice == "spoon", "D-pad down on the title chooses Hide the Spoon")
    run(app, 2)
    shot(app, "00_title_hide_the_spoon.png")
    press(app, pad, pads.A)
    check(app.mode == "spoon" and app.spoon.phase == "select", "A starts Hide the Spoon on the mode select")
    sp = app.spoon
    sp.rng = random.Random(7)
    run(app, 3)
    shot(app, "01_mode_select.png")
    app.frame(DT, [btn(pad, pads.DPAD_RIGHT)])
    app.frame(DT, [btn(pad, pads.DPAD_RIGHT, False)])
    check(sp.sel == 1, "D-pad right picks 'A Player Hides'")
    app.frame(DT, [btn(pad, pads.DPAD_LEFT)])
    app.frame(DT, [btn(pad, pads.DPAD_LEFT, False)])
    check(sp.sel == 0, "D-pad left back to 'The Computer Hides'")
    press(app, pad, pads.A)
    check(sp.phase == "ready" and sp.spoon.room is not None, f"the computer hid the spoon "
          f"({sp.spoon.room} {sp.spoon.x:.2f},{sp.spoon.y:.2f})")
    rm = route.shared()
    d0 = rm.dist(rm.field(*spoonmod.START[:3]), sp.spoon.room, sp.spoon.x, sp.spoon.y)
    for _ in range(20):          # for the screenshots: somewhere a fair walk away
        if d0 >= 14:
            break
        sp.hide_random()
        d0 = rm.dist(rm.field(*spoonmod.START[:3]), sp.spoon.room, sp.spoon.x, sp.spoon.y)
    check(d0 >= spoonmod.MIN_START_ROUTE and d0 < float("inf"), f"reachable, {d0:.1f} tiles' walk from the start")
    run(app, 2)
    shot(app, "02_computer_ready.png")
    press(app, pad, pads.A)
    g = app.game
    check(sp.phase == "seek" and (g.room, round(g.x, 2), round(g.y, 2)) == ("hall", 1.6, 1.2),
          "seeking starts in the Hall")
    check(not sp.spoon.shown, "the spoon is not shown from the start")
    press(app, pad, pads.X)
    check(sp.left == 5 and sp.note, "a checkpoint before walking anywhere doesn't count")
    press(app, pad, pads.A)
    check(sp.phase == "seek" and sp.note and "Not here" in sp.note[0], "A far from it: 'Not here'")
    # towards the spoon (a short walk, so it reads Warmer rather than Boiling)
    drive(app, sp.field, 30, until=lambda: sp.route_now() <= d0 - 6)
    run(app, int(spoonmod.LOOKBACK_S * 60) + 10)
    t = drive(app, sp.field, 0.55)
    d_before = sp.route_now()
    press(app, pad, pads.X)
    key_ = sp.results[-1][0] if sp.results else None
    check(key_ in ("warmer", "hot", "boiling"), f"walking towards it for {t:.1f} s reads {key_}")
    run(app, 4)
    shot(app, "03_checkpoint_warmer.png")
    # stand still for the look-back, then back towards the start: away from it
    run(app, int(spoonmod.LOOKBACK_S * 60) + 10)
    t = drive(app, rm.field(*spoonmod.START[:3]), 0.55)
    press(app, pad, pads.X)
    key2 = sp.results[-1][0] if len(sp.results) == 2 else None
    check(key2 in ("colder", "freezing"), f"walking away for {t:.1f} s reads {key2} "
          f"(route {d_before:.1f} -> {sp.route_now():.1f})")
    run(app, 4)
    shot(app, "04_checkpoint_colder.png")
    check(sp.left == 3, f"two checkpoints used, {sp.left} left")
    # all the way there and pick it up
    t = drive(app, sp.field, 60, until=lambda: sp.route_now() <= 0.5)
    check(sp.route_now() <= 0.5, f"walked to the spoon in {t:.1f} s ({g.room})")
    check(sp.spoon.shown, "close up, the spoon can be seen")
    shot(app, "05_spoon_spotted.png")
    press(app, pad, pads.A)
    check(sp.phase == "win", "A next to it picks it up: win")
    run(app, 20)
    shot(app, "06_win.png")
    press(app, pad, pads.A)
    check(sp.phase == "select", "A on the win screen goes back to the mode select")
    press(app, pad, pads.B)
    check(app.mode == "title" and app.spoon is None and g.props == [] and g.overlay is None,
          "B goes back to the title and unhooks the sub-game")
    press(app, pad, pads.DPAD_UP)
    press(app, pad, pads.A)
    check(app.mode == "play", "Explore the House still plays the normal walk")


def player_game():
    app = make_app(None)
    run(app, 1, [key(pygame.K_DOWN)])
    run(app, 1, [key(pygame.K_RETURN)])
    sp = app.spoon
    check(app.mode == "spoon" and sp.phase == "select", "keyboard: Down, Enter opens Hide the Spoon")
    sp.rng = random.Random(11)
    run(app, 1, [key(pygame.K_RIGHT)])
    run(app, 1, [key(pygame.K_RETURN)])
    check(sp.phase == "lookaway", "'A Player Hides': the seeker look-away screen")
    run(app, 2)
    shot(app, "07_seeker_look_away.png")
    run(app, 1, [key(pygame.K_RETURN)])
    check(sp.phase == "hide", "Enter: the hider walks the house")
    rm = route.shared()
    target = ("drawing", 2.2, 3.6)
    drive(app, rm.field(*target), 5)
    run(app, 2)
    shot(app, "08_hider_walking.png")
    drive(app, rm.field(*target), 40, until=lambda: rm.dist(rm.field(*target), app.game.room, app.game.x,
                                                             app.game.y) < 0.3)
    g = app.game
    check(g.room == "drawing", f"the hider walked to the Drawing Room ({g.room} {g.x:.2f},{g.y:.2f})")
    run(app, 1, [key(pygame.K_SPACE)])
    check(sp.phase == "hidden" and sp.spoon.room == "drawing" and math.hypot(sp.spoon.x - g.x, sp.spoon.y - g.y) < 0.5,
          f"Space drops the spoon at their feet ({sp.spoon.x:.2f},{sp.spoon.y:.2f})")
    run(app, 10)
    shot(app, "09_hidden.png")
    run(app, int(spoonmod.HIDDEN_S * 60) + 5)
    check(sp.phase == "handover", "then the handover screen")
    shot(app, "10_handover.png")
    run(app, 1, [key(pygame.K_RETURN)])
    check(sp.phase == "seek" and g.room == "hall", "Enter: the seeker starts in the Hall")
    # five checkpoints, walking about between them
    start_f = rm.field(*spoonmod.START[:3])
    tours = [rm.field("kd", 12.0, 2.0), start_f, rm.field("sitting", 3.5, 4.5), start_f, rm.field("drawing", 2.0, 3.0)]
    tries = 0
    while len(sp.results) < 5 and tries < 15:
        drive(app, tours[tries % len(tours)], 3.4)
        run(app, 1, [key(pygame.K_c)])
        if sp.note and sp.note[1] > sp.t:
            print("     (not counted:", sp.note[0], g.room, round(g.x, 2), round(g.y, 2), ")")
        tries += 1
    check(sp.left == 0 and len(sp.results) == 5, f"five checkpoints used: {[r[0] for r in sp.results]}")
    check(sp.last_chance is not None, "then the last chance countdown")
    run(app, 1, [key(pygame.K_c)])
    check(len(sp.results) == 5, "no sixth checkpoint")
    run(app, 30)
    shot(app, "11_last_chance.png")
    g.read_input = lambda: (0, 0)
    run(app, int(spoonmod.LAST_CHANCE_S * 60) + 30)
    check(sp.phase == "reveal", "time up: game over")
    check(g.camera is not None and spoonmod.VIEW_ROOM[g.camera[0]] == "drawing",
          f"the camera shows the spoon's room ({g.camera and g.camera[0]})")
    run(app, 25)
    shot(app, "12_game_over_reveal.png")
    run(app, 1, [key(pygame.K_RETURN)])
    check(sp.phase == "select" and g.camera is None, "Enter: back to the mode select, camera back on the player")
    run(app, 1, [key(pygame.K_ESCAPE)])
    check(app.mode == "title", "Esc: the title")


def flipped_view_check():
    """The spoon draws (and the HUD works) looking south as well."""
    app = make_app("xbox")
    app.game_choice = "spoon"
    app.enter_play()
    sp = app.spoon
    sp.set_spoon("kd", 9.0, 2.0, 1)
    sp.start_seek()
    g = app.game
    g.room, g.x, g.y, g.facing = "kd", 9.4, 2.6, "N"
    g.view = house.view_for(g.room, g.x)
    run(app, 2)
    check(sp.spoon.shown, "near it in the Kitchen it is spotted")
    g.toggle_view()
    run(app, 40)
    check(g.flipped and sp.spoon.shown, "looking south it is still there")
    shot(app, "13_looking_south.png")
    sp.win()
    run(app, 10)
    shot(app, "14_win_looking_south.png")
    check(sp.phase == "win", "win looking south")


def main():
    if zenbuild.needed():
        zenbuild.main([])
    pygame.init()
    route_checks()
    grade_checks()
    computer_game()
    player_game()
    flipped_view_check()
    print("RESULT:", "all OK" if not FAIL else f"{len(FAIL)} FAILED")
    for f in FAIL:
        print("  -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
