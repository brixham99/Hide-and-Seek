"""Hide the Spoon: the first Hide and Seek sub-game.

Someone hides the wooden spoon somewhere in the house, upstairs or down: the
computer (a random spot the player can walk to, usually tucked by some
furniture) or one of you (the seeker looks away, the hider walks the house
and drops it, then hands over). The seeker starts in the Hall and has
CHECKPOINTS hot / cold checkpoints. Each one compares the WALKING ROUTE to
the spoon (round the furniture, through the doors, up the stairs: route.py)
from where they are now with where they were LOOKBACK_S seconds ago, and
says Boiling / Hot / Warmer / No Change / Colder / Freezing by how much it
changed. The spoon can be seen once you are close to it (SPOT_R); walk up to
it and press A (Space) to pick it up and win. When the checkpoints are used
up you have LAST_CHANCE_S seconds more; then it is game over and the camera
shows where the spoon was.

It drives the normal walking game (game.Game, through zen.py's ZenGame):
the same child, tank controls, both cameras and pads. It uses the Game's
sub-game hooks: `props` (the spoon on the floor), `overlay` (this HUD),
`camera` (the reveal) and `show_label` / `show_hint`.

    Keyboard: arrows / WASD walk, C hot or cold, Space or Enter look here /
              drop the spoon, V the other side, Esc the title.
    Pad:      stick / D-pad walk, X hot or cold, A look here / drop,
              Y the other side, B the title.
"""
import json
import math
import os
import random

import pygame

import house
import route
import title as titlemod

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "assets", "spoon")
WIN_W, WIN_H = 1280, 720

CHECKPOINTS = 5
LOOKBACK_S = 3.0            # a checkpoint compares now with this long ago
HISTORY_S = 8.0
MIN_WALK = 0.6              # tiles walked in the look-back before a checkpoint counts
FIND_R = 1.0                # walking route (tiles) within which A picks the spoon up
SPOT_R = 2.2                # straight-line tiles (same room) within which the seeker can see it
LAST_CHANCE_S = 30.0        # after the last checkpoint, then game over
RESULT_S = 3.5              # how long a checkpoint answer stays up
HIDDEN_S = 1.8              # the hider sees where it went before the handover
START = ("hall", 1.6, 1.2, "N")
MIN_START_ROUTE = 5.0       # the computer never hides it this close to the start

CREAM, GOLD, INK = titlemod.CREAM, titlemod.GOLD, titlemod.INK
GRADES = {   # key: (word, colour)
    "boiling": ("Boiling!", (255, 72, 40)),
    "hot": ("Hot!", (250, 112, 48)),
    "warmer": ("Warmer", (246, 172, 58)),
    "same": ("No Change", (222, 212, 190)),
    "colder": ("Colder", (126, 192, 242)),
    "freezing": ("Freezing!", (96, 146, 252)),
}
CARD_PHASES = ("select", "lookaway", "handover", "ready")
VIEW_ROOM = {v[0]: room for room, rm in house.ROOMS.items() for v in rm["views"]}


def grade(d_then, d_now):
    """How a checkpoint reads: (key, word, colour, detail line). Distances in tiles."""
    delta = d_then - d_now
    if delta >= 2.0:
        key = "boiling" if d_now <= 2.5 else "hot"
        detail = f"Much closer than {LOOKBACK_S:.0f} seconds ago"
    elif delta >= 0.35:
        key, detail = "warmer", f"A bit closer than {LOOKBACK_S:.0f} seconds ago"
    elif delta > -0.35:
        key, detail = "same", f"About as far as {LOOKBACK_S:.0f} seconds ago"
    elif delta > -2.0:
        key, detail = "colder", f"A bit further away than {LOOKBACK_S:.0f} seconds ago"
    else:
        key, detail = "freezing", f"Much further away than {LOOKBACK_S:.0f} seconds ago"
    word, col = GRADES[key]
    return key, word, col, detail


def _clock(t):
    t = int(t)
    return f"{t // 60}:{t % 60:02d}"


