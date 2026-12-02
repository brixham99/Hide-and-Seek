"""Zen Station / TV front end for Hide and Seek.

game.py's main() hands over to this. It adds what the Raspberry Pi console
needs, kept out of game.py so the room work there merges cleanly:

* full screen when ZENSTATION=1 (or --fullscreen), via Haunted Mansion's
  screenfit.py: the 1280x720 picture scaled to the TV;
* gamepads via Haunted Mansion's pads.py (Xbox and PlayStation): left stick or
  D-pad for the tank controls, right trigger walks forwards, Y / Triangle (or X /
  Square) looks from the other side like V, B / Circle goes back to the title,
  and holding Back / Share for a second quits back to the launcher;
* the title screen (title.py): Left / Right (keys, D-pad or stick) choose
  Archie or Holly, remembered for the session; the other child wanders;
* the room images built in parallel with a progress screen (zenbuild.py),
  started straight away so they are often ready by the time you press start.

    python3 game.py [--windowed | --fullscreen]
    python3 zen.py --scene title --screenshot shots/title.png [--pad xbox]
"""
import argparse
import faulthandler
import os
import platform
import sys
import time

# What the launcher gave us, before any module can change it. Nothing imported
# here may leave SDL_VIDEODRIVER=dummy behind: under Zen Station that opens an
# invisible window and the launcher waits on "Starting..." for ever.
_LAUNCH_VIDEO = os.environ.get("SDL_VIDEODRIVER")

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import pygame  # noqa: E402

import pads  # noqa: E402
import screenfit  # noqa: E402
import spoon as spoonmod  # noqa: E402
import title as titlemod  # noqa: E402
import zenbuild  # noqa: E402

WIN_W, WIN_H = 1280, 720
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "zen.log")
HANG_S = 15                    # no frame for this long: the stack goes into zen.log
_log_file = None


def _restore_video_driver():
    if os.environ.get("SDL_VIDEODRIVER") != _LAUNCH_VIDEO:
        print(f"Hide and Seek: SDL_VIDEODRIVER was changed to {os.environ.get('SDL_VIDEODRIVER')!r} "
              f"after launch; putting back {_LAUNCH_VIDEO!r}", flush=True)
        if _LAUNCH_VIDEO is None:
            os.environ.pop("SDL_VIDEODRIVER", None)
        else:
            os.environ["SDL_VIDEODRIVER"] = _LAUNCH_VIDEO


