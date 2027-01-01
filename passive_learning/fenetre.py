"""Fenêtre de l'application : fond, couleur des cartes, rotation, préférences."""

from __future__ import annotations

import filecmp
import hashlib
import os
import shutil
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from . import CARTES, FONDS, __version__, config, couleurs, pilote, rendu, session  # noqa: E402

IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".avif"}
VIGNETTE = (240, 135)
LIVRES, SIENS = "Collection", "Vos images"
ACCENTS = {"crepuscule-magenta": "Crépuscule magenta", "nuit-etoilee": "Nuit étoilée"}

CSS = """
.apercu { border-radius: 12px; }
.fonds > flowboxchild { padding: 4px; border-radius: 12px; }
.fonds > flowboxchild:selected { background: transparent; box-shadow: inset 0 0 0 3px var(--accent-color); }
.fonds picture { border-radius: 8px; }
.pastille { min-width: 38px; min-height: 38px; border-radius: 19px; padding: 0; }
.pastille:checked { box-shadow: 0 0 0 3px var(--window-bg-color), 0 0 0 5px var(--window-fg-color); }
"""


def dossier_fonds(cfg: dict) -> Path:
    images = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return Path(cfg["dossier_fonds"] or Path(images or Path.home()) / config.NOM)  # à elle : vide au départ


def lister_fonds(dossier: Path) -> list[Path]:
    try:
        return sorted((f for f in dossier.iterdir() if f.suffix.lower() in IMAGES and f.is_file()),
                      key=lambda f: f.name.lower())
    except OSError:
        return []


def identiques(a: Path, b: Path) -> bool:
    try:
        return a == b or (a.stat().st_size == b.stat().st_size and filecmp.cmp(a, b, shallow=False))
    except OSError:
        return False


def credits_fonds() -> dict[str, dict]:
    """Nom du fichier → titre, auteur, licence et source, pour les fonds livrés qui viennent d'ailleurs."""
    return config.lire_json(FONDS / "credits.json", {})


def fonds_proposes(cfg: dict) -> dict[str, list[Path]]:
    """Rubrique → images. Un fond livré, copié dans le dossier de la personne, n'est montré qu'une fois."""
    rang = {nom: n for n, nom in enumerate(credits_fonds())}
    livres = sorted(lister_fonds(FONDS), key=lambda f: rang.get(f.stem, -1))  # nos paysages d'abord
    livres += [f for f in lister_fonds(config.FONDS_LOCAUX) if not any(identiques(f, livre) for livre in livres)]
    siens = [f for f in lister_fonds(dossier_fonds(cfg)) if not any(identiques(f, livre) for livre in livres)]
    return {LIVRES: livres, SIENS: siens}


def titre_fond(image: Path) -> str:
    if image.parent != FONDS:
        return image.name
    credit = credits_fonds().get(image.stem)
    return f"{credit['titre']}, par {credit['auteur']}" if credit else ACCENTS.get(image.stem) or config.nom(image.stem)


def vignette(image: Path) -> Path | None:
    """Miniature gardée en cache ; None si le fichier n'est pas une image lisible."""
    cle = hashlib.sha256(f"{image}:{image.stat().st_mtime_ns}".encode()).hexdigest()[:20]
    sortie = config.CACHE / "vignettes" / f"{cle}.jpg"
    if not sortie.is_file():
        sortie.parent.mkdir(parents=True, exist_ok=True)
        try:
            with Image.open(image) as source:
                source.draft("RGB", (VIGNETTE[0] * 2, VIGNETTE[1] * 2))
                petite = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (VIGNETTE[0] * 2, VIGNETTE[1] * 2))
        except Exception as err:  # Pillow lève toutes sortes d'erreurs sur un fichier abîmé
            print(f"Image illisible : {image} ({err})", file=sys.stderr)
            return None
        brouillon = sortie.with_suffix(f".{threading.get_ident()}.tmp")
        petite.save(brouillon, "JPEG", quality=85)
        os.replace(brouillon, sortie)
    return sortie


