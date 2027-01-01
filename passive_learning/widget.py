"""Widget posé sur la carte : temps restant et changement de carte.

Au repos, seule la jauge est visible ; elle s'anime au survol. Un clic dessus déploie le reste à côté,
un second clic, ou un clic ailleurs, le replie (ou la souris partie depuis FOLD_MS). La jauge sert aussi de poignée : on la glisse
pour déplacer le widget, double-clic pour le remettre à sa place d'origine.

Sa taille et sa place suivent la carte affichée, ses couleurs aussi. Toujours actif, il surveille enfin les
écrans : il fait recomposer le fond quand on en branche un, ou que la barre ou le dock changent.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time

# Sous Wayland, une application ne peut ni choisir sa position ni rester sous
# les autres fenêtres. En passant par XWayland, les deux sont possibles.
os.environ["GDK_BACKEND"] = "x11"

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402, F401  (GdkX11 : pour get_xid)

from _gen import theme  # noqa: E402

from . import config, couleurs, ecrans, pilote  # noqa: E402

WIDTH, HEIGHT = 366, 46  # pour une carte affichée en 1920 pixels de large
ZOOM_MIN, ZOOM_MAX = 0.8, 2.0
STEPS = 60  # crans de la jauge
REVEAL_MS = 260  # durée de l'ouverture
HOVER_MS = 160  # durée de l'animation de survol de la jauge
DRAG_PX = 4  # en dessous, c'est un clic et non un déplacement
FOLD_MS = 3000  # souris partie : délai avant de replier
STABLE = 2  # relevés identiques avant de croire un changement d'écran


def css(c: dict, z: float) -> bytes:
    px = lambda v: f"{v * z:.1f}px"  # noqa: E731
    return f"""
window {{ background: transparent; }}
#pill {{ background: alpha({c["fond"]}, 0.88); border: 1px solid {c["accent"]}; border-radius: {px(23)}; padding: 0 {px(5)}; }}
#pill button {{ background: transparent; border: none; box-shadow: none; outline: none; color: {c["clair"]};
               border-radius: {px(17)}; min-height: {px(34)}; min-width: {px(34)}; padding: 0; margin: {px(5)} 0; }}
