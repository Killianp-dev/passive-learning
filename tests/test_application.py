"""python3 -m unittest discover -s tests   (depuis le dossier de l'application ; ne touche ni au bureau ni aux réglages)"""

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ISOLE = tempfile.TemporaryDirectory()
for _v in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
    os.environ[_v] = f"{_ISOLE.name}/{_v}"
os.environ["GSETTINGS_BACKEND"] = "memory"  # le fond d'écran réel n'est jamais touché
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gi.repository import Gio  # noqa: E402
from PIL import Image  # noqa: E402

from passive_learning import config, couleurs, ecrans, fond, rendu, rotation, session  # noqa: E402
from _gen import theme  # noqa: E402

ROUGE, BLEU = (200, 30, 30), (20, 60, 200)
DEFINITIONS = [(1366, 768), (1920, 1080), (1920, 1200), (2256, 1504), (3440, 1440), (3840, 2160), (5120, 1440), (1080, 1920), (1024, 768)]


def mutter(*voulus, mode=1):
    """Réponse de GNOME pour des écrans (x, y, l, h, échelle, rotation) posés côte à côte."""
    moniteurs, logiques = [], []
    for i, (x, y, l, h, echelle, rotation_) in enumerate(voulus):
        ident = (f"DP-{i}", "ACME", "Ecran", str(i))
        moniteurs.append((ident, [("autre", 800, 600, 60.0, 1.0, [1.0], {}), ("m", l, h, 60.0, 1.0, [1.0], {"is-current": True})], {"display-name": f"Écran {i}"}))
        logiques.append((x, y, echelle, rotation_, i == 0, [ident], {}))
    return 1, moniteurs, logiques, {"layout-mode": mode}


class Ecrans(unittest.TestCase):
    def test_deux_ecrans(self):
        e = ecrans.depuis_mutter(mutter((1920, 0, 1920, 1080, 1.0, 0), (0, 0, 1920, 1080, 1.0, 0)))
        self.assertEqual([(v.prise, v.x, v.l, v.h) for v in e], [("DP-1", 0, 1920, 1080), ("DP-0", 1920, 1920, 1080)])
        self.assertEqual(ecrans.toile(e), (3840, 1080))

    def test_echelles_melangees(self):
        # 4K à 200 % (1920 unités) à gauche d'un 1080p à 100 % : l'image suit l'écran le plus dense.
        e = ecrans.depuis_mutter(mutter((0, 0, 3840, 2160, 2.0, 0), (1920, 0, 1920, 1080, 1.0, 0)))
        self.assertEqual([(v.x, v.l, v.h) for v in e], [(0, 3840, 2160), (3840, 3840, 2160)])

    def test_echelle_fractionnaire_et_mode_physique(self):
        e = ecrans.depuis_mutter(mutter((0, 0, 1920, 1200, 1.25, 0)))
        self.assertEqual((e[0].l, e[0].h), (1920, 1200))
        e = ecrans.depuis_mutter(mutter((0, 0, 3840, 2160, 2.0, 0), (3840, 0, 1920, 1080, 1.0, 0), mode=2))
        self.assertEqual([(v.x, v.l) for v in e], [(0, 3840), (3840, 1920)])

    def test_rotation(self):
        e = ecrans.depuis_mutter(mutter((0, 0, 1920, 1080, 1.0, 1)))
        self.assertEqual((e[0].l, e[0].h), (1080, 1920))

    def test_jumeaux(self):
        etat = mutter((0, 0, 1920, 1080, 1.0, 0), (1920, 0, 1920, 1080, 1.0, 0))
        for logique in etat[2]:
            logique[5][0] = (logique[5][0][0], "ACME", "Ecran", "0")
        self.assertEqual(len({v.ident for v in ecrans.depuis_mutter(etat)}), 2)

    def test_ecran_des_cartes(self):
        e = ecrans.depuis_mutter(mutter(*[(1920 * i, 0, 1920, 1080, 1.0, 0) for i in range(3)]))
        self.assertIs(ecrans.ecran_des_cartes(e, ""), e[2])
        self.assertIs(ecrans.ecran_des_cartes(e, e[0].ident), e[0])
        self.assertIs(ecrans.ecran_des_cartes(e, "débranché"), e[2])