def start_log(path=LOG):
    """Under Zen Station, send everything the game prints to zen.log.

    Overwritten each launch. SDL's own messages go there too (file descriptors
    1 and 2 are pointed at it), uncaught errors are written out, and if the
    game stops drawing for HANG_S seconds every thread's stack is dumped, so
    a freeze can be read afterwards with `cat ~/games/Hide-and-Seek/zen.log`."""
    global _log_file
    try:
        f = open(path, "w", buffering=1, encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(f.fileno(), 1)
        os.dup2(f.fileno(), 2)
    except OSError:
        pass
    sys.stdout = sys.stderr = f
    _log_file = f
    print(f"=== Hide and Seek started {time.strftime('%Y-%m-%d %H:%M:%S %Z')} pid {os.getpid()} ===")
    print(f"Python {platform.python_version()} ({sys.executable}) on {platform.platform()}")
    print(f"pygame {pygame.version.ver}, SDL {'.'.join(map(str, pygame.get_sdl_version()))}")
    for k in ("ZENSTATION", "ZENSTATION_KIOSK", "SDL_VIDEODRIVER", "SDL_AUDIODRIVER",
              "WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE"):
        print(f"  {k}={os.environ.get(k)!r}")
    print(f"  SDL_VIDEODRIVER as launched={_LAUNCH_VIDEO!r}")

    def hook(kind, value, tb):
        import traceback
        print("Hide and Seek: uncaught error", file=f)
        traceback.print_exception(kind, value, tb, file=f)
        f.flush()
    sys.excepthook = hook
    faulthandler.enable(file=f, all_threads=True)
    faulthandler.dump_traceback_later(HANG_S, repeat=True, file=f)
    return f


def _log(msg):
    """A timestamped line in zen.log (only under Zen Station)."""
    if _log_file is None:
        return
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def make_game_class(Game):
    class ZenGame(Game):
        """The game, read from the pads as well as the keyboard, shown through screenfit."""
        pads = None
        present = None

        def read_input(self):
            k = pygame.key.get_pressed()
            turn = (k[pygame.K_RIGHT] or k[pygame.K_d]) - (k[pygame.K_LEFT] or k[pygame.K_a])
            move = (k[pygame.K_UP] or k[pygame.K_w]) - (k[pygame.K_DOWN] or k[pygame.K_s])
            p0 = self.pads.player(0) if self.pads else None
            if p0 is not None and not turn and not move:
                turn, move = p0.digital_move()
            return turn, move

        def _make_hint(self):
            if not (self.pads and self.pads.connected):
                way = "South" if self.flipped else "North"
                text = f"Left / Right Turn    Up / Down Walk    V Looking {way}    Esc Title"
            else:
                way = "South" if self.flipped else "North"
                y, back = self.pads.label("Y"), self.pads.label("BACK")
                b = self.pads.label("B")
                text = f"Stick Turn / Walk    {y} Looking {way}    {b} Title    Hold {back} to Quit"
            txt = self.small.render(text, True, (214, 204, 178))
            sh = self.small.render(text, True, (12, 10, 12))
            box = pygame.Surface((txt.get_width() + 4, txt.get_height() + 2), pygame.SRCALPHA)
            box.blit(sh, (2, 1))
            box.blit(txt, (0, 0))
            return box

        def _flip(self):
            self._hud_on(self.frame)
            self.screen.blit(self.frame, (0, 0))
            if self.present:
                self.present()
            else:
                pygame.display.flip()

    return ZenGame


class App:
    def __init__(self, Game, args, view):
        self.Game = make_game_class(Game)
        self.args = args
        self.view = view
        self.surf = view.surface
        self.pads = pads.Pads()
        if not args.headless:
            self.pads.scan()
        if args.pad:
            self.pads.attach_synthetic(pads.PAD_NAMES[args.pad])
        self.title = titlemod.TitleScreen((WIN_W, WIN_H))
        self.buildscr = titlemod.BuildScreen(self.title)
        self.mode = "title"
        self.choice = titlemod.CHOICES[0]     # who you play; kept for the session
        self.game_choice = titlemod.GAMES[0]   # what to play: explore the house or Hide the Spoon
        self.spoon = None
        self._menu_x = 0                       # pad left / right last frame (to step once per push)
        self._menu_y = 0
        self.t = 0.0
        self.game = None
        self.build = None
        self.build_t0 = time.time()
        self.running = True
        if not args.headless and zenbuild.needed():
            self.build = zenbuild.Build()

    # ------------------------------------------------------------ helpers
    def labels(self):
        if self.pads.connected:
            return self.pads.label("A"), self.pads.label("BACK")
        return "A", "Back"

    def build_progress(self):
        if self.build is None:
            return None
        done, total, fin = self.build.step()
        if fin:
            if self.build.error:
                print("Hide and Seek: room build failed:", self.build.error, file=sys.stderr)
            self.build = None
            return None
        return done, total

    def start(self):
        if self.build is not None or zenbuild.needed():
            if self.build is None:
                self.build = zenbuild.Build()
            self.mode = "build"
            return
        self.enter_play()

    def choose(self, step):
        """Left (-1) / right (+1) on the title: Archie or Holly."""
        i = titlemod.CHOICES.index(self.choice)
        self.choice = titlemod.CHOICES[max(0, min(len(titlemod.CHOICES) - 1, i + step))]

    def choose_game(self, step):
        """Up (-1) / down (+1) on the title: explore the house or Hide the Spoon."""
        i = titlemod.GAMES.index(self.game_choice)
        self.game_choice = titlemod.GAMES[max(0, min(len(titlemod.GAMES) - 1, i + step))]

    def enter_play(self):
        if self.game is None:
            self.game = self.Game(self.surf, player=self.choice)
            self.game.pads = self.pads
            self.game.present = self.view.present
            self.game._hint = self.game._make_hint()
        elif self.game.player != self.choice:
            self.game.set_player(self.choice)       # swap places with the other child
        if self.game_choice == "spoon":
            self.spoon = spoonmod.SpoonGame(self.game, backdrop=self.title.bg,
                                            labels=lambda: self._pad_labels())
            self.mode = "spoon"
            return
        self.mode = "play"

    def _pad_labels(self):
        if not self.pads.connected:
            return None
        return {k: self.pads.label(k) for k in ("A", "B", "X", "Y", "START", "BACK")}

    def to_title(self):
        if self.spoon is not None:
            self.spoon.detach()
            self.spoon = None
            if self.game is not None:
                self.game._hint = self.game._make_hint()
        self.mode = "title"

    def quit(self):
        if self.build is not None:
            self.build.cancel()
            self.build = None
        self.running = False

    # ------------------------------------------------------------ one frame
    def on_key(self, key):
        if self.mode == "title":
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self.start()
            elif key in (pygame.K_LEFT, pygame.K_a):
                self.choose(-1)
            elif key in (pygame.K_RIGHT, pygame.K_d):
                self.choose(1)
            elif key in (pygame.K_UP, pygame.K_w):
                self.choose_game(-1)
            elif key in (pygame.K_DOWN, pygame.K_s):
                self.choose_game(1)
            elif key == pygame.K_ESCAPE:
                self.quit()
        elif self.mode == "build":
            if key == pygame.K_ESCAPE:
                self.quit()
        elif self.mode == "play":
            if key == pygame.K_ESCAPE:
                self.to_title()
            elif key == pygame.K_v:
                self.game.toggle_view()
        elif self.mode == "spoon":
            self.spoon.on_key(key)
            if self.spoon.exit:
                self.to_title()

    def on_pad(self, button):
        if self.mode == "title" and button in (pads.A, pads.START):
            self.start()
        elif self.mode == "spoon":
            self.spoon.on_pad(button)
            if self.spoon.exit:
                self.to_title()
        elif self.mode == "play":
            if button in (pads.Y, pads.X):
                self.game.toggle_view()
            elif button in (pads.B, pads.START):
                self.to_title()

    def frame(self, dt, events):
        self.t += dt
        self.pads.begin_frame()
        had_pads = self.pads.connected
        for ev in events:
            if ev.type == pygame.QUIT:
                self.quit()
                return
            if self.pads.handle_event(ev):
                continue
            if ev.type == pygame.KEYDOWN:
                self.on_key(ev.key)
                if not self.running:
                    return
        self.pads.poll()
        self.pads.finish()
        if self.game is not None and had_pads != self.pads.connected:
            self.game._hint = self.game._make_hint()
        if self.pads.consume_quit(dt):
            self.quit()
            return
        p0 = self.pads.player(0)
        if p0 is not None:
            for b in sorted(p0.pressed):
                self.on_pad(b)
            # D-pad or stick left / right on the title: one step per push
            mx, my = p0.menu_vector()
            if self.mode == "title" and mx and mx != self._menu_x:
                self.choose(mx)
            if self.mode == "title" and my and my != self._menu_y:
                self.choose_game(my)
            if self.mode == "spoon" and self.spoon.phase == "select" and mx and mx != self._menu_x:
                self.spoon.choose(mx)
            self._menu_x = mx
            self._menu_y = my
        a_label, back_label = self.labels()
        if self.mode == "title":
            self.title.draw(self.surf, self.t, a_label, back_label, self.build_progress(), self.choice,
                            self.game_choice)
            self.view.present()
        elif self.mode == "build":
            prog = self.build_progress()
            if prog is None:
                self.enter_play()
                return
            done, total = prog
            el = time.time() - self.build.t0
            eta = el / done * (total - done) if done >= 3 else None
            self.buildscr.draw(self.surf, self.t, done, total, eta, back_label)
            self.view.present()
        elif self.mode == "play":
            self.game.update(dt, *self.game.read_input())
            self.game.draw()
        elif self.mode == "spoon":
            self.spoon.update(dt, *self.game.read_input())
            self.spoon.draw(self.surf, self.view.present)


def parse_args(argv):
    p = argparse.ArgumentParser(description="Hide and Seek")
    p.add_argument("--fullscreen", action="store_true", help="fill the screen (also on when ZENSTATION=1)")
    p.add_argument("--windowed", action="store_true", help="stay in a window even under Zen Station")
    p.add_argument("--pad", choices=tuple(pads.PAD_NAMES), default=None,
                   help="treat this controller as connected (hints, screenshots, tests)")
    p.add_argument("--scene", choices=("title", "build", "play"), default=None, help="headless: draw a scene")
    p.add_argument("--screenshot", default=None, help="headless: save the scene here and exit")
    p.add_argument("--player", choices=titlemod.CHOICES, default=None, help="headless: who is chosen / played")
    p.add_argument("--spoon", action="store_true", help="start with Hide the Spoon chosen on the title")
    p.add_argument("--sim", type=float, default=0.5, help="headless: seconds to run before the shot")
    return p.parse_args(argv)


def main(Game, argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    args.headless = args.scene is not None
    _restore_video_driver()
    logging = os.environ.get("ZENSTATION", "").strip() == "1" and not args.headless
    if logging:
        start_log()
    if logging and os.environ.get("SDL_VIDEODRIVER") == "dummy":
        _log("Warning: SDL_VIDEODRIVER=dummy, so the window will not be visible")
    _log("pygame.init")
    pygame.init()
    _log(f"video driver {pygame.display.get_driver()!r}, desktop {screenfit.desktop_size()}")
    pygame.display.set_caption("Hide and Seek")
    fullscreen = (not args.headless and not args.windowed
                  and screenfit.fullscreen_requested(args.fullscreen)
                  and os.environ.get("SDL_VIDEODRIVER") != "dummy")
    view = screenfit.open_display((WIN_W, WIN_H), fullscreen=fullscreen, headless=args.headless,
                                  log=_log if logging else None)
    if logging:
        _log(f"window {pygame.display.get_surface()}, fullscreen {fullscreen}")
    app = App(Game, args, view)
    if args.player:
        app.choice = args.player
    if args.spoon:
        app.game_choice = "spoon"
    if args.headless:
        return _scene(app, args)
    clock = pygame.time.Clock()
    frames = 0
    try:
        while app.running:
            dt = min(clock.tick(60) / 1000.0, 0.05)
            app.frame(dt, pygame.event.get())
            frames += 1
            if logging and frames == 120:
                # Drawing smoothly: stop the repeating hang dump (it would also
                # fire during a long in-game pause) but keep the crash handler.
                faulthandler.cancel_dump_traceback_later()
                _log(f"running: {frames} frames, {clock.get_fps():.0f} fps; mode {app.mode}")
    finally:
        if logging:
            faulthandler.cancel_dump_traceback_later()
            _log(f"quitting after {frames} frames")
    pygame.quit()
    return 0


def _scene(app, args):
    if args.scene == "build":
        a, back = app.labels()
        app.buildscr.draw(app.surf, 1.3, 14, 36, 23, back)
    elif args.scene == "title":
        a, back = app.labels()
        app.title.draw(app.surf, 0.5, a, back, None, app.choice, app.game_choice)
    else:
        if zenbuild.needed():
            zenbuild.main([])
        app.enter_play()
        for _ in range(int(args.sim * 60)):
            app.frame(1 / 60, [])
    if args.screenshot:
        os.makedirs(os.path.dirname(os.path.abspath(args.screenshot)), exist_ok=True)
        pygame.image.save(app.surf, args.screenshot)
    pygame.quit()
    return 0


if __name__ == "__main__":
    import game
    sys.exit(main(game.Game))