#pill button:hover {{ background: alpha({c["accent"]}, 0.35); }}
#pill button:active {{ background: alpha({c["accent"]}, 0.6); }}
#clock {{ color: #FFFFFF; font-weight: 600; font-size: {px(16)}; font-feature-settings: "tnum"; }}
#name {{ color: {c["clair"]}; font-size: {px(13)}; }}
""".encode()


class Backdrop(Gtk.Window):
    """Surface invisible étendue sur le bureau tant que le widget est ouvert : elle reçoit les clics faits à côté."""

    def __init__(self, clicked) -> None:
        super().__init__(title=config.NOM)
        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_decorated(False)
        self.set_accept_focus(False)
        self.set_app_paintable(True)
        if self.get_screen().get_rgba_visual():
            self.set_visual(self.get_screen().get_rgba_visual())
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", lambda *_: clicked() or True)

    def spread(self, areas: list[Gdk.Rectangle]) -> None:
        left, top = min(a.x for a in areas), min(a.y for a in areas)
        self.move(left, top)
        self.set_size_request(max(a.x + a.width for a in areas) - left, max(a.y + a.height for a in areas) - top)
        self.show()


class Widget(Gtk.Window):
    def __init__(self, rotation: pilote.Pilote) -> None:
        super().__init__(title=config.NOM)
        self.rotation = rotation
        self.zoom = 0.0
        self.couleur = ""
        self.where: tuple = ()
        self.icons: list[Gtk.Image] = []
        self.ecrans_vus, self.ecrans_stables, self.ecrans_demandes = "", 0, ""
        self.step = 0  # crans restants
        self.glow = 0.0  # survol de la jauge : 0 au repos, 1 en plein
        self.hovered = False
        self.glow_tick = 0

        # Type "bureau" : toujours sous les autres fenetres, sur tous les espaces.
        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_accept_focus(False)
        self.set_app_paintable(True)
        screen = self.get_screen()
        if screen.get_rgba_visual():
            self.set_visual(screen.get_rgba_visual())
        self.style = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(screen, self.style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.previous = self.icon_button("go-previous-symbolic", "Carte précédente", -1)
        self.following = self.icon_button("go-next-symbolic", "Carte suivante", 1)
        self.pause = Gtk.Button()
        self.pause.connect("clicked", lambda _b: self.rotation.basculer_pause())
        self.paused: bool | None = None  # etat dessine
        self.clock = Gtk.Label(name="clock")
        self.name = Gtk.Label(name="name")
        self.text = text = Gtk.Box(halign=Gtk.Align.CENTER)
        text.pack_start(self.name, False, False, 0)
        text.pack_start(self.clock, False, False, 0)
        self.chooser = Gtk.Button(tooltip_text="Choisir une carte")
        self.chooser.add(text)
        self.chooser.connect("clicked", self.open_menu)

        self.controls = controls = Gtk.Box()
        controls.pack_start(self.previous, False, False, 0)
        controls.pack_start(self.chooser, True, True, 0)
        controls.pack_start(self.following, False, False, 0)
        controls.pack_start(self.pause, False, False, 0)
        self.revealer = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT, transition_duration=REVEAL_MS
        )
        self.revealer.add(controls)
        self.revealer.connect("notify::child-revealed", lambda *_: self.update_input())

        self.ring = Gtk.DrawingArea()
        self.ring.connect("draw", self.draw_ring)
        self.handle = Gtk.EventBox(
            visible_window=False, tooltip_text="Clic : ouvrir ou fermer · glisser : déplacer · double-clic : position d'origine"
        )
        self.handle.add(self.ring)
        self.handle.set_above_child(True)  # sinon la fenetre de la jauge capte les clics
        self.handle.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.handle.connect("enter-notify-event", lambda *_: self.hover(True))
        self.handle.connect("leave-notify-event", lambda *_: self.hover(False))
        self.handle.connect("button-press-event", self.on_press)
        self.handle.connect("motion-notify-event", self.on_motion)
        self.handle.connect("button-release-event", self.on_release)

        self.pill = Gtk.Box(name="pill", halign=Gtk.Align.END)
        self.pill.pack_start(self.revealer, False, False, 0)
        self.pill.pack_start(self.handle, False, False, 0)
        # La fenetre garde sa taille : seule la pastille s'anime, la jauge reste fixe.
        self.frame = frame = Gtk.Box()
        frame.pack_start(self.pill, True, True, 0)
        self.add(frame)

        self.spot: tuple[int, int] | None = None  # coin haut gauche de la jauge, ou None : place d'origine
        self.opens_left = True
        self.grab: tuple[float, float] | None = None
        self.dragging = False
        self.opened = False
        self.inside = False
        self.menu_open = False
        self.fold_timer = 0
        self.backdrop = Backdrop(self.dismiss)
        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("enter-notify-event", self.on_enter)
        self.connect("leave-notify-event", self.on_leave)
        self.connect("focus-out-event", self.on_focus_out)

        rotation.au_changement = self.draw
        screen.connect("monitors-changed", lambda _s: self.fit(force=True))
        self.fit()
        self.draw()
        self.show_all()
        self.place()
        self.update_input()
        GLib.timeout_add(1000, self.tick)

    def icon_button(self, icon: str, tooltip: str, delta: int) -> Gtk.Button:
        button = Gtk.Button(tooltip_text=tooltip)
        button.set_image(self.icon(icon))
        button.connect("clicked", lambda _b: self.rotation.avancer(delta))
        return button

    def icon(self, name: str) -> Gtk.Image:
        image = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.BUTTON)
        image.set_pixel_size(round(16 * (self.zoom or 1)))
        self.icons.append(image)
        return image

    # --- Taille, place et couleurs, d'après la carte affichée ---

    def monitors(self) -> dict[str, Gdk.Rectangle]:
        display = self.get_display()
        found = [display.get_monitor(i) for i in range(display.get_n_monitors())]
        return {m.get_model() or str(i): m.get_geometry() for i, m in enumerate(found)}

    def map_monitor(self) -> tuple[str, Gdk.Rectangle] | None:
        """Écran qui porte la carte ; à défaut, le même rang de gauche à droite."""
        areas = self.monitors()
        if not areas:
            return None
        plug = self.rotation.composition.get("prise")
        if plug not in areas:
            ranks = sorted(areas, key=lambda k: (areas[k].x, areas[k].y))
            plug = ranks[min(self.rotation.composition.get("rang", len(ranks) - 1), len(ranks) - 1)]
        return plug, areas[plug]

    def fit(self, force: bool = False) -> None:
        """Reprend taille et couleurs si la carte affichée en demande d'autres."""
        found = self.map_monitor()
        if not found:
            return
        shown = self.rotation.composition
        width = found[1].width * shown.get("rect", [0, 0, 1, 1])[2]  # largeur de la carte à l'écran
        zoom = width * 2 / shown.get("format", [theme.REF_W, theme.REF_H])[0]
        zoom = round(min(ZOOM_MAX, max(ZOOM_MIN, zoom)), 2)
        couleur = shown.get("couleur", couleurs.ORIGINE)
        if (zoom, couleur) != (self.zoom, self.couleur):
            self.zoom, self.couleur = zoom, couleur
            self.width, self.height = round(WIDTH * zoom), round(HEIGHT * zoom)
            self.palette = {nom: couleurs.apparence(couleur, ref) for nom, ref in {
                "fond": "#100812", "accent": "#C24AAD", "clair": "#E8A0D8", "creux": "#6B2959", "vif": "#FFD9F7"}.items()}
            self.style.load_from_data(css(self.palette, zoom))
            self.frame.set_size_request(self.width, self.height)
            self.controls.set_size_request(self.width - self.height, -1)
            self.ring.set_size_request(round((HEIGHT - 12) * zoom), -1)
            self.text.set_spacing(round(9 * zoom))
            for image in self.icons:
                image.set_pixel_size(round(16 * zoom))
            self.ring.queue_draw()
            force = True
        where = (found[0], shown.get("rect"), shown.get("format"))
        if where != self.where:
            self.where, force = where, True
        if force and self.grab is None:
            self.spot = self.load_position()
            self.place()
            self.update_input()

    def load_position(self) -> tuple[int, int] | None:
        """Place choisie à la main, gardée en parts de l'écran : elle survit à un changement de définition."""
        kept = config.lire_json(config.POSITION, {})
        areas = self.monitors()
        found = self.map_monitor()
        plug = kept.get("prise") if kept.get("prise") in areas else found and found[0]
        try:
            x, y = kept["places"][plug]
            return areas[plug].x + round(x * areas[plug].width), areas[plug].y + round(y * areas[plug].height)
        except (KeyError, TypeError, ValueError):
            return None

    def save_position(self) -> None:
        x, y = self.spot
        for plug, a in self.monitors().items():
            if a.x <= x + self.height // 2 < a.x + a.width and a.y <= y + self.height // 2 < a.y + a.height:
                kept = config.lire_json(config.POSITION, {})
                places = kept.get("places", {}) | {plug: [round((x - a.x) / a.width, 5), round((y - a.y) / a.height, 5)]}
                config.ecrire(config.POSITION, json.dumps({"prise": plug, "places": places}))

    def forget_position(self) -> None:
        found = self.map_monitor()
        places = config.lire_json(config.POSITION, {}).get("places", {})
        config.ecrire(config.POSITION, json.dumps({"places": {k: v for k, v in places.items() if found and k != found[0]}}))

    def default_spot(self) -> tuple[int, int]:
        """Dans la zone que les cartes laissent libre, en haut, juste à gauche des fiches."""
        _, area = self.map_monitor()
        shown = self.rotation.composition
        left, top, width, height = shown.get("rect", [0, 0, 1, 1])
        x, y, w, h = theme.place_widget(*shown.get("format", [theme.REF_W, theme.REF_H]))
        right = area.x + area.width * (left + width * (x + w))
        middle = area.y + area.height * (top + height * (1 - y - h / 2))
        return round(right - self.height - 5 * self.zoom), round(middle - self.height / 2)

    def place(self) -> tuple[int, int] | None:
        """Pose la jauge à l'endroit voulu, sans jamais la laisser sortir de l'écran."""
        display = self.get_display()
        if not display.get_n_monitors():
            return None
        x, y = self.spot or self.default_spot()
        area = display.get_monitor_at_point(x + self.height // 2, y + self.height // 2).get_workarea()
        x = max(area.x, min(x, area.x + area.width - self.height))
        y = max(area.y, min(y, area.y + area.height - self.height))
        self.open_towards(left=x - area.x >= self.width - self.height)
        self.move(x - (self.width - self.height if self.opens_left else 0), y)
        return x, y

    def open_towards(self, left: bool) -> None:
        if left == self.opens_left:
            return
        self.opens_left = left
        self.pill.reorder_child(self.handle, 1 if left else 0)
        self.pill.set_halign(Gtk.Align.END if left else Gtk.Align.START)
        kinds = Gtk.RevealerTransitionType
        self.revealer.set_transition_type(kinds.SLIDE_LEFT if left else kinds.SLIDE_RIGHT)
        self.update_input()

    def on_press(self, _handle, event) -> bool:
        if event.button != 1:
            return False
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self.grab, self.dragging, self.spot = None, False, None
            self.forget_position()
            self.place()
            self.set_opened(False)  # annule l'ouverture due au premier clic
        elif event.type == Gdk.EventType.BUTTON_PRESS:
            self.spot = self.place()
            self.grab = (event.x_root - self.spot[0], event.y_root - self.spot[1])
            self.press_at = (event.x_root, event.y_root)
        return True

    def on_motion(self, _handle, event) -> bool:
        if self.grab is None:
            return False
        if not self.dragging:
            moved = max(abs(event.x_root - self.press_at[0]), abs(event.y_root - self.press_at[1]))
            self.dragging = moved >= DRAG_PX
        if self.dragging:
            self.spot = (int(event.x_root - self.grab[0]), int(event.y_root - self.grab[1]))
            self.place()
        return True

    def on_release(self, _handle, event) -> bool:
        if event.button != 1 or self.grab is None:
            return False
        if self.dragging:
            self.spot = self.place()
            self.save_position()
        else:
            self.spot = self.load_position()
            self.set_opened(not self.opened)
            if self.opened:
                self.backdrop.spread(list(self.monitors().values()))
                self.present_with_time(event.time)  # au-dessus de la surface, avec le focus
        self.grab, self.dragging = None, False
        self.schedule_fold()
        return True

    def on_enter(self, _window, _event) -> None:
        self.inside = True
        self.schedule_fold()

    def on_leave(self, _window, event) -> None:
        if event.detail != Gdk.NotifyType.INFERIOR:  # INFERIOR : passage sur un bouton du widget
            self.inside = False
            self.schedule_fold()

    def on_focus_out(self, _window, _event) -> bool:
        """Clic dans une autre application : Wayland ne nous le montre pas, mais on perd alors le focus."""
        if not (self.menu_open or self.dragging):
            self.dismiss()
        return False

    def dismiss(self) -> None:
        """Clic ailleurs : tout se ferme, sans délai."""
        if self.opened:
            self.set_opened(False)
            self.schedule_fold()

    def has_focus_now(self) -> bool:
        active = self.get_screen().get_active_window()
        return active is not None and active.get_xid() == self.get_window().get_xid()

    def watch_menu(self, menu: Gtk.Menu) -> bool:
        """Menu ouvert, GTK ne signale plus la perte du focus : on la guette, même juste après sa fermeture."""
        if self.opened and not self.has_focus_now():
            menu.deactivate()
            self.dismiss()
            return False
        return self.opened and self.menu_open

    def set_opened(self, opened: bool) -> None:
        self.opened = opened
        if not opened:
            self.backdrop.hide()
        self.set_accept_focus(opened)  # replié, il ne doit jamais prendre le clavier à une autre application
        self.revealer.set_reveal_child(opened)
        self.update_input()

    def schedule_fold(self) -> None:
        """Relance le delai de repli ; aucun delai tant que le widget est utilise."""
        if self.fold_timer:
            GLib.source_remove(self.fold_timer)
            self.fold_timer = 0
        if self.opened and not (self.inside or self.menu_open or self.dragging):
            self.fold_timer = GLib.timeout_add(FOLD_MS, self.fold)

    def fold(self) -> bool:
        self.fold_timer = 0
        self.set_opened(False)
        return False

    def update_input(self) -> None:
        """Replie, la partie invisible de la fenetre ne doit pas reagir a la souris."""
        folded = not (self.revealer.get_reveal_child() or self.revealer.get_child_revealed())
        x = self.width - self.height if folded and self.opens_left else 0
        area = cairo.RectangleInt(x, 0, self.height if folded else self.width, self.height)
        self.input_shape_combine_region(cairo.Region(area))

    def on_menu_closed(self, _menu) -> None:
        self.menu_open = False
        self.schedule_fold()
        GLib.timeout_add(60, self.after_menu)  # le choix d'une carte est signalé juste après la fermeture

    def after_menu(self) -> bool:
        """Menu fermé sans rien choisir, souris hors du widget : c'était un clic ailleurs."""
        x, y = self.get_display().get_default_seat().get_pointer().get_position()[1:]
        left, top = self.get_position()
        if not self.menu_chosen and not (left <= x < left + self.width and top <= y < top + self.height):
            self.dismiss()
        return False

    def tick(self) -> bool:
        self.draw()
        self.watch_screens()
        return True

    def watch_screens(self) -> None:
        """Écran branché ou débranché, définition, barre, dock : le fond est recomposé une fois les choses posées."""
        seen = ecrans.signature(self.get_display())
        self.ecrans_stables = self.ecrans_stables + 1 if seen == self.ecrans_vus else 0
        self.ecrans_vus = seen
        known = self.rotation.composition.get("signature")
        if self.ecrans_stables < STABLE or not seen or self.rotation.occupe:
            return
        if seen == known:
            self.ecrans_demandes = ""
        elif seen != self.ecrans_demandes:  # une seule fois par situation, même si la composition échoue
            self.ecrans_demandes = seen
            pilote.recomposer(lambda _ok: self.rotation.lire())

    def draw(self) -> None:
        rotation = self.rotation
        left = rotation.restant()
        step = 0 if left is None else min(STEPS, math.ceil(STEPS * left / rotation.intervalle))
        if step != self.step:
            self.step = step
            self.ring.queue_draw()
        self.clock.set_text(rotation.horloge())
        if rotation.pause != self.paused:
            self.paused = rotation.pause
            self.icons = [i for i in self.icons if i is not self.pause.get_image()]
            self.pause.set_image(self.icon("media-playback-start-symbolic" if self.paused else "media-playback-pause-symbolic"))
            self.pause.set_tooltip_text("Reprendre la rotation" if self.paused else "Rester sur cette carte")
            self.ring.queue_draw()
        if rotation.carte:
            self.name.set_text(config.nom(rotation.carte))
        self.fit()

    def hover(self, hovered: bool) -> None:
        self.hovered = hovered
        if not self.glow_tick:
            self.glow_time = time.monotonic()
            self.glow_tick = self.ring.add_tick_callback(self.animate_glow)

    def animate_glow(self, ring: Gtk.DrawingArea, _clock) -> bool:
        now = time.monotonic()
        moved = (now - self.glow_time) * 1000 / HOVER_MS
        self.glow_time = now
        goal = 1.0 if self.hovered else 0.0
        self.glow = min(goal, self.glow + moved) if self.hovered else max(goal, self.glow - moved)
        ring.queue_draw()
        if self.glow != goal:
            return True
        self.glow_tick = 0
        return False

    def draw_ring(self, area: Gtk.DrawingArea, cr: cairo.Context) -> None:
        """La jauge ; au survol elle grossit un peu, s'eclaircit et prend un halo."""
        glow = self.glow * self.glow * (3 - 2 * self.glow)  # depart et arrivee en douceur
        cr.translate(area.get_allocated_width() / 2, area.get_allocated_height() / 2)
        cr.scale(self.zoom, self.zoom)
        accent, hollow, light, bright = (
            [int(self.palette[k][i:i + 2], 16) / 255 for i in (1, 3, 5)] for k in ("accent", "creux", "clair", "vif"))
        full = [a + (b - a) * glow for a, b in zip(light, bright)]
        radius = 9.5 + 1.4 * glow
        if glow:
            cr.arc(0, 0, radius, 0, 2 * math.pi)
            cr.set_source_rgba(*accent, 0.35 * glow)
            cr.set_line_width(10)
            cr.stroke()
        cr.set_line_width(4.7)
        cr.arc(0, 0, radius, 0, 2 * math.pi)
        cr.set_source_rgb(*hollow)
        cr.stroke()
        if self.step:
            start = -math.pi / 2
            cr.arc(0, 0, radius, start, start + 2 * math.pi * self.step / STEPS)
            cr.set_source_rgb(*full)
            cr.stroke()
        elif self.paused:
            cr.set_source_rgb(*full)
            for x in (-3.4, 1.0):
                cr.rectangle(x, -3.8, 2.4, 7.6)
            cr.fill()

    def choose(self, name: str) -> None:
        self.menu_chosen = True
        self.rotation.montrer(name)

    def open_menu(self, button: Gtk.Button) -> None:
        self.menu_chosen = False
        menu = Gtk.Menu()
        for name in config.actives(self.rotation.cfg):
            mark = "●" if name == self.rotation.composition.get("carte") else "○"
            item = Gtk.MenuItem(label=f"{mark}  {config.nom(name)}")
            item.connect("activate", lambda _item, name=name: self.choose(name))
            menu.append(item)
        menu.append(Gtk.SeparatorMenuItem())
        item = Gtk.MenuItem(label="Ouvrir Passive Learning")
        # Unité à part : relancer le widget ne doit pas fermer la fenêtre.
        item.connect("activate", lambda _item: subprocess.Popen(
            ["systemd-run", "--user", "--collect", "--quiet", pilote.COMMANDE]))
        menu.append(item)
        menu.connect("deactivate", self.on_menu_closed)
        self.menu_open = True
        self.schedule_fold()
        menu.attach_to_widget(button)
        menu.show_all()
        menu.popup_at_widget(button, Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)
        GLib.timeout_add(200, self.watch_menu, menu)


def principal() -> int:
    if Gdk.Display.get_default() is None:
        print("XWayland est indisponible : pas de widget.", file=sys.stderr)
        return 1
    widget = Widget(pilote.Pilote())
    widget.connect("destroy", Gtk.main_quit)
    Gtk.main()
    return 0