class Composition(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(dir=_ISOLE.name))

    def composer(self, tailles, zone=(0, 0, 1, 1), mode="fit_blur", papier=True, partout=False):
        x, voulus = 0, []
        for l, h in tailles:
            voulus.append((x, 0, l, h, 1.0, 0))
            x += l
        e = ecrans.depuis_mutter(mutter(*voulus))
        format_ = rendu.format_pour(zone[2] * e[-1].l, zone[3] * e[-1].h)
        w, h = (int(v) // 4 for v in format_.split("x"))
        Image.new("RGB", (w, h), ROUGE).save(self.dossier / "carte.png")
        Image.new("RGB", (900, 600), BLEU).save(self.dossier / "fond.png")
        image, rect = fond.composer(e, e[-1], self.dossier / "carte.png", self.dossier / "fond.png" if papier else None, mode,
                                    {e[-1].prise: zone}, "#08010A", partout)
        return e, image, rect, w / h

    def test_carte_entiere_dans_toutes_les_definitions(self):
        for l, h in DEFINITIONS:
            for zone in ((0, 0, 1, 1), (0, 0.03, 1, 0.97), (0.04, 0.03, 0.96, 0.97)):
                with self.subTest(ecran=(l, h), zone=zone):
                    e, image, (x, y, cl, ch), ratio = self.composer([(l, h)], zone)
                    self.assertEqual(image.size, (l, h))
                    self.assertAlmostEqual(cl / ch, ratio, delta=0.01)  # proportions gardées
                    self.assertGreaterEqual(x, int(zone[0] * l))  # sous la barre, à côté du dock
                    self.assertGreaterEqual(y, int(zone[1] * h))
                    self.assertLessEqual(x + cl, l)
                    self.assertLessEqual(y + ch, h)
                    # Les quatre coins de la carte sont à l'écran : rien n'est rogné.
                    for px, py in ((x, y), (x + cl - 1, y), (x, y + ch - 1), (x + cl - 1, y + ch - 1)):
                        self.assertEqual(image.getpixel((px, py)), ROUGE)
                    if theme.RATIO_MIN <= l * zone[2] / (h * zone[3]) <= theme.RATIO_MAX:
                        self.assertGreater(cl * ch / (zone[2] * l * zone[3] * h), 1 - rendu.BANDES - 0.01)

    def test_un_deux_trois_ecrans(self):
        for n in (1, 2, 3):
            e, image, _, _ = self.composer([(1920, 1080)] * n)
            self.assertEqual(image.size, (1920 * n, 1080))
            self.assertEqual(image.getpixel((1920 * n - 960, 540)), ROUGE)
            for i in range(n - 1):
                self.assertEqual(image.getpixel((1920 * i + 960, 540)), BLEU)

    def test_singlescreen_avec_plusieurs_ecrans(self):
        _, image, rect, _ = self.composer([(1920, 1200), (1920, 1080)], partout=True)
        self.assertEqual((image.getpixel((960, 600)), image.getpixel((2880, 540))), (ROUGE, ROUGE))
        self.assertEqual(image.getpixel((960, 20)), (8, 1, 10))  # 16:10 : carte entière, centrée
        self.assertEqual(rect, (0, 0, 1920, 1080))
        dual, single = config.DEFAUT, config.DEFAUT | {"disposition": "single"}
        self.assertEqual([config.seul(dual, 1), config.seul(dual, 2), config.seul(single, 1), config.seul(single, 2)], [True, False, True, True])

    def test_sans_fond(self):
        _, image, _, _ = self.composer([(1920, 1080)] * 2, papier=False)
        self.assertEqual(image.getpixel((960, 540)), (8, 1, 10))

    def test_habillage(self):
        papier = Image.new("RGB", (900, 600), BLEU)
        papier.paste(ROUGE, (0, 0, 900, 30))
        for mode, haut in (("fit_blur", ROUGE), ("zoom", BLEU)):  # zoom rogne le haut d'une photo 3:2
            vu = fond.habiller(papier, 1920, 1080, mode)
            self.assertEqual(vu.size, (1920, 1080))
            self.assertEqual(vu.getpixel((960, 5)), haut)


class Widget(unittest.TestCase):
    def test_place_reservee(self):
        """Dans tous les formats, la zone réservée garde sa taille en pixels et reste à gauche des fiches."""
        for ratio in (4 / 3, 1.5, 1.6, 16 / 9, 2.0, 2.39, 3.5, 0.56):
            w, h = theme.taille(ratio)
            x, y, l, ht = theme.place_widget(w, h)
            self.assertAlmostEqual(l * w, 0.1765 * 3840, delta=1)
            self.assertAlmostEqual(ht * h, 0.0525 * 2160, delta=1)
            self.assertAlmostEqual(x + l, 0.79)
            self.assertLess(y + ht, 1)
            self.assertGreaterEqual(w, 3840 if ratio <= 16 / 9 else 3841)
            self.assertGreaterEqual(h, 2160)


class Couleurs(unittest.TestCase):
    def test_origine_intacte(self):
        self.assertEqual(theme.recolorer("#C24AAD", None), "#C24AAD")
        for hexa in ("#C24AAD", "#08010A", "#FFEAF8", "#45434C"):
            a = theme._rgb(hexa)
            for v, w in zip(a, theme.depuis_oklch(*theme.vers_oklch(a))):
                self.assertAlmostEqual(v, w, delta=0.003)

    def test_lisibilite_de_toutes_les_couleurs(self):
        """Partout, les noms restent lisibles et les pays voisins se distinguent comme sur l'original."""
        pays = ["#4B2462", "#8A3578", "#382058", "#66285A", "#A34C8E", "#623C8C", "#7E2354"]

        def lum(h):
            return sum(k * theme._lin(v) for k, v in zip((0.2126, 0.7152, 0.0722), theme._rgb(h)))

        def lab(h):
            L, c, t = theme.vers_oklch(theme._rgb(h))
            return L, c * math.cos(math.radians(t)), c * math.sin(math.radians(t))

        for couleur in [couleurs.GRIS] + [f"{h}:{v}" for h in range(0, 360, couleurs.PAS) for v in couleurs.VIVACITES[1:]]:
            with self.subTest(couleur=couleur):
                c = theme.lire_couleur(couleur)
                teintes = theme.recolorer_pays(pays, c)
                texte = lum(theme.recolorer("#FFEAF8", c))
                self.assertGreater(min((texte + 0.05) / (lum(t) + 0.05) for t in teintes), 4.0)
                self.assertGreater(min(math.dist(lab(a), lab(b)) for i, a in enumerate(teintes) for b in teintes[i + 1:]), 0.03)

    def test_extraction(self):
        d = Path(_ISOLE.name)
        for nom, rgb, attendu in (("bleu", (30, 80, 220), range(250, 280)), ("vert", (40, 160, 50), range(130, 160)), ("orange", (230, 120, 20), range(40, 70))):
            Image.new("RGB", (200, 100), rgb).save(d / f"{nom}.png")
            self.assertIn(int(couleurs.extraire(d / f"{nom}.png")[0].split(":")[0]), attendu, nom)
        Image.new("RGB", (200, 100), (128, 128, 128)).save(d / "gris.png")
        self.assertEqual(couleurs.extraire(d / "gris.png")[0], couleurs.GRIS)
        self.assertEqual(couleurs.depuis_rgb((0xC2 / 255, 0x4A / 255, 0xAD / 255)), couleurs.ORIGINE)

    def test_modes(self):
        cfg = config.DEFAUT | {"couleur_seul": "250:1.0"}
        self.assertEqual(couleurs.voulue(cfg, seul=True), "250:1.0")
        self.assertEqual(couleurs.voulue(cfg, seul=False), couleurs.ORIGINE)
        self.assertEqual(couleurs.voulue(cfg | {"fond": "/absent.png"}, seul=False), couleurs.ORIGINE)
        self.assertEqual(couleurs.voulue(cfg | {"fond": "/a.png", "couleurs_fonds": {"/a.png": "140:0.5"}}, seul=False), "140:0.5")
        self.assertEqual(couleurs.voulue(cfg | {"couleur_seul": "n'importe quoi"}, seul=True), couleurs.ORIGINE)


class Ajout(unittest.TestCase):
    def test_copie_sans_ecraser(self):
        from passive_learning import fenetre
        source, fonds = Path(tempfile.mkdtemp(dir=_ISOLE.name)), Path(tempfile.mkdtemp(dir=_ISOLE.name)) / "nouveau"
        (source / "a.png").write_bytes(b"un")
        self.assertTrue(fenetre.copier(source / "a.png", fonds))
        self.assertFalse(fenetre.copier(source / "a.png", fonds))  # même contenu : rien à faire
        self.assertFalse(fenetre.copier(fonds / "a.png", fonds))
        (source / "a.png").write_bytes(b"deux")
        self.assertTrue(fenetre.copier(source / "a.png", fonds))
        self.assertEqual({f.name: f.read_bytes() for f in fonds.iterdir()}, {"a.png": b"un", "a (2).png": b"deux"})

    def test_fonds_proposes(self):
        from passive_learning import FONDS, fenetre
        livres, credits = fenetre.lister_fonds(FONDS), fenetre.credits_fonds()
        self.assertEqual(len(livres), 36)
        for f in livres:
            with Image.open(f) as image:
                self.assertEqual(image.size, (3840, 2160), f.name)
        self.assertLessEqual(set(credits), {f.stem for f in livres})
        for nom, credit in credits.items():
            self.assertEqual(set(credit), {"titre", "auteur", "licence", "source"}, nom)
        dossier = Path(tempfile.mkdtemp(dir=_ISOLE.name))
        cfg = config.DEFAUT | {"dossier_fonds": str(dossier)}
        proposes = fenetre.fonds_proposes(cfg)
        self.assertEqual(sorted(proposes[fenetre.LIVRES]), sorted(livres))
        self.assertEqual(len([f for f in proposes[fenetre.LIVRES][:4] if f.stem not in credits]), 4)
        (dossier / "a.png").write_bytes(b"un")
        fenetre.copier(livres[1], dossier)  # déjà livré : une seule vignette
        self.assertEqual(fenetre.fonds_proposes(cfg)[fenetre.SIENS], [dossier / "a.png"])
        locaux = Path(tempfile.mkdtemp(dir=_ISOLE.name))
        (locaux / "b.png").write_bytes(b"deux")
        fenetre.copier(livres[2], locaux)
        with mock.patch.object(config, "FONDS_LOCAUX", locaux):
            self.assertEqual(fenetre.fonds_proposes(cfg)[fenetre.LIVRES], proposes[fenetre.LIVRES] + [locaux / "b.png"])
        vide = fenetre.dossier_fonds(config.DEFAUT)
        self.assertEqual(vide.name, "Passive Learning")
        self.assertEqual(fenetre.lister_fonds(Path(_ISOLE.name) / "absent"), [])
        self.assertEqual(fenetre.titre_fond(FONDS / "nuit-etoilee.jpg"), "Nuit étoilée")
        self.assertEqual(fenetre.titre_fond(FONDS / "altai.jpg"), "Altai, par Alesya Khoteeva")


class Rotation(unittest.TestCase):
    def test_suite(self):
        ordre = ["a", "b", "c", "d"]
        self.assertEqual(rotation.suivante(ordre, "d", ordre), "a")
        self.assertEqual(rotation.suivante(["a", "c"], "b", ordre), "c")  # carte affichée masquée entre-temps
        self.assertEqual(rotation.suivante(["a", "c"], None, ordre), "a")
        self.assertEqual(rotation.suivante(["b"], "b", ordre), "b")

    def test_choix(self):
        cfg = {"ordre": ["a", "b", "c"], "masquees": ["c"]}
        self.assertEqual(rotation.choisir(cfg, "a", False, None), "a")
        self.assertEqual(rotation.choisir(cfg, "b", True, None), "a")
        self.assertEqual(rotation.choisir(cfg, "a", True, "c"), "c")  # demandée à la main : même masquée
        self.assertEqual(rotation.choisir(cfg, "a", True, "inconnue"), "b")

    def test_format_et_planispheres(self):
        self.assertEqual(rendu.format_pour(1920, 1080), rendu.REFERENCE)
        self.assertEqual(rendu.format_pour(1920, 1048), rendu.REFERENCE)  # barre GNOME : bandes négligeables
        self.assertEqual(rendu.format_pour(1920, 1200), "3840x2400")
        self.assertEqual(rendu.chemin("monde", "250:1.0", "5162x2160").parent, rendu.dossier("250:1.0", rendu.REFERENCE))
        self.assertNotEqual(rendu.chemin("europe", "250:1.0", "5162x2160").parent, rendu.dossier("250:1.0", rendu.REFERENCE))

    def test_reglages_abimes(self):
        config.ecrire(config.CONFIG, '{"minutes": "vingt", "ordre": ["europe", "disparue"], "masquees": ["asie"]}')
        cfg = config.lire()
        self.assertEqual((cfg["minutes"], cfg["ordre"][0], "disparue" in cfg["ordre"]), (20, "europe", False))
        self.assertNotIn("asie", config.actives(cfg))
        config.ecrire(config.CONFIG, "pas du json")
        self.assertEqual(config.lire()["ordre"], config.ORDRE)


@unittest.skipIf(Gio.SettingsSchemaSource.get_default() is None
                 or Gio.SettingsSchemaSource.get_default().lookup(fond.SCHEMA, True) is None, "schémas de GNOME absents")
class Session(unittest.TestCase):
    def setUp(self):
        self.bureau = Gio.Settings.new(fond.SCHEMA)
        self.image = Path(_ISOLE.name) / "l'image.png"
        Image.new("RGB", (64, 36), BLEU).save(self.image)
        self.bureau.set_string("picture-uri", self.image.as_uri())
        self.bureau.set_string("picture-uri-dark", self.image.as_uri())
        self.bureau.set_string("picture-options", "zoom")
        config.CONFIG.unlink(missing_ok=True)
        config.FOND_AVANT.unlink(missing_ok=True)
        config.CACHE.mkdir(parents=True, exist_ok=True)
        self.commandes = []
        self.reussite = True

        def systemctl(*args):
            self.commandes.append(args)
            return self.reussite or args[0] in ("disable", "stop")

        for cible, nom, valeur in ((session, "_systemctl", systemctl), (ecrans, "lire", lambda: []),
                                   (rotation, "appliquer", lambda: fond.poser(Image.new("RGB", (64, 36)))),
                                   (session.pilote, "regler_intervalle", lambda _m: None)):
            remplace = mock.patch.object(cible, nom, valeur)
            remplace.start()
            self.addCleanup(remplace.stop)

    def etat(self):
        return [self.bureau.get_string(c) for c in session.CLES]

    def test_aller_retour(self):
        avant = self.etat()
        session.activer()
        self.assertTrue(session.active())
        self.assertEqual(config.lire()["fond"], str(self.image))  # le fond en place habille l'autre écran
        self.assertEqual(self.etat()[2], "spanned")
        session.activer()  # une seconde fois : le fond d'origine n'est pas remplacé par le nôtre
        session.desactiver()
        self.assertFalse(session.active())
        self.assertEqual(self.etat(), avant)

    def test_fond_choisi_entre_temps(self):
        session.activer()
        autre = ["file:///autre.png", "file:///autre.png", "zoom"]
        for cle, valeur in zip(session.CLES, autre):
            self.bureau.set_string(cle, valeur)
        session.desactiver()
        self.assertEqual(self.etat(), autre)

    def test_echec_sans_trace(self):
        avant, self.reussite = self.etat(), False
        with self.assertRaises(session.Echec):
            session.activer()
        self.assertFalse(session.active())
        self.assertEqual(self.etat(), avant)


if __name__ == "__main__":
    unittest.main()