class SpoonProp:
    """The wooden spoon on the floor (a Game prop)."""

    def __init__(self):
        with open(os.path.join(ART, "spoon.json")) as f:
            self.meta = json.load(f)
        self.imgs = [pygame.image.load(os.path.join(ART, f"spoon_{i}.png")).convert_alpha()
                     for i in range(len(self.meta["frames"]))]
        self.room, self.x, self.y, self.frame = None, 0.0, 0.0, 0
        self.shown = False          # drawn at all
        self.glow = False           # the gold ring and arrow (found / revealed)
        self.t = 0.0

    def place(self, room, x, y, frame):
        self.room, self.x, self.y, self.frame = room, x, y, frame

    def visible(self, game, view):
        if not self.shown or self.room is None:
            return False
        return VIEW_ROOM.get(view[0]) == self.room and house.view_for(self.room, self.x, view)[0] == view[0]

    def sprite(self, game, view):
        flipped = game.views[game.vid(view)].get("flip")
        i = (self.frame + (len(self.imgs) // 2 if flipped else 0)) % len(self.imgs)
        img = self.imgs[i]
        ax, ay = self.meta["frames"][i]["anchor"]
        gx, gy = game.to_screen(view, self.x, self.y)
        return img, (round(gx - ax), round(gy - ay)), (gx, gy)

    def draw(self, game, surf, view):
        img, dest, (gx, gy) = self.sprite(game, view)
        if self.glow:
            pulse = 0.5 + 0.5 * math.sin(self.t * 4.0)
            w = int(70 + 14 * pulse)
            ring = pygame.Surface((w, w // 2), pygame.SRCALPHA)
            pygame.draw.ellipse(ring, (*GOLD, int(70 + 50 * pulse)), ring.get_rect())
            pygame.draw.ellipse(ring, (255, 228, 150, 230), ring.get_rect(), 3)
            surf.blit(ring, ring.get_rect(center=(round(gx), round(gy))))
        surf.blit(game._occlude(img, dest, view, (self.x, self.y)), dest)

    def visible_fraction(self, game, view):
        """How much of the spoon a camera can see (0..1), for the reveal."""
        img, dest, _ = self.sprite(game, view)
        a0 = pygame.mask.from_surface(img, 40).count()
        a1 = pygame.mask.from_surface(game._occlude(img, dest, view, (self.x, self.y)), 40).count()
        return a1 / max(1, a0)


class SpoonGame:
    def __init__(self, game, backdrop=None, labels=None, seed=None):
        """game: the walking Game. backdrop: a 1280x720 picture behind the cards
        (the title painting). labels: a callable giving the pad's button names
        (or None for the keyboard)."""
        self.g = game
        self.labels = labels or (lambda: None)
        self.rng = random.Random(seed)
        self.route = route.shared()
        self.spoon = SpoonProp()
        self.big = pygame.image.load(os.path.join(ART, "spoon_big.png")).convert_alpha()
        if backdrop is None:
            backdrop = pygame.Surface((WIN_W, WIN_H))
            backdrop.fill((24, 20, 26))
        self.backdrop = backdrop.copy()
        dim = pygame.Surface((WIN_W, WIN_H), pygame.SRCALPHA)
        dim.fill((10, 8, 14, 196))
        self.backdrop.blit(dim, (0, 0))
        self.f_head = titlemod.font(64, bold=True)
        self.f_big = titlemod.font(44, bold=True)
        self.f_mid = titlemod.font(28, bold=True)
        self.f_body = titlemod.font(22)
        self.f_brand = titlemod.font(24, italic=True)
        self.f_small = titlemod.font(18)
        self.f_hint = titlemod.font(15)
        self.phase = "select"
        self.sel = 0                    # 0: the computer hides, 1: a player hides
        self.mode = None                # "computer" / "player"
        self.exit = False               # back to the title
        self.t = 0.0
        self.field = None
        self.attach()

    # ------------------------------------------------------------ hooks
    def attach(self):
        g = self.g
        g.props = [self.spoon]
        g.overlay = self._overlay
        g.camera = None
        g.show_label = True
        g.show_hint = False

    def detach(self):
        g = self.g
        g.props = []
        g.overlay = None
        g.camera = None
        g.show_label = True
        g.show_hint = True
        self.spoon.shown = False

    # ------------------------------------------------------------ flow
    def _reset_player(self):
        g = self.g
        g.room, g.x, g.y, g.facing = START
        g.view = house.view_for(g.room, g.x)
        g.trans = None
        g.moving = False
        g.camera = None

    def choose(self, step):
        if self.phase == "select":
            self.sel = max(0, min(1, self.sel + step))

    def confirm(self):
        ph = self.phase
        if ph == "select":
            self.mode = ("computer", "player")[self.sel]
            self.spoon.glow = False
            self.spoon.shown = False
            if self.mode == "computer":
                self.hide_random()
                self.phase = "ready"
            else:
                self.phase = "lookaway"
        elif ph == "lookaway":
            self._reset_player()
            self.phase = "hide"
            self.t = 0.0
        elif ph == "hide":
            self.drop()
        elif ph in ("handover", "ready"):
            self.start_seek()
        elif ph == "seek":
            self.look_here()
        elif ph in ("win", "reveal"):
            self.g.camera = None
            self.g.show_label = True
            self.spoon.glow = False
            self.spoon.shown = False
            self.phase = "select"

    def back(self):
        """B / Esc: the title (from anywhere)."""
        self.exit = True

    def hide_random(self):
        """The computer hides it: a random room, then a random spot the player
        can walk to, preferring one tucked against furniture or a wall."""
        start_field = self.route.field(*START[:3])
        rooms = sorted(house.ROOMS)
        for _ in range(60):
            room = self.rng.choice(rooms)
            rm = house.ROOMS[room]
            cells = [(x, y) for x, y in self.route.reachable(start_field, room)
                     if 0.3 < x < rm["rw"] - 0.3 and 0.3 < y < rm["rd"] - 0.3
                     and self.route.dist(start_field, room, x, y) >= MIN_START_ROUTE
                     and not self._on_link(room, x, y)]
            if not cells:
                continue
            tucked = [(x, y) for x, y in cells
                      if house.blocked(room, x, y, house.R + 0.3)
                      or not (house.R + 0.35 <= x <= rm["rw"] - house.R - 0.35
                              and house.R + 0.35 <= y <= rm["rd"] - house.R - 0.35)]
            x, y = self.rng.choice(tucked if tucked and self.rng.random() < 0.8 else cells)
            self.set_spoon(room, x, y)
            return room, x, y
        raise RuntimeError("nowhere to hide the spoon")

    @staticmethod
    def _on_link(room, x, y, pad=0.4):
        """On (or next to) the stairs or the landing arch, which move you on."""
        for lk in list(house.STAIR_LINKS) + list(house.ARCH_LINKS):
            if lk["room"] == room and lk["x0"] - pad <= x <= lk["x1"] + pad and lk["y0"] - pad <= y <= lk["y1"] + pad:
                return True
        return False

    def set_spoon(self, room, x, y, frame=None):
        self.spoon.place(room, x, y, self.rng.randrange(len(self.spoon.imgs)) if frame is None else frame)
        self.field = self.route.field(room, x, y)

    def drop(self):
        """The hider drops it just in front of their feet (or at them)."""
        g = self.g
        dx, dy = {"E": (1, 0), "S": (0, 1), "W": (-1, 0), "N": (0, -1)}[g.facing]
        if g.flipped:
            dx, dy = -dx, -dy
        rm = house.ROOMS[g.room]
        spot = (g.x, g.y)
        for k in (0.35, 0.2):
            x, y = g.x + dx * k, g.y + dy * k
            if house.free(g.room, x, y, 0.08) and 0.15 < x < rm["rw"] - 0.15 and 0.15 < y < rm["rd"] - 0.15:
                spot = (x, y)
                break
        self.set_spoon(g.room, *spot)
        if self.route.dist(self.route.field(*START[:3]), g.room, *spot) == float("inf"):
            self.spoon.room = None             # can't happen (the hider walked there), but never strand it
            self.hide_random()
        self.spoon.shown = True
        self.spoon.glow = True
        self.phase = "hidden"
        self.t = 0.0

    def start_seek(self):
        self._reset_player()
        self.spoon.shown = False
        self.spoon.glow = False
        self.left = CHECKPOINTS
        self.results = []               # (key, word, colour)
        self.banner = None              # (word, colour, detail, until)
        self.note = None                # (text, until)
        self.history = []
        self.t = 0.0
        self.last_chance = None
        self.phase = "seek"
        self.g.show_label = True

    def route_now(self):
        g = self.g
        return self.route.dist(self.field, g.room, g.x, g.y)

    def checkpoint(self):
        """Hot or cold: the route to the spoon now against LOOKBACK_S ago."""
        if self.phase != "seek" or self.left <= 0:
            return None
        g = self.g
        then = None
        for s in self.history:
            if s[0] <= self.t - LOOKBACK_S:
                then = s
        if then is None and self.history:
            then = self.history[0]
        walked = 0.0
        prev = None
        for s in self.history:
            if s[0] >= (then[0] if then else self.t):
                if prev and prev[1] == s[1]:
                    walked += math.hypot(s[2] - prev[2], s[3] - prev[3])
                elif prev:
                    walked += 0.5
                prev = s
        if then is None or walked < MIN_WALK:
            self.note = ("Walk about first, then check. That one didn't count.", self.t + 2.5)
            return None
        d_then = self.route.dist(self.field, then[1], then[2], then[3])
        d_now = self.route_now()
        key, word, col, detail = grade(d_then, d_now)
        self.left -= 1
        self.results.append((key, word, col))
        self.banner = (word, col, detail, self.t + RESULT_S)
        if self.left == 0:
            self.last_chance = LAST_CHANCE_S
        return key, d_then, d_now

    def look_here(self):
        """A: pick the spoon up if it's within reach."""
        if self.phase != "seek":
            return False
        if self.route_now() <= FIND_R:
            self.win()
            return True
        self.note = ("Not here\u2026", self.t + 1.6)
        return False

    def win(self):
        self.phase = "win"
        self.spoon.shown = True
        self.spoon.glow = True
        self.found_t = self.t
        self.g.moving = False

    def reveal(self):
        """Game over: show the spoon's room from whichever side sees it best."""
        g = self.g
        self.phase = "reveal"
        sp = self.spoon
        sp.shown = True
        sp.glow = True
        view = house.view_for(sp.room, sp.x)
        best = None
        for flip in (g.flipped, not g.flipped):
            g.flipped = flip
            f = sp.visible_fraction(g, view)
            if best is None or f > best[0] + 0.15:
                best = (f, flip)
        g.flipped = best[1]
        g._hint = g._make_hint()
        g.trans = None
        g.camera = view
        g.show_label = False

    # ------------------------------------------------------------ input
    def on_key(self, key):
        if key == pygame.K_ESCAPE:
            self.back()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self.confirm()
        elif key in (pygame.K_c, pygame.K_h) and self.phase == "seek":
            self.checkpoint()
        elif key == pygame.K_v and self.phase in ("seek", "hide"):
            self.g.toggle_view()
        elif self.phase == "select" and key in (pygame.K_LEFT, pygame.K_a, pygame.K_UP, pygame.K_w):
            self.choose(-1)
        elif self.phase == "select" and key in (pygame.K_RIGHT, pygame.K_d, pygame.K_DOWN, pygame.K_s):
            self.choose(1)

    def on_pad(self, button):
        import pads
        if button in (pads.B,):
            self.back()
        elif button in (pads.A, pads.START):
            self.confirm()
        elif button == pads.X and self.phase == "seek":
            self.checkpoint()
        elif button == pads.Y and self.phase in ("seek", "hide"):
            self.g.toggle_view()

    # ------------------------------------------------------------ update
    def update(self, dt, turn, move):
        self.t += dt
        self.spoon.t += dt
        g = self.g
        if self.phase in ("hide", "seek"):
            g.update(dt, turn, move)
        elif self.phase in ("hidden", "win", "reveal"):
            g.update(dt, 0, 0)            # the house carries on; the player stands still
        if self.phase == "hidden" and self.t >= HIDDEN_S:
            self.spoon.shown = False
            self.spoon.glow = False
            self.phase = "handover"
        if self.phase == "seek":
            self.history.append((self.t, g.room, g.x, g.y))
            while self.history and self.history[0][0] < self.t - HISTORY_S:
                self.history.pop(0)
            # close enough to spot it (same room, nearby)
            sp = self.spoon
            self.spoon.shown = (g.room == sp.room and math.hypot(g.x - sp.x, g.y - sp.y) <= SPOT_R)
            if self.last_chance is not None:
                self.last_chance -= dt
                if self.last_chance <= 0:
                    self.reveal()

    # ------------------------------------------------------------ drawing
    def draw(self, surf, present):
        if self.phase in CARD_PHASES:
            surf.blit(self.backdrop, (0, 0))
            getattr(self, "_card_" + self.phase)(surf)
            present()
        else:
            self.g.draw()

    def _btn(self, key, kb):
        lab = self.labels()
        return lab[key] if lab else kb

    def _prompt(self, surf, text, y=640):
        glow = 0.55 + 0.45 * math.sin(self.t * 3.2)
        col = tuple(int(c * (0.7 + 0.3 * glow)) for c in CREAM)
        pw, ph = self.f_mid.size(text)
        surf.blit(titlemod.panel((pw + 60, ph + 22), 160, 16), (640 - pw // 2 - 30, y - ph // 2 - 11))
        titlemod.shadow_text(surf, self.f_mid, text, (640, y), col=col, off=2, anchor="center")

    def _footer(self, surf):
        titlemod.shadow_text(surf, self.f_small, titlemod.MADE, (24, WIN_H - 14), col=(240, 232, 214), off=2,
                             anchor="bottomleft")
        back = self._btn("B", "Esc")
        titlemod.shadow_text(surf, self.f_small, f"{back} for the Title", (WIN_W - 24, WIN_H - 14),
                             col=(240, 232, 214), off=2, anchor="bottomright")

    def _heading(self, surf, text, y=92, col=CREAM):
        r = titlemod.shadow_text(surf, self.f_head, text, (640, y), col=col, off=4, anchor="center")
        pygame.draw.rect(surf, GOLD, pygame.Rect(r.left + 4, r.bottom + 2, r.width - 8, 3))
        return r

    def _lines(self, surf, lines, y, f=None, col=(236, 228, 210), gap=8):
        f = f or self.f_body
        for line in lines:
            r = titlemod.shadow_text(surf, f, line, (640, y), col=col, off=2, anchor="midtop")
            y = r.bottom + gap
        return y

    def _card_select(self, surf):
        r = self._heading(surf, "Hide the Spoon", 82)
        titlemod.shadow_text(surf, self.f_brand, titlemod.BRAND, (640, r.bottom + 30), col=(240, 226, 196),
                             off=2, anchor="center")
        titlemod.shadow_text(surf, self.f_mid, "Who hides the wooden spoon?", (640, 196), off=2, anchor="center")
        cards = [("The Computer Hides", ["It picks a secret spot", "somewhere in the house."]),
                 ("A Player Hides", ["One of you hides it while", "the seeker looks away."])]
        for i, (head, body) in enumerate(cards):
            rect = pygame.Rect(0, 0, 400, 270)
            rect.center = (640 + (i * 2 - 1) * 230, 362)
            on = i == self.sel
            surf.blit(titlemod.panel(rect.size, 200 if on else 130, 18), rect.topleft)
            if on:
                pygame.draw.rect(surf, GOLD, rect, 4, border_radius=18)
            icon = pygame.transform.smoothscale(self.big, (int(self.big.get_width() * 0.6),
                                                           int(self.big.get_height() * 0.6)))
            if not on:
                icon.fill((150, 146, 140, 255), special_flags=pygame.BLEND_RGBA_MULT)
            ir = icon.get_rect(center=(rect.centerx - 10, rect.top + 78))
            surf.blit(icon, ir)
            if i == 0:
                titlemod.shadow_text(surf, self.f_big, "?", (ir.right + 4, ir.centery - 8),
                                     col=GOLD if on else (170, 150, 110), off=2, anchor="center")
            else:
                ch = self.g.player
                kid = self.g.stand[{"archie": "sw", "holly": "sw"}[ch]] if ch else None
                if kid is not None:
                    k = pygame.transform.smoothscale(kid, (int(kid.get_width() * 0.62), int(kid.get_height() * 0.62)))
                    if not on:
                        k.fill((150, 146, 140, 255), special_flags=pygame.BLEND_RGBA_MULT)
                    surf.blit(k, k.get_rect(midbottom=(ir.right + 22, ir.bottom + 22)))
            col = CREAM if on else (200, 192, 176)
            titlemod.shadow_text(surf, self.f_mid, head, (rect.centerx, rect.top + 160), col=col, off=2,
                                 anchor="center")
            y = rect.top + 190
            for line in body:
                rr = titlemod.shadow_text(surf, self.f_body, line, (rect.centerx, y), col=col, off=2,
                                          anchor="midtop")
                y = rr.bottom + 4
        self._lines(surf, [f"Then find it! You have {CHECKPOINTS} hot or cold checkpoints. Each one says whether",
                           f"you are warmer or colder than {LOOKBACK_S:.0f} seconds ago, by the walking route."],
                    518, self.f_small)
        a = self._btn("A", "Enter")
        self._prompt(surf, f"Left / Right to Choose  \u00b7  {a} to Play", 620)
        self._footer(surf)

    def _card_lookaway(self, surf):
        self._heading(surf, "Seeker, Look Away!", 150, col=(255, 214, 150))
        surf.blit(self.big, self.big.get_rect(center=(640, 320)))
        self._lines(surf, ["Hider: walk the house with the normal controls and find a good spot.",
                           f"Press {self._btn('A', 'Space')} to drop the wooden spoon at your feet."], 450)
        self._prompt(surf, f"Press {self._btn('A', 'Enter')} When the Seeker Isn't Looking", 600)
        self._footer(surf)

    def _card_handover(self, surf):
        self._heading(surf, "Hider, Look Away!", 140, col=(255, 214, 150))
        titlemod.shadow_text(surf, self.f_big, "Seeker, Ready?", (640, 250), off=3, anchor="center")
        surf.blit(self.big, self.big.get_rect(center=(640, 370)))
        self._rules(surf, 470)
        self._prompt(surf, f"Press {self._btn('A', 'Enter')} to Start Seeking", 620)
        self._footer(surf)

    def _card_ready(self, surf):
        self._heading(surf, "The Spoon Is Hidden!", 140, col=(255, 214, 150))
        titlemod.shadow_text(surf, self.f_mid, "The computer has hidden the wooden spoon somewhere in the house.",
                             (640, 232), off=2, anchor="center")
        surf.blit(self.big, self.big.get_rect(center=(640, 350)))
        self._rules(surf, 460)
        self._prompt(surf, f"Press {self._btn('A', 'Enter')} to Start Seeking", 620)
        self._footer(surf)

    def _rules(self, surf, y):
        c = self._btn("X", "C")
        a = self._btn("A", "Space")
        self._lines(surf, [f"{c}: hot or cold? Warmer or colder than {LOOKBACK_S:.0f} seconds ago "
                           f"({CHECKPOINTS} checkpoints).",
                           f"Spotted it? Walk right up to it and press {a} to pick it up."], y, self.f_body)

    # ---- in the house
    def _hint_text(self):
        lab = self.labels()
        way = "South" if self.g.flipped else "North"
        if self.phase == "hide":
            if lab:
                return f"Stick Turn / Walk    {lab['A']} Drop the Spoon    {lab['Y']} Looking {way}    {lab['B']} Title"
            return f"Left / Right Turn    Up / Down Walk    Space Drop the Spoon    V Looking {way}    Esc Title"
        if self.phase == "seek":
            if lab:
                return (f"Stick Turn / Walk    {lab['X']} Hot or Cold    {lab['A']} Pick Up    "
                        f"{lab['Y']} Looking {way}    {lab['B']} Title")
            return (f"Left / Right Turn    Up / Down Walk    C Hot or Cold    Space Pick Up    "
                    f"V Looking {way}    Esc Title")
        if self.phase == "hidden":
            return ""
        if lab:
            return f"{lab['A']} Play Again    {lab['B']} Title"
        return "Enter Play Again    Esc Title"

    def _overlay(self, target):
        sp = self.spoon
        view = self.g.camera or self.g.view
        if sp.glow and sp.visible(self.g, view):
            # found, hidden or revealed: in front of everything (ghost walls, a table in the way)
            img, dest, _ = sp.sprite(self.g, view)
            target.blit(img, dest)
        hint = self._hint_text()
        if hint:
            titlemod.shadow_text(target, self.f_hint, hint, (WIN_W - 16, WIN_H - 14), col=(214, 204, 178), off=1,
                                 anchor="bottomright")
        getattr(self, "_hud_" + self.phase, lambda t: None)(target)

    def _banner(self, target, word, col, detail=None, y=118, alpha=1.0):
        bw, bh = self.f_head.size(word)
        w = max(bw, self.f_body.size(detail)[0] if detail else 0) + 100
        h = bh + (44 if detail else 22)
        box = titlemod.panel((w, h), int(190 * alpha), 18)
        r = box.get_rect(midtop=(640, y))
        target.blit(box, r)
        pygame.draw.rect(target, col, r, 4, border_radius=18)
        titlemod.shadow_text(target, self.f_head, word, (640, r.top + 8), col=col, off=3, anchor="midtop")
        if detail:
            titlemod.shadow_text(target, self.f_body, detail, (640, r.bottom - 12), col=(236, 228, 210),
                                 off=2, anchor="midbottom")
        return r

    def _hud_hide(self, target):
        line = f"Walk to a hiding place, then {self._btn('A', 'Space')} drops it"
        w = max(self.f_mid.size("Hider: Hide the Spoon")[0], self.f_small.size(line)[0]) + 40
        r = pygame.Rect(WIN_W - w - 16, 14, w, 78)
        target.blit(titlemod.panel(r.size, 188, 14), r)
        titlemod.shadow_text(target, self.f_mid, "Hider: Hide the Spoon", (r.centerx, r.top + 8), col=GOLD,
                             off=2, anchor="midtop")
        titlemod.shadow_text(target, self.f_small, line, (r.centerx, r.bottom - 10), col=CREAM, off=2,
                             anchor="midbottom")

    def _hud_hidden(self, target):
        name = house.ROOMS[self.spoon.room]["name"] if self.spoon.room else ""
        self._banner(target, "Hidden!", GOLD, f"The wooden spoon is in the {name}. Don't tell!")

    def _hud_seek(self, target):
        # the checkpoints, top right
        w, h = 300, 112
        r = pygame.Rect(WIN_W - w - 16, 14, w, h)
        target.blit(titlemod.panel(r.size, 188, 14), r)
        titlemod.shadow_text(target, self.f_mid, "Hide the Spoon", (r.centerx, r.top + 6), col=GOLD, off=2,
                             anchor="midtop")
        for i in range(CHECKPOINTS):
            cx = r.centerx + (i - (CHECKPOINTS - 1) / 2) * 46
            cy = r.top + 60
            if i < len(self.results):
                col = self.results[i][2]
                pygame.draw.circle(target, col, (int(cx), cy), 15)
                pygame.draw.circle(target, (30, 24, 26), (int(cx), cy), 15, 2)
            else:
                pygame.draw.circle(target, (40, 34, 40), (int(cx), cy), 15)
                pygame.draw.circle(target, CREAM, (int(cx), cy), 15, 2)
        if self.last_chance is not None:
            txt = f"Last chance! {int(math.ceil(self.last_chance))} s"
            col = (255, 150, 110)
        else:
            txt = f"Checkpoints left: {self.left}    Time {_clock(self.t)}"
            col = CREAM
        titlemod.shadow_text(target, self.f_small, txt, (r.centerx, r.bottom - 8), col=col, off=2,
                             anchor="midbottom")
        if self.banner and self.t < self.banner[3]:
            word, col, detail, until = self.banner
            left = self.left
            extra = (f"{left} checkpoint{'s' if left != 1 else ''} left" if left
                     else f"No checkpoints left: {LAST_CHANCE_S:.0f} seconds to find it!")
            self._banner(target, word, col, f"{detail}  \u00b7  {extra}")
        elif self.note and self.t < self.note[1]:
            text = self.note[0]
            tw, th = self.f_mid.size(text)
            box = titlemod.panel((tw + 50, th + 20), 180, 14)
            br = box.get_rect(midtop=(640, 130))
            target.blit(box, br)
            titlemod.shadow_text(target, self.f_mid, text, br.center, col=CREAM, off=2, anchor="center")

    def _end_panel(self, target, head, col, lines):
        w = max(620, max(self.f_body.size(t)[0] for t in lines) + 200, self.f_big.size(head)[0] + 240)
        h = 150 + 30 * len(lines)
        r = pygame.Rect(0, 0, w, h)
        # keep clear of the spoon: at the top unless it is up there
        view = self.g.camera or self.g.view
        sy = self.g.to_screen(view, self.spoon.x, self.spoon.y)[1] if self.spoon.room else WIN_H
        if sy < 380:
            r.midbottom = (640, WIN_H - 44)
        else:
            r.midtop = (640, 76)
        target.blit(titlemod.panel(r.size, 200, 18), r)
        pygame.draw.rect(target, col, r, 4, border_radius=18)
        icon = pygame.transform.smoothscale(self.big, (100, 97))
        target.blit(icon, icon.get_rect(midleft=(r.left + 18, r.top + 64)))
        titlemod.shadow_text(target, self.f_big, head, (r.centerx + 50, r.top + 46), col=col, off=3,
                             anchor="center")
        y = r.top + 100
        for line in lines:
            rr = titlemod.shadow_text(target, self.f_body, line, (r.centerx + 50, y), col=CREAM, off=2,
                                      anchor="midtop")
            y = rr.bottom + 6
        prompt = (f"{self._btn('A', 'Enter')} Play Again    {self._btn('B', 'Esc')} Title")
        titlemod.shadow_text(target, self.f_small, prompt, (r.centerx, r.bottom - 14), col=(240, 226, 196),
                             off=2, anchor="midbottom")

    def _hud_win(self, target):
        name = house.ROOMS[self.spoon.room]["name"]
        used = CHECKPOINTS - self.left
        self._end_panel(target, "You Found the Spoon!", (255, 214, 120),
                        [f"It was in the {name}.",
                         f"{used} of {CHECKPOINTS} checkpoints used  \u00b7  {_clock(self.found_t)}"])

    def _hud_reveal(self, target):
        sp = self.spoon
        name = house.ROOMS[sp.room]["name"]
        self._end_panel(target, "Game Over", (126, 192, 242),
                        [f"Out of checkpoints! The wooden spoon was in the {name}."])
        # a bouncing arrow over the spoon
        view = self.g.camera
        if view is not None:
            gx, gy = self.g.to_screen(view, sp.x, sp.y)
            bob = 8 * math.sin(self.t * 5)
            tip = (round(gx), round(gy - 26 + bob))
            pts = [tip, (tip[0] - 16, tip[1] - 22), (tip[0] - 6, tip[1] - 22), (tip[0] - 6, tip[1] - 48),
                   (tip[0] + 6, tip[1] - 48), (tip[0] + 6, tip[1] - 22), (tip[0] + 16, tip[1] - 22)]
            pygame.draw.polygon(target, GOLD, pts)
            pygame.draw.polygon(target, INK, pts, 2)
            way = "Looking South" if self.g.flipped else "Looking North"
            label = self.g._make_label(house.label(sp.room, view) + " - " + way)
            target.blit(label, (16, 14))