def copier(image: Path, dossier: Path) -> bool:
    """Copie une image dans le dossier des fonds, sans jamais en écraser une autre. Faux si elle y est déjà."""
    dossier.mkdir(parents=True, exist_ok=True)
    cible, n = dossier / image.name, 2
    while cible.exists():
        if cible.samefile(image) or filecmp.cmp(image, cible, shallow=False):
            return False
        cible = dossier / f"{image.stem} ({n}){image.suffix}"
        n += 1
    brouillon = dossier / f".{cible.name}.tmp"
    try:
        shutil.copyfile(image, brouillon)
        os.replace(brouillon, cible)
    finally:
        brouillon.unlink(missing_ok=True)
    return True


class Fenetre(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=config.NOM, default_width=760, default_height=820,
                         width_request=360, height_request=400)
        self.minuterie = 0
        self.seul: bool | None = None
        self.pastilles_de: tuple | None = None
        self.calcul = 0  # numéro du dernier calcul de pastilles ou de vignettes : les plus vieux sont ignorés
        self.silence = False  # vrai pendant qu'on met l'interface à jour : ses signaux ne sont pas des choix
        self.occupe = False
        self.a_refaire = False
        self.apercu_vu = 0


        self.accent = Gtk.CssProvider()
        fixe = Gtk.CssProvider()
        fixe.load_from_string(CSS)
        for style in (fixe, self.accent):
            Gtk.StyleContext.add_provider_for_display(self.get_display(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.messages = Adw.ToastOverlay()
        self.set_content(self.messages)
        self.connect("close-request", self.fermer)
        for nom, action in (("preferences", self.preferences), ("arreter", self.arreter), ("apropos", self.a_propos)):
            entree = Gio.SimpleAction(name=nom)
            entree.connect("activate", lambda *_, action=action: action())
            self.add_action(entree)
        if session.active():
            self.tableau()
        else:
            self.accueil()

    # --- Première ouverture ---

    def accueil(self) -> None:
        """Rien n'a encore changé sur le bureau : on dit ce qui va se passer, et on attend le feu vert."""
        for nom in ("preferences", "arreter"):
            self.lookup_action(nom).set_enabled(False)
        boite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, halign=Gtk.Align.CENTER)
        exemple = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, css_classes=["apercu"], overflow=Gtk.Overflow.HIDDEN,
                              can_shrink=True, height_request=270, alternative_text="Exemple de carte")
        try:
            petite = vignette(CARTES / "europe.png")
        except OSError:
            petite = None
        if petite:
            exemple.set_filename(str(petite))
        self.commencer = Gtk.Button(label="Commencer", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        self.commencer.connect("clicked", lambda _b: self.mettre_en_route())
        boite.append(exemple)
        boite.append(self.commencer)
        etat = Adw.StatusPage(
            title="Apprenez sans vous en rendre compte", child=boite,
            description="Des cartes se relaient sur votre fond d'écran. Un widget permet d'en changer.\n"
                        "Votre fond actuel est gardé en mémoire : il revient si vous arrêtez l'application.")
        vue = Adw.ToolbarView(content=etat)
        vue.add_top_bar(self._entete())
        self.messages.set_child(vue)

    def mettre_en_route(self) -> None:
        self.commencer.set_sensitive(False)
        self.commencer.set_label("Préparation…")

        def fini(reussi, erreur):
            if reussi:
                self.tableau()
                return
            self.commencer.set_sensitive(True)
            self.commencer.set_label("Commencer")
            self.signaler(erreur or "La mise en route a échoué. Détails : passive-learning enable, dans un terminal.")

        pilote.lancer("enable", fini)

    def arreter(self) -> None:
        def fini(reussi, _erreur):
            if not reussi:
                self.signaler("L'arrêt a échoué. Détails : passive-learning disable, dans un terminal.")
                return
            self._oublier_minuterie()
            self.accueil()
            self.signaler("Passive Learning est arrêté. Votre fond d'écran est revenu.")

        pilote.lancer("disable", fini)

    def a_propos(self) -> None:
        dialogue = Adw.AboutDialog(
            application_name=config.NOM, application_icon=config.APP_ID, version=__version__, developer_name="killianp",
            license_type=Gtk.License.GPL_3_0, website="https://github.com/Killianp-dev/passive-learning",
            issue_url="https://github.com/Killianp-dev/passive-learning/issues", support_url="mailto:contact@killianp-dev.fr",
            comments="Des cartes de géographie en fond d'écran. Apprenez sans vous en rendre compte.")
        dialogue.add_legal_section("Données des cartes", None, Gtk.License.CUSTOM, (
            "Natural Earth (domaine public)\nFuseaux horaires : timezone-boundary-builder, © contributeurs OpenStreetMap (ODbL)\n"
            "Cours d'eau : Sandre, BD Carthage (Licence Ouverte)\nDépartements : IGN, Admin Express (Licence Ouverte)\n"
            "Communes : Insee, 2023 (Licence Ouverte)\nPopulations : ONU, World Population Prospects 2024\n"
            "Religions : Pew Research Center, 2020. Pew Research Center bears no responsibility for the analyses or "
            "interpretations of the data presented here."))
        dialogue.add_legal_section("Fonds d'écran", None, Gtk.License.CUSTOM, GLib.markup_escape_text("\n".join(
            ["Paysages : killianp (GPL-3)", *(f"{c['titre']} : {c['auteur']} ({c['licence']})" for c in credits_fonds().values()),
             "Recadrés et convertis au format 4K. Sources : fonds de GNOME, de KDE Plasma et d'Ubuntu."])))
        dialogue.present(self)

    def _entete(self) -> Adw.HeaderBar:
        menu = Gio.Menu()
        for titre, action in (("Préférences", "win.preferences"), ("Arrêter Passive Learning", "win.arreter"), ("À propos", "win.apropos")):
            menu.append(titre, action)
        entete = Adw.HeaderBar()
        entete.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu", primary=True))
        return entete

    # --- Construction ---

    def tableau(self) -> None:
        for nom in ("preferences", "arreter"):
            self.lookup_action(nom).set_enabled(True)
        self.pastilles_de, self.apercu_vu = None, 0
        self.pilote = pilote.Pilote()
        self.pilote.au_changement = self.rafraichir
        self.pilote.en_erreur = self.signaler
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                       margin_top=12, margin_bottom=24, margin_start=12, margin_end=12)
        self.apercu = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, css_classes=["apercu"], can_shrink=True,
                                  halign=Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN, height_request=200, alternative_text="Aperçu des écrans")
        haut = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.partout = Gtk.Label(css_classes=["dim-label", "caption"], visible=False)
        haut.append(self.apercu)
        haut.append(self.partout)
        page.append(haut)
        page.append(self._disposition())
        page.append(self._rotation())
        page.append(self._couleur())
        page.append(self._fonds())
        page.append(self._cartes())

        vue = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, child=Adw.Clamp(maximum_size=900, child=page)))
        vue.add_top_bar(self._entete())
        self.messages.set_child(vue)

        self.surveille_dossier = None
        self.charger_fonds()
        self.rafraichir()
        self.minuterie = GLib.timeout_add(1000, self.battement)
        if not self.pilote.composition:
            self.recomposer()

    def _disposition(self) -> Gtk.Widget:
        self.disposition = Adw.ToggleGroup(halign=Gtk.Align.CENTER, homogeneous=True, css_classes=["round"])
        for nom, titre in (("single", "Singlescreen"), ("dual", "Dualscreen")):
            self.disposition.add(Adw.Toggle(name=nom, label=titre))
        self.disposition.connect("notify::active-name", lambda *_: self.choisir_disposition())
        return self.disposition

    def _rotation(self) -> Gtk.Widget:
        groupe = Adw.PreferencesGroup()
        self.ligne = Adw.ActionRow(title="")
        self.ligne.set_title_lines(1)
        boutons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for icone, aide, sens in (("go-previous-symbolic", "Carte précédente", -1), ("go-next-symbolic", "Carte suivante", 1)):
            bouton = Gtk.Button(icon_name=icone, tooltip_text=aide, css_classes=["flat", "circular"])
            bouton.connect("clicked", lambda _b, sens=sens: self.pilote.avancer(sens))
            boutons.append(bouton)
        self.pause = Gtk.Button(css_classes=["circular", "suggested-action"])
        self.pause.connect("clicked", lambda _b: self.pilote.basculer_pause())
        boutons.append(self.pause)
        self.ligne.add_suffix(boutons)
        groupe.add(self.ligne)
        return groupe

    def _couleur(self) -> Gtk.Widget:
        self.groupe_couleur = Adw.PreferencesGroup(title="Couleur des cartes")
        boite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=6)
        self.pastilles = Adw.WrapBox(child_spacing=12, line_spacing=12, margin_start=6, margin_top=6)
        self.progression = Gtk.ProgressBar(show_text=True, visible=False)
        boite.append(self.pastilles)
        boite.append(self.progression)
        self.groupe_couleur.add(boite)
        return self.groupe_couleur

    def _fonds(self) -> Gtk.Widget:
        self.groupe_fonds = Adw.PreferencesGroup(title="Fond de l'autre écran")
        ouvrir = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Choisir un autre dossier d'images",
                            css_classes=["flat"], valign=Gtk.Align.CENTER)
        ouvrir.connect("clicked", lambda _b: self.choisir_dossier())
        ajouter = Gtk.Button(label="Ajouter des images…", css_classes=["flat"], valign=Gtk.Align.CENTER)
        ajouter.connect("clicked", lambda _b: self.choisir_images())
        actions = Gtk.Box(spacing=6)
        actions.append(ajouter)
        actions.append(ouvrir)
        self.groupe_fonds.set_header_suffix(actions)
        self.sans_fond = Gtk.Label(label="Rien pour l'instant. « Ajouter des images… » les copie ici.", css_classes=["dim-label"], margin_top=12,
                                   margin_bottom=12, wrap=True, visible=False)
        boite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.rubriques: dict[str, tuple[Gtk.Label, Gtk.FlowBox]] = {}
        for titre in (LIVRES, SIENS):
            etiquette = Gtk.Label(label=titre, xalign=0, css_classes=["heading"], margin_top=12, ellipsize=Pango.EllipsizeMode.MIDDLE)
            grille = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.SINGLE, min_children_per_line=2, max_children_per_line=5,
                                 homogeneous=True, css_classes=["fonds"], activate_on_single_click=True)
            grille.connect("child-activated", self.fond_clique)
            self.rubriques[titre] = etiquette, grille
            boite.append(etiquette)
            boite.append(grille)
        boite.append(self.sans_fond)
        self.groupe_fonds.add(boite)
        return self.groupe_fonds

    def fond_clique(self, grille: Gtk.FlowBox, enfant: Gtk.FlowBoxChild) -> None:
        for _, autre in self.rubriques.values():
            if autre is not grille:
                autre.unselect_all()
        self.choisir_fond(enfant.fichier)

    def _cartes(self) -> Gtk.Widget:
        groupe = Adw.PreferencesGroup()
        self.ligne_cartes = Adw.ExpanderRow(title="Cartes affichées")
        self.bascules: dict[str, Adw.SwitchRow] = {}
        for carte in self.pilote.cfg["ordre"]:
            ligne = Adw.SwitchRow(title=config.nom(carte), active=carte not in self.pilote.cfg["masquees"])
            voir = Gtk.Button(icon_name="view-reveal-symbolic", tooltip_text="Afficher cette carte maintenant",
                              css_classes=["flat"], valign=Gtk.Align.CENTER)
            voir.connect("clicked", lambda _b, carte=carte: self.pilote.montrer(carte))
            ligne.add_prefix(voir)
            ligne.connect("notify::active", lambda *_: self.choisir_cartes())
            self.bascules[carte] = ligne
            self.ligne_cartes.add_row(ligne)
        groupe.add(self.ligne_cartes)
        return groupe

    # --- Affichage ---

    def battement(self) -> bool:
        self.ligne.set_subtitle(self.sous_titre())
        modifie = config.COMPOSITION.stat().st_mtime_ns if config.COMPOSITION.is_file() else 0
        if modifie != self.apercu_vu or self.progression.get_visible():
            self.pilote.lire()
            self.rafraichir()
        return True

    def sous_titre(self) -> str:
        reste = self.pilote.horloge()
        return {"pause": "En pause : cette carte reste affichée", "--:--": "Rotation arrêtée"}.get(reste, f"Prochaine carte dans {reste}")

    def rafraichir(self) -> None:
        p = self.pilote
        self.ligne.set_title(GLib.markup_escape_text(config.nom(p.carte)) if p.carte else "Préparation…")
        self.ligne.set_subtitle(self.sous_titre())
        self.pause.set_icon_name("media-playback-start-symbolic" if p.pause else "media-playback-pause-symbolic")
        self.pause.set_tooltip_text("Reprendre la rotation" if p.pause else "Rester sur cette carte")
        actives = len(config.actives(p.cfg))
        self.ligne_cartes.set_subtitle(f"{actives} sur {len(p.cfg['ordre'])}")

        modifie = config.COMPOSITION.stat().st_mtime_ns if config.COMPOSITION.is_file() else 0
        image = config.CACHE / "apercu.jpg"
        if modifie != self.apercu_vu and image.is_file():
            self.apercu_vu = modifie
            try:
                self.apercu.set_paintable(Gdk.Texture.new_from_filename(str(image)))
            except GLib.Error as err:
                print(f"Aperçu illisible : {err.message}", file=sys.stderr)

        ecrans = p.composition.get("ecrans", [])
        self.seul = config.seul(p.cfg, len(ecrans))
        self.partout.set_visible(self.seul and len(ecrans) > 1)
        self.partout.set_label(f"Affichée sur vos {len(ecrans)} écrans")
        dual = self.disposition.get_toggle_by_name("dual")
        self.silence = True
        dual.set_enabled(len(ecrans) > 1)  # avant le choix : un bouton inactif ne peut pas être sélectionné
        self.disposition.set_active_name("single" if self.seul else "dual")
        self.silence = False
        dual.set_tooltip("Un fond à vous sur un écran, les cartes sur l'autre" if len(ecrans) > 1 else "Demande un second écran")
        self.disposition.get_toggle_by_name("single").set_tooltip("Les cartes partout, dans la couleur de votre choix")
        self.groupe_fonds.set_visible(not self.seul)
        self.groupe_fonds.set_title("Fond de l'autre écran" if len(ecrans) < 3 else "Fond des autres écrans")
        self.groupe_couleur.set_description(
            "Choisissez la couleur de vos cartes." if self.seul else "Tirée du fond choisi. Une autre pastille la remplace.")
        self.charger_pastilles()
        self.montrer_progression()

    def montrer_progression(self) -> None:
        p = self.pilote
        couleur, format_ = p.composition.get("couleur_voulue"), p.composition.get("format_voulu")
        if couleur:
            teinte = couleurs.apparence(couleur)
            self.accent.load_from_string(f":root {{ --accent-bg-color: {teinte}; --accent-color: {couleurs.apparence(couleur, '#E8A0D8')}; }}")
        total = len(p.cfg["ordre"])
        reste = len(rendu.manquantes(p.cfg["ordre"], couleur, format_)) if couleur and format_ else 0
        self.progression.set_visible(reste > 0)
        if reste:
            self.progression.set_fraction((total - reste) / total)
            self.progression.set_text(f"Cartes dans cette couleur : {total - reste} sur {total}")

    # --- Pastilles ---

    def charger_pastilles(self) -> None:
        cfg = self.pilote.cfg
        cle = ("seul", cfg["couleur_seul"]) if self.seul else (cfg["fond"], cfg["couleurs_fonds"].get(cfg["fond"]))
        if cle == self.pastilles_de:
            return
        self.pastilles_de = cle
        if self.seul:
            choix = list(couleurs.AU_CHOIX)
            if cle[1] not in choix:
                choix.append(cle[1])
            self.poser_pastilles(choix, cle[1])
            return
        if not cfg["fond"]:
            self.poser_pastilles([couleurs.ORIGINE], couleurs.ORIGINE)
            return

        def chercher():
            try:
                trouvees = couleurs.extraire(Path(cfg["fond"]))
            except OSError:
                trouvees = [couleurs.ORIGINE]
            GLib.idle_add(finir, trouvees)

        def finir(trouvees):
            if self.pastilles_de == cle:
                self.poser_pastilles(trouvees + ([cle[1]] if cle[1] and cle[1] not in trouvees else []), cle[1] or trouvees[0])

        threading.Thread(target=chercher, daemon=True).start()

    def poser_pastilles(self, choix: list[str], courante: str) -> None:
        while enfant := self.pastilles.get_first_child():
            self.pastilles.remove(enfant)
        premier = None
        regles = []
        for couleur in choix:
            teinte = couleurs.apparence(couleur)
            classe = "c" + teinte[1:]
            regles.append(f".pastille.{classe} {{ background: {teinte}; }}")
            bouton = Gtk.ToggleButton(css_classes=["pastille", classe], active=couleur == courante, tooltip_text=(
                "Magenta d'origine" if couleur == couleurs.ORIGINE else "Gris" if couleur == couleurs.GRIS else teinte))
            if premier:
                bouton.set_group(premier)
            premier = premier or bouton
            bouton.connect("toggled", lambda b, couleur=couleur: b.get_active() and self.choisir_couleur(couleur))
            self.pastilles.append(bouton)
        if not hasattr(self, "teintes"):
            self.teintes = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(self.get_display(), self.teintes, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.teintes.load_from_string("\n".join(regles))
        if self.seul:
            autre = Gtk.Button(label="Autre couleur…", valign=Gtk.Align.CENTER, css_classes=["pill"])
            autre.connect("clicked", lambda _b: self.autre_couleur(courante))
            self.pastilles.append(autre)

    def autre_couleur(self, courante: str) -> None:
        depart = Gdk.RGBA()
        depart.parse(couleurs.apparence(courante))

        def fini(dialogue, resultat):
            try:
                rgba = dialogue.choose_rgba_finish(resultat)
            except GLib.Error:
                return  # fermé sans choisir
            self.choisir_couleur(couleurs.depuis_rgb((rgba.red, rgba.green, rgba.blue)))

        Gtk.ColorDialog(title="Couleur des cartes", with_alpha=False).choose_rgba(self, depart, None, fini)

    def choisir_disposition(self) -> None:
        if not self.silence:
            self.regler(disposition=self.disposition.get_active_name())

    def choisir_couleur(self, couleur: str) -> None:
        cfg = self.pilote.cfg
        if self.seul:
            self.regler(couleur_seul=couleur)
        elif cfg["fond"]:
            self.regler(couleurs_fonds=cfg["couleurs_fonds"] | {cfg["fond"]: couleur})

    # --- Fonds ---

    def charger_fonds(self) -> None:
        cfg = self.pilote.cfg
        dossier = dossier_fonds(cfg)
        rubriques = fonds_proposes(cfg)
        fonds = [fond for images in rubriques.values() for fond in images]
        actuel = Path(cfg["fond"]) if cfg["fond"] else None
        choisi = next((f for f in fonds if f == actuel), None) or next((f for f in fonds if actuel and identiques(f, actuel)), None)
        for titre, (etiquette, grille) in self.rubriques.items():
            grille.remove_all()
            etiquette.set_visible(bool(rubriques[titre]) or titre == SIENS)
        self.rubriques[SIENS][0].set_label(f"{SIENS} · " + str(dossier).replace(str(Path.home()), "~", 1))
        self.sans_fond.set_visible(not rubriques[SIENS])
        self.calcul += 1
        numero = self.calcul
        enfants = {}
        for fond, grille in ((f, self.rubriques[titre][1]) for titre, images in rubriques.items() for f in images):
            image = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, alternative_text=titre_fond(fond), overflow=Gtk.Overflow.HIDDEN)
            image.set_size_request(120, 92)
            # Sans limite, la grille se règle sur la taille réelle de l'image et n'affiche que deux colonnes.
            enfant = Gtk.FlowBoxChild(child=Adw.Clamp(maximum_size=165, tightening_threshold=165, child=image), tooltip_text=titre_fond(fond))
            enfant.fichier = str(fond)
            enfants[fond] = (enfant, image)
            grille.append(enfant)
            if fond == choisi:
                grille.select_child(enfant)

        def remplir():
            for fond in fonds:
                if numero != self.calcul:
                    return
                try:
                    petite = vignette(fond)
                except OSError:
                    petite = None
                GLib.idle_add(poser, fond, petite)

        def poser(fond, petite):
            if numero == self.calcul:
                enfant, image = enfants[fond]
                if petite:
                    image.set_filename(str(petite))
                else:
                    enfant.set_visible(False)

        threading.Thread(target=remplir, daemon=True).start()
        try:
            self.surveille_dossier = Gio.File.new_for_path(str(dossier)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self.surveille_dossier.connect("changed", self.dossier_change)
        except GLib.Error:
            self.surveille_dossier = None

    def dossier_change(self, _surveillance, _fichier, _autre, evenement) -> None:
        if evenement in (Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.DELETED) and not getattr(self, "attente", 0):
            def recharger():
                self.attente = 0
                self.charger_fonds()
                return False
            self.attente = GLib.timeout_add(700, recharger)

    def choisir_fond(self, fichier: str) -> None:
        if fichier != self.pilote.cfg["fond"]:
            self.regler(fond=fichier)

    def choisir_images(self) -> None:
        filtre = Gtk.FileFilter(name="Images")
        for suffixe in sorted(IMAGES):
            filtre.add_suffix(suffixe[1:])
        dialogue = Gtk.FileDialog(title="Ajouter des images", accept_label="Ajouter", default_filter=filtre)

        def fini(d, resultat):
            try:
                choisies = d.open_multiple_finish(resultat)
            except GLib.Error:
                return
            self.ajouter_images([Path(f.get_path()) for f in choisies if f.get_path()])

        dialogue.open_multiple(self, None, fini)

    def ajouter_images(self, images: list[Path]) -> None:
        dossier = dossier_fonds(self.pilote.cfg)

        def travail():
            ajoutees = deja = echecs = 0
            for image in images:
                try:
                    if vignette(image) is None:
                        echecs += 1
                    elif copier(image, dossier):
                        ajoutees += 1
                    else:
                        deja += 1
                except OSError as err:
                    print(f"Copie impossible : {image} ({err})", file=sys.stderr)
                    echecs += 1
            GLib.idle_add(bilan, ajoutees, deja, echecs)

        def bilan(ajoutees, deja, echecs):
            s = lambda n: "s" if n > 1 else ""  # noqa: E731
            phrases = [f"{ajoutees} image{s(ajoutees)} ajoutée{s(ajoutees)}"] if ajoutees else []
            phrases += [f"{deja} déjà dans le dossier"] if deja else []
            phrases += [f"{echecs} impossible{s(echecs)} à ajouter"] if echecs else []
            if phrases:
                self.signaler(", ".join(phrases) + ".")
            if ajoutees:
                self.charger_fonds()

        threading.Thread(target=travail, daemon=True).start()

    def choisir_dossier(self) -> None:
        dialogue = Gtk.FileDialog(title="Dossier des fonds d'écran", initial_folder=Gio.File.new_for_path(str(dossier_fonds(self.pilote.cfg))))

        def fini(d, resultat):
            try:
                choisi = d.select_folder_finish(resultat)
            except GLib.Error:
                return
            self.regler(recomposer=False, dossier_fonds=choisi.get_path())
            self.charger_fonds()

        dialogue.select_folder(self, None, fini)

    # --- Réglages ---

    def regler(self, recomposer: bool = True, **changements) -> None:
        self.pilote.cfg = config.modifier(**changements)
        if recomposer:
            self.recomposer()
        self.rafraichir()

    def recomposer(self) -> None:
        """Un clic pendant une composition en redemande une seule à la fin, avec les derniers réglages."""
        if self.occupe:
            self.a_refaire = True
            return
        self.occupe, self.a_refaire = True, False

        def fini(reussi):
            self.occupe = False
            if self.a_refaire:
                self.recomposer()
                return
            if not reussi:
                self.signaler("Le fond n'a pas pu être changé. Détails : passive-learning refresh, dans un terminal.")
            self.pilote.lire()
            self.rafraichir()

        pilote.recomposer(fini)

    def choisir_cartes(self) -> None:
        if self.silence:
            return
        masquees = [c for c, ligne in self.bascules.items() if not ligne.get_active()]
        if len(masquees) == len(self.bascules):  # il en faut au moins une
            self.silence = True
            for carte, ligne in self.bascules.items():
                ligne.set_active(carte not in self.pilote.cfg["masquees"])
            self.silence = False
            self.signaler("Il faut garder au moins une carte.")
            return
        self.regler(recomposer=False, masquees=masquees)

    def preferences(self) -> None:
        cfg = self.pilote.cfg
        ecrans = self.pilote.composition.get("ecrans", [])
        dialogue = Adw.PreferencesDialog(title="Préférences", search_enabled=False)
        page = Adw.PreferencesPage()
        rotation = Adw.PreferencesGroup(title="Rotation")
        minutes = Adw.SpinRow.new_with_range(1, 240, 1)
        minutes.set_title("Changer de carte toutes les")
        minutes.set_subtitle("en minutes")
        minutes.set_value(cfg["minutes"])
        rotation.add(minutes)
        page.add(rotation)
        groupe = Adw.PreferencesGroup(title="Écrans", visible=len(ecrans) > 1)
        idents = [e["ident"] for e in ecrans]
        porteur = Adw.ComboRow(title="Écran du widget" if self.seul else "Écran des cartes", model=Gtk.StringList.new([e["nom"] for e in ecrans]))
        if self.pilote.composition.get("ident") in idents:
            porteur.set_selected(idents.index(self.pilote.composition["ident"]))
        modes = ["fit_blur", "zoom"]
        mode = Adw.ComboRow(title="Fond d'un autre format que l'écran",
                            model=Gtk.StringList.new(["Entier, sur un flou", "Rogné pour remplir"]))
        mode.set_selected(modes.index(cfg["mode_fond"]) if cfg["mode_fond"] in modes else 0)
        porteur.connect("notify::selected", lambda *_: self.regler(ecran_cartes=idents[porteur.get_selected()]))
        mode.connect("notify::selected", lambda *_: self.regler(mode_fond=modes[mode.get_selected()]))
        groupe.add(porteur)
        groupe.add(mode)
        page.add(groupe)
        dialogue.add(page)

        def fermer(_d):  # à la fermeture seulement : chaque changement relance le timer
            valeur = int(minutes.get_value())
            if valeur != cfg["minutes"]:
                self.regler(recomposer=False, minutes=valeur)
                pilote.regler_intervalle(valeur)
                self.pilote.lire()
                self.rafraichir()

        dialogue.connect("closed", fermer)
        dialogue.present(self)

    def signaler(self, message: str) -> None:
        self.messages.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=6))

    def _oublier_minuterie(self) -> None:
        if self.minuterie:
            GLib.source_remove(self.minuterie)
            self.minuterie = 0

    def fermer(self, _fenetre) -> bool:
        self._oublier_minuterie()
        return False


class Application(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=config.APP_ID)
        self.set_accels_for_action("window.close", ["<Control>w", "<Control>q"])

    def do_activate(self) -> None:
        fenetre = self.get_active_window() or Fenetre(self)
        fenetre.present()


def principal() -> int:
    GLib.set_application_name(config.NOM)
    GLib.set_prgname(config.APP_ID)
    return Application().run([])
