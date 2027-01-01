#!/usr/bin/env python3
"""Génère les cartes 4K d'apprentissage passif (thème sombre).

Variables d'environnement : PL_TEINTE (« 250:0.9 », teinte OKLCH et vivacité), PL_FORMAT (« 3840x2400 »),
PL_SORTIE (dossier). Sans elles : magenta, 3840×2160, à côté de ce fichier.
"""

from __future__ import annotations

import csv
import datetime
import math
import os
import sys
import zoneinfo

os.environ.setdefault("MPLCONFIGDIR", os.path.join(os.path.dirname(__file__), ".mplconfig"))
os.makedirs(os.environ["MPLCONFIGDIR"], exist_ok=True)

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Rectangle
from PIL import Image, ImageDraw
from shapely.geometry import box as shp_box
from shapely.ops import unary_union

from _gen import engine as E

# Part (%) des chrétiens dans les pays cités par les fiches : Pew Research Center, année 2020.
# Seulement ces quelques chiffres : Pew n'autorise pas à redistribuer son tableau complet.
CHR = {
    "ARG": 88.45, "ARM": 97.31, "AUS": 46.75, "BRA": 80.66, "CAN": 53.32, "CHN": 1.78, "COD": 96.26, "COL": 86.25,
    "DEU": 56.23, "ETH": 61.58, "FRA": 46.47, "GBR": 49.37, "IND": 2.21, "IRN": 0.14, "JPN": 2.25, "LBN": 27.91,
    "MEX": 89.17, "NGA": 43.35, "NZL": 40.32, "PNG": 99.09, "SAU": 4.38, "TUR": 0.14, "USA": 64.01, "ZAF": 85.26,
}


def _pct(value):
    return (f"{value:.0f}" if 10 <= value < 99.5 else f"{value:.1f}".rstrip("0").rstrip(".") if value >= 0.1 else "< 0,1").replace(".", ",") + " %"


def _chr(code):
    return f"~ {_pct(CHR[code])}"


DROMS = [
    ("Guyane", (-54.7, -51.6, 2.05, 5.8)),
    ("Guadeloupe", (-61.85, -60.95, 15.78, 16.55)),
    ("Martinique", (-61.28, -60.78, 14.38, 14.92)),
    ("La Réunion", (55.20, 55.87, -21.42, -20.85)),
    ("Mayotte", (45.01, 45.32, -13.05, -12.62)),
    ("St-Pierre-et-Miquelon", (-56.48, -56.07, 46.74, 47.15)),
    ("Saint-Martin", (-63.17, -62.97, 18.00, 18.13)),
    ("N.-Calédonie", (163.4, 167.7, -22.8, -19.5)),
    ("Polynésie française", (-152.5, -148.8, -18.2, -16.4)),
    ("Wallis-et-Futuna", (-178.35, -176.05, -14.45, -13.18)),
]


# Colonne de droite : carte de situation puis fiches. La carte s’arrête où elle commence.
COL_X, COL_W = 0.803, 0.185


def _fit(core, lon_bias=0.0, lat_bias=0.0, rect=E.MAP_RECT):
    return E.fit_extent(core, lon_bias=lon_bias, lat_bias=lat_bias, aspect=E.aspect_of(rect))


def _side(fig, extent, core, cards, texts=(), title="DANS LE MONDE"):
    fig.add_artist(Rectangle((E.MAP_RECT[2], 0), 1 - E.MAP_RECT[2], 1, facecolor=E.BG, edgecolor="none",
                             transform=fig.transFigure, zorder=70))
    fig.add_artist(plt.Line2D([E.MAP_RECT[2]] * 2, [0.007, 0.993], color=E.COPPER, lw=0.8, alpha=0.6,
                              transform=fig.transFigure, zorder=71))
    gap, top, bot, loc_h = 0.011, 0.974, 0.026, 0.158
    E.locator(fig, [COL_X, top - loc_h, COL_W, loc_h], extent, highlight=core, title=title)
    top -= loc_h + gap
    weights = [len(rows) + 2.4 + (0.9 if note else 0) for _t, rows, note in cards]
    weights += [sum(p.count("\n") + 1.5 for p in paras) + 1.8 for _t, paras in texts]
    unit = (top - bot - gap * (len(weights) - 1)) / sum(weights)
    items = [("card", *c) for c in cards] + [("text", *t) for t in texts]
    for item, weight in zip(items, weights):
        h = weight * unit
        rect = [COL_X, top - h, COL_W, h]
        if item[0] == "card":
            E.panel_card(fig, rect, item[1], item[2], footnote=item[3])
        else:
            E.text_card(fig, rect, item[1], item[2])
        top -= h + gap


DROM_NO = {
    "Guyane": "973",
    "Guadeloupe": "971",
    "Martinique": "972",
    "La Réunion": "974",
    "Mayotte": "976",
    "St-Pierre-et-Miquelon": "975",
    "Saint-Martin": "978",
    "Wallis-et-Futuna": "986",
    "Polynésie française": "987",
    "N.-Calédonie": "988",
}


def _polygon_bits(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        bits = []
        for part in geom.geoms:
            bits.extend(_polygon_bits(part))
        return bits
    return []


def _focus_french_extent(data, extent, near=0.55):
    """Resserre le cadre sur les terres françaises, pour qu’elles remplissent la vignette."""
    lon0, lon1, lat0, lat1 = extent
    window = shp_box(lon0, lat0, lon1, lat1)
    countries = data["countries"]
    if "SOVEREIGNT" not in countries.columns:
        return extent
    french = countries[countries["SOVEREIGNT"] == "France"]
    parts = []
    for geom in french.geometry:
        if geom is None or geom.is_empty or not geom.intersects(window):
            continue
        geoms = geom.geoms if geom.geom_type.startswith("Multi") else (geom,)
        for piece in geoms:
            if piece.is_empty or not piece.intersects(window):
                continue
            cut = piece.intersection(window)
            parts.extend(bit for bit in _polygon_bits(cut) if bit.area > 0)
    if not parts:
        return extent
    largest = max(parts, key=lambda geom: geom.area)
    # Seulement les îles proches : Futuna, à 2° de Wallis, sinon réduit tout à un point.
    keep = [part for part in parts if part.distance(largest) <= near]
    minx, miny, maxx, maxy = unary_union(keep).bounds
    span_x = max(maxx - minx, 0.05)
    span_y = max(maxy - miny, 0.05)
    pad_x = max(span_x * 0.16, 0.025)
    pad_y = max(span_y * 0.16, 0.025)
    return (minx - pad_x, maxx + pad_x, miny - pad_y, maxy + pad_y)


def _inset_grid(fig, data, items, rect, cols=5, title="", zoom_french=False):
    """Encart de mini-cartes encadré, nom sous chaque île."""
    x, y, w, h = rect
    E._frame(fig, rect)
    fig.text(x + 0.007, y + h - 0.009, title, fontproperties=E.FP["semib"], fontsize=8.6,
             color=E.COPPER_BRIGHT, ha="left", va="top", zorder=92)
    rows = (len(items) + cols - 1) // cols
    gap_x, gap_y, label_h = 0.005, 0.006, 0.021
    grid_h = h - 0.036 - 0.008
    cell_w = (w - 0.012 - gap_x * (cols - 1)) / cols
    cell_h = (grid_h - gap_y * (rows - 1)) / rows
    for i, item in enumerate(items):
        name, ext = item[0], item[1]
        r, c = divmod(i, cols)
        cx = x + 0.006 + c * (cell_w + gap_x)
        cy = y + 0.008 + (rows - 1 - r) * (cell_h + gap_y)
        view = _focus_french_extent(data, ext) if zoom_french else ext
        E.mini_map(fig, [cx, cy + label_h, cell_w, cell_h - label_h], data, view, None,
                   labels=item[2] if len(item) > 2 else None, emphasize=zoom_french)
        code = DROM_NO.get(name)
        caption = f"{name}  {code}" if code and zoom_french else name
        size = 7.4
        while size > 5 and E.text_px(caption, "semib", size)[0] > cell_w * E.W:
            size -= 0.2
        fig.text(cx + cell_w / 2, cy + 0.002, caption, fontproperties=E.FP["semib"], fontsize=size,
                 color=E.COPPER_BRIGHT, ha="center", va="bottom", zorder=94)


def _drom_grid(fig, data, rect, cols=5, title="DROM-COM"):
    _inset_grid(fig, data, DROMS, rect, cols=cols, title=title, zoom_french=True)


def _finish(fig, name, foot_x=COL_X, source="", only=None):
    E.add_frame(fig)
    E.footer(fig, source, x=foot_x, only=only)
    return E.save(fig, name)


# ---------------------------------------------------------------------------
# Cartes
# ---------------------------------------------------------------------------

CARD4 = [[0.012 + i * 0.2085, 0.036, 0.2015, 0.186] for i in range(4)]
CARD3 = [[0.012 + i * 0.3275, 0.036, 0.321, 0.186] for i in range(3)]


def _continents(lab):
    """Noms des continents en mer, à côté de leur continent."""
    for lon, lat, name in [
        (-150, 40, "AMÉRIQUE DU NORD"), (-98, -22, "AMÉRIQUE DU SUD"), (-12, -8, "AFRIQUE"),
        (-24, 47, "EUROPE"), (160, 36, "ASIE"), (158, -48, "OCÉANIE"),
    ]:
        lab.spot(lon, lat, name, "continent", 10.5)


def _antarctica(fig, data, rect):
    """Le 7e continent, vu du pôle Sud : la projection plate l’étirait sur toute la largeur."""
    E._frame(fig, rect)
    x, y, w, h = rect
    fig.text(x + 26 / E.W, y + h - 20 / E.H, "ANTARCTIQUE", fontproperties=E.FP["semib"], fontsize=9.2,
             color=E.COPPER_BRIGHT, ha="left", va="top", zorder=94)
    ax = fig.add_axes([x + 0.004, y + 0.008, w - 0.008, h - 0.040])
    ax.set_zorder(91)
    land = data["countries50"][data["countries50"]["ADM0_A3"] == "ATA"].to_crs(3031)
    land = land.buffer(3000)
    land.plot(ax=ax, facecolor=E.C("#8A3578"), edgecolor=E.COPPER_BRIGHT, linewidth=0.8)
    ax.scatter([0], [0], s=16, c="white", edgecolors=E.BG, linewidths=0.5, zorder=5)
    ax.text(1.5e5, 1.2e5, "pôle Sud", fontproperties=E.FP["reg"], fontsize=6.6, color=E.TEXT,
            path_effects=E.HALO, zorder=6)
    ax.set_aspect("equal")
    ax.axis("off")


def carte_monde(data):
    fig = E.new_figure()
    E.title_block(fig, "LE MONDE", "7 continents  ·  5 océans  ·  193 États à l’ONU  ·  8,2 milliards d’êtres humains", plate=False)
    extent = _fit((-180, 180, -57, 84), lat_bias=0.0, rect=E.WORLD_RECT)
    ax = E.map_axes(fig, E.WORLD_RECT)
    E.draw_base_map(
        ax, data, extent, detail="50m", country_labels=6, label_top=9.6, label_low=5.4, leaders="mer", borders=0.95,
        scalebar=(4000, (0.035, 0.07)), before_labels=_continents,
        city_rank=-1,
        rivers="50m", river_rank=3, graticule=20, marine_rank=1,
        world_cities=False,
        include_capitals=False,
        region_rank=1,
        skip_country=["SGS", "WSB", "ESB", "SPM", "PCN", "CYN", "KAB", "ATF", "IOA", "KAS", "HMD", "ALD", "IMN", "FRO", "GUM"],
        extra_cities=[
            (2.35, 48.86, "Paris", True),
            (-0.13, 51.51, "Londres", True),
            (13.41, 52.52, "Berlin", True),
            (12.50, 41.90, "Rome", True),
            (37.62, 55.76, "Moscou", True),
            (-74.0, 40.71, "New York", False),
            (-118.24, 34.05, "Los Angeles", False),
            (-46.63, -23.55, "São Paulo", False),
            (-58.38, -34.60, "Buenos Aires", True),
            (31.24, 30.04, "Le Caire", True),
            (3.38, 6.52, "Lagos", False),
            (28.05, -26.20, "Johannesbourg", False),
            (28.97, 41.01, "Istanbul", False),
            (77.21, 28.61, "New Delhi", True),
            (72.88, 19.08, "Bombay", False),
            (139.69, 35.68, "Tokyo", True),
            (116.40, 39.91, "Pékin", True),
            (151.21, -33.87, "Sydney", False),
        ],
        country_aliases={
            "Timor oriental": "Timor-Leste",
            "République populaire de Chine": "Chine",
            "République démocratique du Congo": "RDC",
            "République centrafricaine": "RCA",
            "République du Congo": "Congo",
            "Papouasie-Nouvelle-Guinée": "Papouasie-N.-G.",
            "Émirats arabes unis": "Émirats",
        },
        marine_skip=[
            "océan pacifique", "océan atlantique", "océan indien",
            "océan arctique", "océan austral",
            "mer de beaufort", "mer du labrador", "mer de baffin",
            "golfe d'alaska", "mer de weddell", "mer de ross",
            "mer d'okhotsk", "mer des philippines", "mer de tasman",
            "mer de chine méridionale", "mer de corail", "mer du japon",
            "mer noire",
        ],
        marine_anchors={
            "mer méditerranée": (18.0, 36.2),
            "mer des caraïbes": (-75.0, 15.0),
            "golfe du mexique": (-90.0, 25.0),
            "mer d'arabie": (62.0, 14.5),
            "mer rouge": (38.5, 20.5),
            "mer caspienne": (51.5, 41.8),
            "golfe du bengale": (87.0, 15.0),
            "baie d'hudson": (-82.0, 59.5),
        },
        extra_marine=[
            (-38.0, 28.0, "océan Atlantique", 9.6),
            (-18.0, -22.0, "océan Atlantique", 8.6),
            (-145.0, 8.0, "océan Pacifique", 9.6),
            (-125.0, -28.0, "océan Pacifique", 8.6),
            (72.0, -20.0, "océan Indien", 9.6),
            (48.0, 78.0, "océan Arctique", 8.2),
            (-32.0, -55.0, "océan Austral", 8.4),
        ],
    )
    _antarctica(fig, data, [0.849, 0.036, 0.139, 0.186])
    E.panel_card(fig, CARD4[0], "Population mondiale", [
        ("Humanité (ONU 2024)", "8,16 Md"),
        ("Estimation 2026", "~ 8,3 Md"),
        ("Asie", "4,81 Md  ·  59 %"),
        ("Afrique", "1,52 Md  ·  19 %"),
        ("Amériques", "1,05 Md  ·  13 %"),
        ("Europe", "745 M  ·  9 %"),
        ("Océanie", "46 M  ·  0,6 %"),
    ], footnote="ONU, World Population Prospects")

    E.panel_card(fig, CARD4[1], "Religions (Pew 2020)", [
        ("Chrétiens", "2,3 Md   28,8 %"),
        ("Musulmans", "~ 2,0 Md   25,6 %"),
        ("Sans religion", "1,9 Md   24,2 %"),
        ("Hindous", "1,2 Md   14,9 %"),
        ("Bouddhistes", "324 M    4,1 %"),
        ("Autres religions", "~ 2,4 %"),
    ], footnote="1er groupe : chrétiens — l’islam croît plus vite")

    E.panel_card(fig, CARD4[2], "Les 5 océans", [
        ("Pacifique", "~ 165 M km²"),
        ("Atlantique", "~ 85 M km²"),
        ("Indien", "~ 70 M km²"),
        ("Austral", "~ 22 M km²"),
        ("Arctique", "~ 15 M km²"),
    ], footnote="L’eau couvre 71 % de la planète")

    E.panel_card(fig, CARD4[3], "Records du monde", [
        ("Plus grand pays", "Russie  ·  17,1 M km²"),
        ("Plus peuplé", "Inde  ·  1,45 Md"),
        ("Plus haut sommet", "Everest  ·  8 849 m"),
        ("Point le plus profond", "fosse des Mariannes  ·  ~ 10 900 m"),
        ("Plus grande île", "Groenland  ·  2,2 M km²"),
        ("Plus grand désert chaud", "Sahara  ·  ~ 9 M km²"),
    ])
    return _finish(fig, "monde.png", foot_x=0.014)


# Villes assez grandes et assez espacées pour rester lisibles à l’échelle de l’Europe.
FR_CITIES = (
    "Marseille", "Lyon", "Toulouse", "Nice", "Nantes", "Strasbourg", "Bordeaux", "Lille",
)
# 75, 92, 93 et 94 sont trop petits : leurs numéros sont dans l’encart.
_PARIS_CODES = {"75", "92", "93", "94"}
_PARIS_ZOOM = (2.10, 2.66, 48.65, 49.05)
# Les 13 régions métropolitaines ; deux régions voisines n’ont jamais la même teinte.
REGIONS = {
    "Hauts-de-France": "02 59 60 62 80",
    "Normandie": "14 27 50 61 76",
    "Île-de-France": "75 77 78 91 92 93 94 95",
    "Grand Est": "08 10 51 52 54 55 57 67 68 88",
    "Bretagne": "22 29 35 56",
    "Pays de la Loire": "44 49 53 72 85",
    "Centre-Val de Loire": "18 28 36 37 41 45",
    "Bourgogne-Franche-Comté": "21 25 39 58 70 71 89 90",
    "Nouvelle-Aquitaine": "16 17 19 23 24 33 40 47 64 79 86 87",
    "Auvergne-Rhône-Alpes": "01 03 07 15 26 38 42 43 63 69 73 74",
    "Occitanie": "09 11 12 30 31 32 34 46 48 65 66 81 82",
    "Provence-Alpes-Côte d’Azur": "04 05 06 13 83 84",
    "Corse": "2A 2B",
}
_DEPTS_GDF = None


def _departements():
    global _DEPTS_GDF
    if _DEPTS_GDF is None:
        gdf = gpd.read_file(E.DATA / "departements_metropole.geojson")
        gdf["code"] = gdf["code"].astype(str)
        of = {code: region for region, codes in REGIONS.items() for code in codes.split()}
        gdf["region"] = gdf["code"].map(of)
        assert gdf["region"].notna().all()
        _DEPTS_GDF = gdf
    return _DEPTS_GDF


def _french_cities(places, names):
    rows = places[(places["ADM0_A3"] == "FRA") & (places["NAME_FR"].isin(names))]
    rows = rows.sort_values("POP_MAX", ascending=False).drop_duplicates("NAME_FR")
    return [(float(r.geometry.x), float(r.geometry.y), r["NAME_FR"]) for _, r in rows.iterrows()]


def _draw_paris_inset(fig, depts, rect, fs=8.4):
    """Petite couronne agrandie : 75, 92, 93, 94."""
    x, y, w, h = rect
    E._frame(fig, rect, z=88)
    fig.text(x + 0.005, y + h - 0.007, "PARIS", fontproperties=E.FP["semib"], fontsize=fs - 0.6,
             color=E.COPPER_BRIGHT, ha="left", va="top", zorder=94)
    inner = [x + 0.004, y + 0.007, w - 0.008, h - 0.036]
    ax = fig.add_axes(inner)
    ax.set_zorder(91)
    zoom = E.fit_extent((2.14, 2.60, 48.67, 49.02), aspect=E.aspect_of(inner))
    near = depts[depts.intersects(shp_box(*[zoom[i] for i in (0, 2, 1, 3)]))]
    focus = depts[depts["code"].isin(_PARIS_CODES)]
    near.plot(ax=ax, facecolor=E.C("#35265C"), edgecolor=E.ADMIN1, linewidth=0.5, zorder=2)
    shades = {"75": E.C("#C24AAD"), "92": E.C("#7A2348"), "93": E.C("#5E3E8C"), "94": E.C("#8A3578")}
    focus.plot(ax=ax, facecolor=[shades[c] for c in focus["code"]], edgecolor=E.BORDER, linewidth=1.0, zorder=3)
    E.set_geo_view(ax, zoom)
    for _, row in focus.iterrows():
        point = row.geometry.representative_point()
        ax.text(point.x, point.y, row["code"], fontproperties=E.FP["semib"], fontsize=fs, color=E.TEXT,
                ha="center", va="center", zorder=5, path_effects=E.HALO)


def _plot_departements(ax, extent, width=0.45):
    depts = _departements()
    depts.boundary.plot(ax=ax, color=E.BG, linewidth=width * 2.6, alpha=0.6, zorder=4.4)
    depts.boundary.plot(ax=ax, color=E.ADMIN1, linewidth=width, alpha=0.8, zorder=4.5)
    x0, x1, y0, y1 = _PARIS_ZOOM
    ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, edgecolor=E.BORDER, linewidth=0.9, zorder=12))
    E.set_geo_view(ax, extent)
    return depts


def _europe_france(data):
    """Quelques grandes villes, une fois « FRANCE » posé ; le détail est sur les cartes de France."""
    def draw(lab):
        for lon, lat, name in _french_cities(data["places"], FR_CITIES):
            lab.city(lon, lat, name, False, fs=6.8)

    return draw


EU_REPERES = [0.014, 0.036, 0.215, 0.215]


def carte_europe(data):
    fig = E.new_figure()
    title = E.title_block(fig, "EUROPE", "Atlantique  ·  Scandinavie  ·  Balkans  ·  Union européenne  ·  UTC+0 à UTC+3")
    core = (-30, 42, 34.4, 71.4)
    extent = _fit(core, lon_bias=-0.75, lat_bias=0)
    ax = E.map_axes(fig)
    draw_france = _europe_france(data)
    E.draw_base_map(
        ax, data, extent, reserve=[title, EU_REPERES], scalebar=(500, (0.025, 0.6)),
        detail="10m", country_labels=7, city_rank=2,
        rivers="10m", river_rank=5, graticule=10, marine_rank=4,
        world_cities=False, after_countries=draw_france,
        skip_country=["ESB", "WSB", "GIB", "JEY", "GGY", "IMN", "ALD", "CNM", "CYN"],
        skip_cities=["Akrotiri", "Dhekelia", "La Haye", "The Hague", *FR_CITIES],
        marine_skip=[
            "mer du labrador", "mer des sargasses", "détroit de davis",
            "canal de bristol", "mer des hébrides", "mer caspienne",
            "mer des baléares", "mer d'irlande", "mer blanche",
        ],
        marine_anchors={
            "océan atlantique": (-18.5, 53.2),
            "mer méditerranée": (8.2, 39.15),
            "mer du nord": (3.8, 56.3),
            "mer baltique": (19.4, 57.9),
            "mer noire": (30.4, 43.35),
            "mer de norvège": (4.8, 65.4),
            "mer de barents": (24.5, 70.75),
            "golfe de gascogne": (-5.5, 45.15),
            "manche": (-3.6, 49.85),
            "mer adriatique": (16.6, 42.9),
            "mer tyrrhénienne": (11.7, 40.45),
            "mer égée": (25.35, 38.05),
            "mer ionienne": (18.6, 38.15),
            "golfe de botnie": (20.0, 62.3),
            "golfe de finlande": (25.6, 59.85),
            "golfe du lion": (4.0, 42.52),
            "mer du groenland": (-16.0, 70.2),
        },
    )
    E.panel_card(fig, EU_REPERES, "À retenir", [
        ("Union européenne", "27 pays"),
        ("Zone euro", "21 pays"),
        ("Plus long fleuve", "Volga  ·  ~ 3 530 km"),
        ("Plus haut sommet", "Elbrouz  ·  5 642 m"),
        ("Plus petit État", "Vatican  ·  0,44 km²"),
        ("Plus septentrional", "Norvège"),
    ], footnote="France en détail : cartes « France »")

    cards = [
        ("France", [
            ("Capitale", "Paris"),
            ("Population", "69,1 M (2026)"),
            ("Superficie", "551 695 km² (métropole)"),
            ("Langue", "français"),
            ("Monnaie", "euro"),
            ("Fuseau", "UTC+1 / +2"),
            ("Chrétiens", _chr("FRA")),
        ], "dont 66,8 M en métropole"),
        ("Allemagne", [
            ("Capitale", "Berlin"),
            ("Population", "83,6 M"),
            ("Superficie", "357 000 km²"),
            ("Langue", "allemand"),
            ("Monnaie", "euro"),
            ("Fuseau", "UTC+1 / +2"),
            ("Chrétiens", _chr("DEU")),
        ], "Pays le plus peuplé de l’UE"),
        ("Royaume-Uni", [
            ("Capitale", "Londres"),
            ("Population", "69,3 M"),
            ("Superficie", "244 000 km²"),
            ("Langue", "anglais"),
            ("Monnaie", "livre GBP"),
            ("Fuseau", "UTC+0 / +1"),
            ("Chrétiens", _chr("GBR")),
        ], "Greenwich : méridien d’origine 0°"),
        ("UTC en Europe", [
            ("UTC+0", "Royaume-Uni, Irlande, Portugal, Islande"),
            ("UTC+1", "France, Allemagne, Italie, Espagne (CET)"),
            ("UTC+2", "Finlande, Grèce, Roumanie, Ukraine (EET)"),
            ("UTC+3", "Moscou, Biélorussie, Turquie"),
            ("Été", "+1 h, sauf Islande et zone UTC+3"),
        ], "Heures d’hiver"),
    ]
    _side(fig, extent, core, cards)
    return _finish(fig, "europe.png")


AF_ILES = [0.014, 0.036, 0.345, 0.225]


def carte_afrique(data):
    fig = E.new_figure()
    title = E.title_block(fig, "AFRIQUE", "Sahara  ·  Nil  ·  Grand Rift  ·  Réunion  ·  Mayotte  ·  Comores  ·  54 États")
    core = (-26, 58, -36, 38.5)
    extent = _fit(core, lon_bias=-0.55, lat_bias=0)
    ax = E.map_axes(fig)
    comores_ext = (43.12, 45.42, -13.10, -11.28)
    mayotte_ext = (45.01, 45.32, -13.05, -12.62)
    reunion_ext = (55.20, 55.87, -21.42, -20.85)
    E.draw_base_map(
        ax, data, extent, reserve=[title, *[AF_ILES]], scalebar=(1000, (0.1, 0.36)),
        detail="10m", country_labels=7, city_rank=2,
        rivers="10m", river_rank=4, graticule=10, marine_rank=4,
        world_cities=False, skip_country=["FRA", "WSB", "ESB", "CYN"],
        skip_cities=["Saint-Denis", "Kinshasa", "Brazzaville"],
        extra_cities=[
            (43.255, -11.704, "Moroni", True),
            (45.228, -12.782, "Mayotte (FR)", False),
            (55.52, -21.12, "La Réunion (FR)", False),
            (47.536, -18.879, "Antananarivo", True),
            (15.30, -4.30, "Kinshasa / Brazzaville", True),
        ],
        country_aliases={
            "République démocratique du Congo": "RDC",
            "République du Congo": "Congo",
            "République centrafricaine": "RCA",
            "Guinée équatoriale": "Guinée éq.",
            "Sao Tomé-et-Principe": "Sao Tomé",
        },
        marine_skip=[
            "mer caspienne", "golfe persique", "golfe d'oman", "mer d'arabie",
            "mer tyrrhénienne", "mer ionienne", "mer égée", "mer de crète",
            "golfe de masira", "baie de sainte-hélène", "mer rouge", "mer méditerranée",
        ],
        marine_anchors={
            "océan indien": (51.5, -8.5),
            "golfe de guinée": (2.8, 1.2),
            "canal du mozambique": (41.2, -17.8),
            "golfe d'aden": (47.8, 12.4),
            "détroit de gibraltar": (-6.0, 35.9),
            "golfe de gabès": (11.2, 34.0),
        },
        extra_marine=[
            (-21.0, 14.0, "océan Atlantique", 8.0),
            (-18.0, -8.0, "océan Atlantique", 7.2),
            (8.0, 36.35, "mer Méditerranée", 6.8),
            (38.3, 20.6, "mer Rouge", 6.8),
        ],
    )

    cards = [
        ("Nigeria", [
            ("Capitale", "Abuja"),
            ("Population", "233 M"),
            ("Superficie", "924 000 km²"),
            ("Langue", "anglais"),
            ("Monnaie", "naira NGN"),
            ("Fuseau", "UTC+1"),
            ("Chrétiens", _chr("NGA")),
        ], "Pays le plus peuplé d’Afrique"),
        ("Égypte", [
            ("Capitale", "Le Caire"),
            ("Population", "117 M"),
            ("Superficie", "1,01 M km²"),
            ("Langue", "arabe"),
            ("Monnaie", "livre EGP"),
            ("Fuseau", "UTC+2 / +3"),
            ("Chrétiens", "~ 5 % (coptes)"),
        ], "Nil : ~ 6 650 km, plus long fleuve d’Afrique"),
        ("Afrique du Sud", [
            ("Capitale", "Pretoria"),
            ("Population", "64 M"),
            ("Superficie", "1,22 M km²"),
            ("Langues", "12 officielles"),
            ("Monnaie", "rand ZAR"),
            ("Fuseau", "UTC+2"),
            ("Chrétiens", _chr("ZAF")),
        ], "3 capitales : Pretoria, Le Cap, Bloemfontein"),
        ("Chrétiens en Afrique", [
            ("RDC", f"{_chr('COD')}  ·  92 M"),
            ("Nigeria", f"{_chr('NGA')}  ·  93 M"),
            ("Éthiopie", f"{_chr('ETH')}  ·  Église du IVe s."),
            ("Kenya / Ouganda", "~ 86 %  /  ~ 88 %"),
        ], None),
        ("À retenir", [
            ("Plus haut sommet", "Kilimandjaro  ·  5 895 m"),
            ("Plus grand pays", "Algérie  ·  2,38 M km²"),
            ("Plus grand lac", "Victoria  ·  ~ 68 000 km²"),
            ("Plus grande île", "Madagascar"),
            ("Jamais colonisée", "Éthiopie (occupée 1936–1941)"),
        ], None),
    ]
    _side(fig, extent, core, cards)
    _inset_grid(
        fig, data,
        [
            (
                "Archipel des Comores",
                comores_ext,
                [
                    (43.255, -11.704, "Grande Comore"),
                    (43.74, -12.31, "Mohéli"),
                    (44.43, -12.21, "Anjouan"),
                    (45.17, -12.83, "Mayotte (FR)"),
                ],
            ),
            (
                "Mayotte",
                mayotte_ext,
                [(45.228, -12.782, "Mamoudzou")],
            ),
            (
                "La Réunion",
                reunion_ext,
                [(55.452, -20.879, "Saint-Denis")],
            ),
        ],
        AF_ILES,
        cols=3,
        title="RÉUNION  ·  MAYOTTE  ·  COMORES",
    )
    return _finish(fig, "afrique.png")


def carte_asie(data):
    fig = E.new_figure()
    title = E.title_block(fig, "ASIE", "Chine  ·  Inde  ·  Japon  ·  Himalaya  ·  Asie du Sud-Est  ·  59 % de l’humanité")
    core = (26, 148, -11.5, 60)
    extent = _fit(core, lon_bias=0, lat_bias=0)
    ax = E.map_axes(fig)
    E.draw_base_map(
        ax, data, extent, reserve=[title, *[]], scalebar=(2000, (0.3, 0.05)),
        detail="10m", country_labels=6, city_rank=2,
        rivers="50m", river_rank=4, graticule=10, marine_rank=4,
        admin1_iso=["CHN", "IND"], admin1_labels=["CHN", "IND"],
        world_cities=False,
        skip_country=["FRA", "IOT", "MNP", "GUM", "WSB", "ESB", "HKG", "MAC", "KAB", "IOA", "KAS", "CNM", "SCR", "PGA", "CYN"],
        skip_cities=["Akrotiri", "Dhekelia"],
        extra_cities=[
            (116.40, 39.91, "Pékin", True),
            (139.69, 35.68, "Tokyo", True),
            (77.21, 28.61, "New Delhi", True),
        ],
        country_aliases={
            "République populaire de Chine": "Chine",
            "Émirats arabes unis": "Émirats",
            "Timor oriental": "Timor-Leste",
        },
        marine_skip=[
            "mer baltique", "mer méditerranée", "mer égée", "mer ionienne",
            "mer de crète", "canal du mozambique", "golfe de syrte",
            "golfe de riga", "golfe de carpentarie", "golfe joseph bonaparte",
            "golfe de papouasie", "mer des salomon", "mer de bismarck",
            "grande barrière de corail", "mers intérieures de la côte occidentale de l'écosse",
            "golfe de masira", "baie kronotski", "golfe de chelikhov",
            "mer des laquedives",
        ],
        marine_anchors={
            "océan pacifique": (126.5, 10.0),
            "mer d'arabie": (62.0, 14.5),
            "golfe du bengale": (88.0, 14.0),
            "mer de chine méridionale": (113.5, 12.0),
            "mer de chine orientale": (124.0, 29.5),
            "mer du japon": (129.5, 40.0),
            "mer jaune": (123.0, 35.2),
            "mer des philippines": (128.0, 17.0),
            "mer caspienne": (51.2, 41.8),
            "golfe persique": (52.0, 26.4),
            "mer rouge": (38.4, 20.5),
            "mer d'okhotsk": (145.0, 54.0),
            "mer de java": (110.5, -6.0),
            "mer d'andaman": (96.0, 10.5),
            "golfe de thaïlande": (101.2, 9.2),
            "mer de célèbes": (121.5, 2.5),
            "détroit de malacca": (100.5, 3.2),
            "golfe d'aden": (48.0, 12.6),
            "mer de timor": (126.0, -11.0),
            "mer d'arafura": (134.0, -8.5),
            "mer de banda": (128.0, -5.0),
            "mer noire": (34.5, 43.2),
            "golfe du tonkin": (108.0, 19.5),
            "détroit de taïwan": (120.0, 23.5),
            "mer de corail": (150.0, -16.0),
        },
        extra_marine=[
            (91.0, -9.5, "océan Indien", 8.0),
        ],
    )

    cards = [
        ("Chine", [
            ("Capitale", "Pékin"),
            ("Population", "1,42 Md"),
            ("Superficie", "9,60 M km²"),
            ("Langue", "mandarin"),
            ("Monnaie", "yuan CNY"),
            ("Fuseau", "UTC+8 (tout le pays)"),
            ("Chrétiens", _chr("CHN")),
        ], "Un seul fuseau officiel malgré 5 fuseaux « naturels »"),
        ("Inde", [
            ("Capitale", "New Delhi"),
            ("Population", "1,45 Md"),
            ("Superficie", "3,29 M km²"),
            ("Langues", "hindi, anglais…"),
            ("Monnaie", "roupie INR"),
            ("Fuseau", "UTC+5:30"),
            ("Chrétiens", _chr("IND")),
        ], "Pays le plus peuplé du monde depuis 2023"),
        ("Japon", [
            ("Capitale", "Tokyo"),
            ("Population", "124 M"),
            ("Superficie", "378 000 km²"),
            ("Langue", "japonais"),
            ("Monnaie", "yen JPY"),
            ("Fuseau", "UTC+9"),
            ("Chrétiens", _chr("JPN")),
        ], "Archipel de 14 125 îles (recomptage de 2023)"),
        ("Religions d’Asie-Pacifique", [
            ("Hindous", "99 % des hindous du monde"),
            ("Bouddhistes", "98 % des bouddhistes"),
            ("Musulmans", "59 % des musulmans"),
            ("Chrétiens", "Philippines 91 %  ·  Corée du Sud 32 %"),
        ], None),
        ("À retenir", [
            ("Plus haut sommet", "Everest  ·  8 849 m"),
            ("Plus long fleuve", "Yangtsé  ·  ~ 6 300 km"),
            ("Lac le plus profond", "Baïkal  ·  1 642 m"),
            ("4e pays du monde", "Indonésie  ·  283 M"),
        ], None),
    ]
    _side(fig, extent, core, cards)
    return _finish(fig, "asie.png")


def _antilles(lab):
    """Les DROM n’ont pas de nom propre dans les données : ils y sont tous « France »."""
    for lon, lat, name in [(-61.55, 16.2, "GUADELOUPE (FR)"), (-61.0, 14.65, "MARTINIQUE (FR)")]:
        lab.leader(lab.px(lon, lat), [name], "country", 6.4, max_land=0.12)


def carte_anord(data):
    fig = E.new_figure()
    title = E.title_block(fig, "AMÉRIQUE DU NORD", "Alaska  ·  Groenland  ·  Caraïbes  ·  Rocheuses  ·  UTC-10 à UTC-2")
    core = (-168, -52, 7, 74)
    extent = _fit(core, lon_bias=0.1, lat_bias=0)
    ax = E.map_axes(fig)
    E.draw_base_map(
        ax, data, extent, reserve=[title, *[]], scalebar=(1000, (0.1, 0.1)),
        detail="10m", country_labels=6, city_rank=3,
        rivers="50m", river_rank=4, graticule=10, marine_rank=1,
        admin1_iso=["USA", "CAN", "MEX"],
        admin1_labels=["USA", "CAN", "MEX"],
        skip_country=["FRA", "NLD"], before_labels=_antilles,
        region_skip=["Alaska", "Floride"],
    )

    cards = [
        ("Canada", [
            ("Capitale", "Ottawa"),
            ("Population", "41,5 M"),
            ("Superficie", "9,98 M km²"),
            ("Langues", "anglais, français"),
            ("Monnaie", "dollar CAD"),
            ("Fuseaux", "UTC-7 à UTC-3:30"),
            ("Chrétiens", _chr("CAN")),
        ], "2e plus grand pays du monde"),
        ("États-Unis", [
            ("Capitale", "Washington"),
            ("Population", "341 M"),
            ("Superficie", "9,83 M km²"),
            ("Langue", "anglais"),
            ("Monnaie", "dollar USD"),
            ("Fuseaux", "UTC-10 à UTC-5 (hiver)"),
            ("Chrétiens", _chr("USA")),
        ], "~ 217 M de chrétiens, 1er rang mondial"),
        ("Mexique", [
            ("Capitale", "Mexico"),
            ("Population", "131 M"),
            ("Superficie", "1,96 M km²"),
            ("Langue", "espagnol"),
            ("Monnaie", "peso MXN"),
            ("Fuseaux", "UTC-8 à UTC-5"),
            ("Chrétiens", _chr("MEX")),
        ], "~ 113 M de chrétiens, 3e rang mondial"),
    ]
    cards.append(("À retenir", [
        ("Plus haut sommet", "Denali  ·  6 190 m"),
        ("Plus grand lac", "Supérieur  ·  82 000 km²"),
        ("Plus grande île", "Groenland (Danemark)"),
        ("États-Unis", "50 États + Washington"),
        ("Canada", "10 provinces, 3 territoires"),
        ("Canal de Panama", "relie Atlantique et Pacifique"),
    ], "Caraïbes en détail : carte « Petits États »"))
    _side(fig, extent, core, cards)
    return _finish(fig, "amerique-du-nord.png")


AS_GUY = [0.014, 0.036, 0.150, 0.270]


def carte_asud(data):
    fig = E.new_figure()
    title = E.title_block(fig, "AMÉRIQUE DU SUD", "Amazonie  ·  Andes  ·  Patagonie  ·  Guyane  ·  UTC-5 à UTC-2")
    core = (-85, -33, -56, 14)
    extent = _fit(core, lon_bias=-0.15, lat_bias=0)
    ax = E.map_axes(fig)
    E.draw_base_map(
        ax, data, extent, reserve=[title, *[AS_GUY]], scalebar=(1000, (0.08, 0.36)),
        detail="10m", country_labels=5, city_rank=3,
        rivers="10m", river_rank=4, graticule=10, marine_rank=1,
        admin1_iso=["BRA", "ARG"], admin1_labels=["BRA", "ARG"],
        skip_country=["FRA", "SGS", "NLD"],
        before_labels=lambda lab: lab.leader(lab.px(-53.1, 4.0), ["GUYANE (FR)"], "country", 7.4, max_land=0.12),
    )

    cards = [
        ("Brésil", [
            ("Capitale", "Brasilia"),
            ("Population", "212 M"),
            ("Superficie", "8,51 M km²"),
            ("Langue", "portugais"),
            ("Monnaie", "réal BRL"),
            ("Fuseaux", "UTC-5 à UTC-2"),
            ("Chrétiens", _chr("BRA")),
        ], "~ 168 M de chrétiens, 2e rang mondial"),
        ("Argentine", [
            ("Capitale", "Buenos Aires"),
            ("Population", "46 M"),
            ("Superficie", "2,78 M km²"),
            ("Langue", "espagnol"),
            ("Monnaie", "peso ARS"),
            ("Fuseau", "UTC-3"),
            ("Chrétiens", _chr("ARG")),
        ], "2e pays d’Amérique du Sud par la superficie"),
        ("Colombie", [
            ("Capitale", "Bogotá"),
            ("Population", "53 M"),
            ("Superficie", "1,14 M km²"),
            ("Langue", "espagnol"),
            ("Monnaie", "peso COP"),
            ("Fuseau", "UTC-5"),
            ("Chrétiens", _chr("COL")),
        ], None),
        ("À retenir", [
            ("Plus haut sommet", "Aconcagua  ·  6 961 m"),
            ("Amazone", "~ 6 400 km, 1er débit du monde"),
            ("Lac Titicaca", "3 812 m d’altitude"),
            ("Sans accès à la mer", "Bolivie, Paraguay"),
            ("Bolivie", "2 capitales : La Paz et Sucre"),
            ("Guyane", "département français  ·  UTC-3"),
        ], None),
    ]
    _side(fig, extent, core, cards)
    _inset_grid(fig, data, [("Guyane", (-54.7, -51.6, 2.05, 5.8), [(-52.33, 4.92, "Cayenne")])],
                AS_GUY, cols=1, title="DROM", zoom_french=True)
    return _finish(fig, "amerique-du-sud.png")


OC_ILES = [0.014, 0.036, 0.325, 0.215]


def carte_oceanie(data):
    fig = E.new_figure()
    title = E.title_block(fig, "OCÉANIE", "Australie  ·  Mélanésie  ·  Polynésie  ·  ligne de changement de date")
    core = (108, 180, -48, 2)
    extent = _fit(core, lon_bias=0, lat_bias=0)
    ax = E.map_axes(fig)
    poly_ext = (-152.5, -148.8, -18.2, -16.4)
    ncal_ext = (163.4, 167.7, -22.8, -19.5)
    fiji_ext = (176.8, 179.95, -19.35, -16.05)
    E.draw_base_map(
        ax, data, extent, reserve=[title, *[OC_ILES]], scalebar=(1000, (0.63, 0.045)),
        detail="10m", country_labels=6, city_rank=2,
        rivers="50m", river_rank=5, graticule=10, marine_rank=4,
        admin1_iso=["AUS"], admin1_labels=["AUS"],
        world_cities=False,
        skip_country=["IOA", "ATC", "CSI", "NFK"],
        extra_cities=[
            (153.03, -27.47, "Brisbane", False),
            (138.60, -34.93, "Adélaïde", False),
            (130.84, -12.46, "Darwin", False),
            (147.33, -42.88, "Hobart", False),
            (133.88, -23.70, "Alice Springs", False),
        ],
        country_aliases={
            "Papouasie-Nouvelle-Guinée": "Papouasie-N.-G.",
            "Timor oriental": "Timor-Leste",
        },
        marine_skip=[
            "mer de chine méridionale", "détroit de singapour", "détroit de malacca",
            "détroit de macassar", "baie de l'abondance", "golfe joseph bonaparte",
            "golfe de papouasie", "mer des laquedives", "mer des moluques",
            "mer de seram",
        ],
        marine_anchors={
            "océan indien": (95.0, -22.0),
            "océan pacifique": (151.8, -11.0),
            "mer de tasman": (152.8, -38.2),
            "mer de corail": (150.5, -18.0),
            "mer de timor": (124.5, -12.0),
            "mer d'arafura": (135.5, -9.5),
            "golfe de carpentarie": (139.2, -14.2),
            "grande baie australienne": (131.0, -35.5),
            "mer de banda": (128.5, -5.2),
            "mer de java": (110.5, -6.2),
            "mer de célèbes": (122.0, -1.2),
            "mer des salomon": (153.2, -7.4),
            "mer de bismarck": (148.0, -3.8),
        },
        extra_marine=[
            (154.8, -32.0, "océan Pacifique", 7.4),
            (146.8, -14.2, "Grande Barrière", 5.8),
        ],
    )

    cards = [
        ("Australie", [
            ("Capitale", "Canberra"),
            ("Population", "27,2 M"),
            ("Superficie", "7,69 M km²"),
            ("Langue", "anglais"),
            ("Monnaie", "dollar AUD"),
            ("Fuseaux", "UTC+8 à UTC+11"),
            ("Chrétiens", _chr("AUS")),
        ], "Continent-île, 6 États + 2 territoires"),
        ("Nouvelle-Zélande", [
            ("Capitale", "Wellington"),
            ("Population", "5,3 M"),
            ("Superficie", "268 000 km²"),
            ("Langues", "anglais, māori"),
            ("Monnaie", "dollar NZD"),
            ("Fuseau", "UTC+12 / +13"),
            ("Chrétiens", _chr("NZL")),
        ], None),
        ("Papouasie-Nouvelle-Guinée", [
            ("Capitale", "Port Moresby"),
            ("Population", "10,6 M"),
            ("Superficie", "463 000 km²"),
            ("Langue", "anglais, tok pisin"),
            ("Monnaie", "kina PGK"),
            ("Fuseaux", "UTC+10 / +11"),
            ("Chrétiens", _chr("PNG")),
        ], "Plus de 800 langues : record du monde"),
        ("À retenir", [
            ("Plus haut sommet", "Puncak Jaya  ·  4 884 m"),
            ("Grande Barrière", "2 300 km de corail"),
            ("N.-Calédonie", "UTC+11"),
            ("Polynésie française", "UTC-10, de l’autre côté de la ligne"),
            ("Kiribati", "UTC+14, 1er au Nouvel An"),
        ], "Samoa, Tonga, Tuvalu… : carte « Petits États »"),
    ]
    _side(fig, extent, core, cards)
    _inset_grid(
        fig, data,
        [
            ("Polynésie fr. (Société)", poly_ext, [(-149.57, -17.53, "Papeete")]),
            ("N.-Calédonie", ncal_ext, [(166.45, -22.27, "Nouméa")]),
            ("Fidji", fiji_ext, [(178.44, -18.14, "Suva")]),
        ],
        OC_ILES,
        cols=3,
        title="POLYNÉSIE  ·  N.-CALÉDONIE  ·  FIDJI",
    )
    return _finish(fig, "oceanie.png")


def carte_mo(data):
    fig = E.new_figure()
    title = E.title_block(fig, "MOYEN-ORIENT", "Anatolie  ·  Levant  ·  péninsule Arabique  ·  Iran  ·  berceau des religions")
    core = (24, 64.5, 12, 43)
    extent = _fit(core, lon_bias=0, lat_bias=0)
    ax = E.map_axes(fig)
    E.draw_base_map(
        ax, data, extent, reserve=[title, *[]], scalebar=(500, (0.7, 0.06)),
        detail="10m", country_labels=6, city_rank=2,
        rivers="10m", river_rank=5, graticule=5, marine_rank=5,
        world_cities=False,
        skip_country=["ESB", "WSB", "CNM", "CYN", "KAS", "BRT"],
        skip_cities=["Akrotiri", "Dhekelia", "Benghazi", "Thessalonique", "Koweït", "Djeddah"],
        extra_cities=[
            (35.22, 31.78, "Jérusalem", True),
            (32.65, 25.70, "Louxor", False),
            (45.01, 12.78, "Aden", False),
            (52.57, 29.63, "Chiraz", False),
            (51.70, 32.70, "Ispahan", False),
        ],
        country_aliases={
            "Émirats arabes unis": "Émirats",
        },
        marine_skip=[
            "golfe du bengale", "mer des laquedives", "golfe de kutch",
            "mer adriatique", "mer ionienne", "golfe de masira",
            "golfe de cambay", "golfe de syrte",
        ],
        marine_anchors={
            "mer méditerranée": (32.2, 33.55),
            "mer noire": (32.6, 42.55),
            "mer caspienne": (51.4, 41.4),
            "mer rouge": (38.9, 21.8),
            "mer d'arabie": (61.0, 18.8),
            "golfe persique": (52.0, 26.55),
            "golfe d'aden": (47.8, 13.4),
            "golfe d'oman": (58.6, 24.2),
            "mer égée": (25.4, 38.15),
            "mer de crète": (26.2, 35.55),
        },
        extra_marine=[
            (32.40, 30.55, "canal de Suez", 5.6),
            (56.55, 26.55, "détroit d'Ormuz", 5.6),
            (43.35, 12.95, "Bab-el-Mandeb", 5.4),
        ],
    )

    cards = [
        ("Arabie saoudite", [
            ("Capitale", "Riyad"),
            ("Population", "35 M"),
            ("Superficie", "2,15 M km²"),
            ("Langue", "arabe"),
            ("Monnaie", "riyal SAR"),
            ("Fuseau", "UTC+3"),
            ("Chrétiens", f"{_chr('SAU')} (expatriés)"),
        ], None),
        ("Iran", [
            ("Capitale", "Téhéran"),
            ("Population", "92 M"),
            ("Superficie", "1,65 M km²"),
            ("Langue", "persan"),
            ("Monnaie", "rial IRR"),
            ("Fuseau", "UTC+3:30"),
            ("Chrétiens", _chr("IRN")),
        ], "Demi-fuseau : +3 h 30"),
        ("Turquie", [
            ("Capitale", "Ankara"),
            ("Population", "87 M"),
            ("Superficie", "784 000 km²"),
            ("Langue", "turc"),
            ("Monnaie", "livre TRY"),
            ("Fuseau", "UTC+3"),
            ("Chrétiens", _chr("TUR")),
        ], "Pont entre Europe et Asie"),
        ("À retenir", [
            ("Mer Morte", "~ 430 m sous le niveau de la mer"),
            ("Canal de Suez", "193 km, Méditerranée – mer Rouge"),
            ("Détroit d’Ormuz", "passage clé du pétrole mondial"),
            ("Jérusalem", "ville sainte de 3 religions"),
        ], None),
    ]
    cards.append(("Chrétiens d’Orient", [
        ("Liban", _chr("LBN")),
        ("Égypte (coptes)", "~ 5–10 %"),
        ("Arménie", f"{_chr('ARM')}  ·  1er État chrétien (301)"),
        ("Irak / Syrie", "communautés anciennes"),
        ("Éthiopie (voisin sud)", "christianisme dès le IVe s."),
    ], None))
    _side(fig, extent, core, cards)
    return _finish(fig, "moyen-orient.png")


# ---------------------------------------------------------------------------
# Coordonnées et fuseaux. Partout : latitude en doré, longitude en bleu.
# ---------------------------------------------------------------------------
LAT_C, LON_C = "#FFCF7A", "#8FD3FF"
PARIS = (2.3522, 48.8566)


def _globe_paris(fig, data, rect, center=(28, 22), fs=8.0):
    """Globe : l’équateur et Greenwich, puis les deux angles qui mènent à Paris."""
    ax = fig.add_axes(rect)
    ax.set_zorder(95)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_xlim(-1.04, 1.04)
    ax.set_ylim(-1.04, 1.04)
    lon0, lat0 = np.radians(center)

    # terres : un masque lon/lat relu pixel par pixel à travers la projection
    mw, mh = 2880, 1440
    mask = Image.new("L", (mw, mh), 0)
    pen = ImageDraw.Draw(mask)
    for geom in data["countries110"].geometry:
        for poly in _polygon_bits(geom):
            pen.polygon([((x + 180) / 360 * mw, (90 - y) / 180 * mh) for x, y in poly.exterior.coords], fill=1)
    land = np.asarray(mask)
    n = 900
    x, y = np.meshgrid(np.linspace(-1, 1, n), np.linspace(1, -1, n))
    r = np.hypot(x, y)
    inside = r <= 1
    c = np.arcsin(np.clip(r, 0, 1))
    with np.errstate(invalid="ignore", divide="ignore"):
        lat = np.arcsin(np.clip(np.cos(c) * np.sin(lat0) + np.where(r > 0, y * np.sin(c) * np.cos(lat0) / r, 0), -1, 1))
    lon = lon0 + np.arctan2(x * np.sin(c), r * np.cos(lat0) * np.cos(c) - y * np.sin(lat0) * np.sin(c))
    ix = (((np.degrees(lon) + 180) % 360) / 360 * mw).astype(int) % mw
    iy = np.clip(((90 - np.degrees(lat)) / 180 * mh).astype(int), 0, mh - 1)
    on_land = land[iy, ix] == 1
    img = np.zeros((n, n, 4))
    shade = (1 - 0.45 * np.clip(r, 0, 1) ** 3)[..., None]
    img[..., :3] = np.where(on_land[..., None], np.array(E.C01((0.48, 0.19, 0.43))), np.array(E.C01((0.11, 0.06, 0.14)))) * shade
    img[..., 3] = inside
    ax.imshow(img, extent=(-1, 1, -1, 1), zorder=1, interpolation="bilinear")
    ax.add_patch(plt.Circle((0, 0), 1, fill=False, ec=E.COPPER_BRIGHT, lw=1.0, zorder=6))

    def project(lons, lats):
        a, b = np.radians(np.broadcast_arrays(np.asarray(lons, float), np.asarray(lats, float)))
        front = np.sin(lat0) * np.sin(b) + np.cos(lat0) * np.cos(b) * np.cos(a - lon0)
        px = np.cos(b) * np.sin(a - lon0)
        py = np.cos(lat0) * np.sin(b) - np.sin(lat0) * np.cos(b) * np.cos(a - lon0)
        return np.where(front >= 0, px, np.nan), np.where(front >= 0, py, np.nan)

    ring, line = np.linspace(-180, 180, 361), np.linspace(-90, 90, 181)
    for k in range(-75, 90, 15):
        ax.plot(*project(ring, k), color="#FFFFFF", lw=0.35, alpha=0.20, zorder=2)
    for k in range(-180, 180, 15):
        ax.plot(*project(k, line), color="#FFFFFF", lw=0.35, alpha=0.20, zorder=2)
    ax.plot(*project(ring, 0), color=LAT_C, lw=1.0, alpha=0.8, zorder=3)
    ax.plot(*project(0, line), color=LON_C, lw=1.0, alpha=0.8, zorder=3)
    plon, plat = PARIS
    ax.plot(*project(ring, plat), color=LAT_C, lw=1.0, ls=(0, (4, 2)), zorder=4)
    ax.plot(*project(plon, np.linspace(0, plat, 60)), color=LAT_C, lw=3.0, zorder=5, solid_capstyle="butt")
    ax.scatter(*project(plon, plat), s=34, c="white", edgecolors=E.BG, linewidths=0.8, zorder=8)

    def note(lon_, lat_, text, color, dx=0.0, dy=0.0, ha="left", size=fs, font="semib"):
        px, py = project(lon_, lat_)
        ax.text(float(px) + dx, float(py) + dy, text, fontproperties=E.FP[font], fontsize=size, color=color, ha=ha,
                va="center", path_effects=E.HALO, zorder=9)

    note(plon, plat, "Paris", "#FFFFFF", dx=0.06, dy=0.05, size=fs + 1)
    note(plon, 24, "48,9°", LAT_C, dx=0.05, size=fs + 0.6)
    note(62, 0, "équateur 0°", LAT_C, dy=-0.07, ha="center", font="reg")
    note(0, -30, "Greenwich 0°", LON_C, dx=0.05, font="reg")
    return ax


def _coord_card(fig, data, rect, scale=1.0, globe_share=0.9, conversion=True):
    """Fiche « lire une coordonnée », sur l’exemple de Paris."""
    x, y, w, h = rect
    E._frame(fig, rect)
    side = h * globe_share
    gw = side * E.H / E.W
    _globe_paris(fig, data, [x + 0.006, y + (h - side) / 2, gw, side], fs=7.4 * scale)
    tx, top = x + 0.006 + gw + 0.014, y + h - 20 / E.H
    fig.text(tx, top, "LIRE UNE COORDONNÉE : PARIS", fontproperties=E.FP["semib"], fontsize=9.4 * scale,
             color=E.COPPER_BRIGHT, ha="left", va="top", zorder=96)
    rows = [
        ("48° 51′ 24″ N", 16, "bold", LAT_C, 0.21),
        ("latitude : 48,9° au nord de l’équateur", 9.0, "reg", E.TEXT, 0.355),
        ("2° 21′ 08″ E", 16, "bold", LON_C, 0.46),
        ("longitude : 2,4° à l’est de Greenwich", 9.0, "reg", E.TEXT, 0.605),
        ("1° = 60′ (minutes) = 3 600″ (secondes)", 8.4, "reg", E.MUTED, 0.725),
        ("décimal : 48 + 51/60 + 24/3600 = 48,8567", 8.4, "reg", E.MUTED, 0.805),
        ("La latitude d’abord, la longitude ensuite.", 8.4, "semib", E.COPPER_BRIGHT, 0.885),
    ]
    if not conversion:  # la carte a son propre panneau de conversion
        rows = rows[:4] + [(*rows[-1][:4], 0.76)]
    for text, size, font, color, down in rows:
        fig.text(tx, y + h * (1 - down), text, fontproperties=E.FP[font], fontsize=size * scale, color=color,
                 ha="left", va="top", zorder=96)


def _dms_decimal_card(fig, rect):
    """Les deux écritures d’une même coordonnée, et le passage de l’une à l’autre."""
    x, y, w, h = rect
    E._frame(fig, rect)
    E._card_title(fig, rect, "Deux écritures, le même point", 12)
    left, right = x + 26 / E.W, x + w * 0.51
    fig.add_artist(plt.Line2D([right - 0.012] * 2, [y + h * 0.17, y + h * 0.83], color=E.COPPER, lw=0.8, alpha=0.6,
                              transform=fig.transFigure, zorder=95))
    columns = [
        (left, "Degrés, minutes, secondes", "48° 51′ 24″ N",
         ["Comme l’heure, on compte par 60 :", "1° = 60′ (minutes), 1′ = 60″ (secondes)", "Cartes papier, marine, aviation"],
         ["Vers le décimal : on divise", "48 + 51/60 + 24/3600 = 48,8567°"]),
        (right, "Degrés décimaux", "48,8567° N",
         ["On compte par 10, comme un prix :", "un seul nombre, avec une virgule", "GPS, Google Maps : 48.8567, 2.3522"],
         ["Vers les minutes : on multiplie par 60", "0,8567 × 60 = 51,4 : 51′, puis 0,4 × 60 = 24″"]),
    ]
    for cx, head, big, about, convert in columns:
        lines = [(head, 11, "semib", E.COPPER_BRIGHT, 0.175), (big, 19, "bold", LAT_C, 0.255)]
        lines += [(s, 10.2, "reg", E.TEXT, 0.425 + 0.078 * k) for k, s in enumerate(about)]
        lines += [(convert[0], 10.2, "semib", E.COPPER_BRIGHT, 0.69), (convert[1], 10.2, "reg", E.TEXT, 0.768)]
        for text, size, font, color, down in lines:
            fig.text(cx, y + h * (1 - down), text, fontproperties=E.FP[font], fontsize=size, color=color, ha="left",
                     va="top", zorder=96)
    fig.text(left, y + h * 0.115, "Le piège : 48° 51′ n’est pas 48,51°.   48,51° = 48° 30′ 36″, soit ~ 38 km plus au sud.",
             fontproperties=E.FP["semib"], fontsize=10.6, color="#FFFFFF", ha="left", va="top", zorder=96)


def _paris_lines(ax, extent, z=9.6):
    """Le parallèle et le méridien de Paris, d’un bord à l’autre de la carte."""
    ax.axhline(PARIS[1], color=LAT_C, lw=1.1, ls=(0, (5, 3)), alpha=0.85, zorder=z)
    ax.axvline(PARIS[0], color=LON_C, lw=1.1, ls=(0, (5, 3)), alpha=0.85, zorder=z)


LIRE_LOC = [0.014, 0.036, 0.132, 0.125]
LIRE_RECT = (0.0, 0.0, 0.530, 1.0)


def _lire_noms(lab):
    lab.city(*PARIS, "Paris", True, fs=10)
    for lon, lat, text, color in [(-6.2, PARIS[1], "latitude 48° 51′ N", LAT_C), (PARIS[0], 43.6, "longitude 2° 21′ E", LON_C)]:
        x, y = lab.px(lon, lat)
        w, h = E.text_px(text, "bold", 9.5)
        lab.write(x, y + (h / 2 + 6 if color == LAT_C else 0), text, "continent", 9.5, color=color)
    for zone, lon in [(30, -3), (31, 3), (32, 9)]:
        x, _ = lab.px(lon, 50)
        lab.write(x, (0.80 if zone == 30 else 0.962) * lab.h, f"fuseau UTM {zone}", "continent", 8.4)


def carte_lire(data):
    fig = E.new_figure()
    title = E.title_block(fig, "COORDONNÉES GPS", "Latitude  ·  longitude  ·  degrés, minutes, secondes  ·  UTM")
    core = (-8, 15, 42, 57.5)
    extent = _fit(core, rect=LIRE_RECT)
    ax = E.map_axes(fig, LIRE_RECT)
    E.draw_base_map(
        ax, data, extent, reserve=[title, LIRE_LOC], scalebar=(200, (0.035, 0.30)),
        before_labels=_lire_noms, skip_cities=["Paris"], skip_country=["JEY", "GGY", "IMN"], detail="10m", country_labels=5, city_rank=3,
        rivers="10m", river_rank=5, graticule=2, marine_rank=1,
    )
    for lon in (-6, 0, 6, 12):
        ax.axvline(lon, color=E.COPPER_BRIGHT, lw=0.8, ls=(0, (2, 3)), alpha=0.6, zorder=9.5)
    _paris_lines(ax, extent)
    E.locator(fig, LIRE_LOC, extent, highlight=core, title="ZONE AFFICHÉE")

    _coord_card(fig, data, [0.541, 0.694, 0.447, 0.280], scale=1.45, globe_share=0.92, conversion=False)
    _dms_decimal_card(fig, [0.541, 0.400, 0.447, 0.284])
    E.panel_card(fig, [0.541, 0.202, 0.219, 0.188], "S’exercer : N ou S, E ou O ?", [
        ("Paris", "48° 51′ N  ·  2° 21′ E"),
        ("New York", "40° 43′ N  ·  74° 00′ O"),
        ("Tokyo", "35° 41′ N  ·  139° 42′ E"),
        ("Quito", "0° 11′ S  ·  78° 28′ O"),
        ("Rio de Janeiro", "22° 55′ S  ·  43° 12′ O"),
        ("Le Cap", "33° 55′ S  ·  18° 25′ E"),
        ("Sydney", "33° 52′ S  ·  151° 13′ E"),
    ], footnote="En décimal, S et O deviennent des nombres négatifs")
    E.panel_card(fig, [0.769, 0.202, 0.219, 0.188], "Lignes et distances", [
        ("Équateur", "latitude 0°"),
        ("Tropiques", "23° 26′ N et S"),
        ("Cercles polaires", "66° 34′ N et S"),
        ("Pôles", "90° N et S"),
        ("Greenwich", "longitude 0°"),
        ("1° de latitude", "~ 111 km partout"),
        ("1° de longitude", "~ 111 km à l’équateur, 73 à Paris"),
    ], footnote="Les méridiens se resserrent vers les pôles")
    E.text_card(fig, [0.541, 0.036, 0.447, 0.156], "UTM : des mètres à la place des degrés", [
        "60 fuseaux de 6° de large ; la France métropolitaine est sur 30, 31 et 32 (pointillés de la carte).\n"
        "Paris :  31U   452 483 m E   5 411 717 m N",
        "31 = fuseau (0° à 6° E)   ·   U = bande de latitude (48° à 56° N)\n"
        "E = position est-ouest dans le fuseau   ·   N = distance depuis l’équateur, ~ 5 412 km",
    ], size=11)
    return _finish(fig, "coordonnees-gps.png", foot_x=0.541)


FUS_RECT = (0.0, 0.232, 1.0, 0.650)
FUS_JOUR = datetime.date(2027, 1, 15)
FUS_TINTS = E.pays(["#4B2462", "#A34C8E", "#33205A", "#7E2354"])  # quatre teintes : deux fuseaux voisins diffèrent toujours
FUS_DEMI = E.C("#D08CC0")
FUS_VILLES = [
    (-157.86, 21.31, "Honolulu", "Pacific/Honolulu"), (-149.9, 61.2, "Anchorage", "America/Anchorage"),
    (-118.24, 34.05, "Los Angeles", "America/Los_Angeles"), (-87.65, 41.85, "Chicago", "America/Chicago"),
    (-99.13, 19.43, "Mexico", "America/Mexico_City"), (-74.0, 40.71, "New York", "America/New_York"),
    (-77.04, -12.05, "Lima", "America/Lima"), (-46.63, -23.55, "São Paulo", "America/Sao_Paulo"),
    (-61.53, 16.24, "Guadeloupe", "America/Guadeloupe"), (-21.9, 64.1, "Reykjavik", "Atlantic/Reykjavik"),
    (2.35, 48.86, "Paris", "Europe/Paris"), (-0.13, 51.51, "Londres", "Europe/London"),
    (37.62, 55.76, "Moscou", "Europe/Moscow"), (31.24, 30.04, "Le Caire", "Africa/Cairo"),
    (-17.45, 14.7, "Dakar", "Africa/Dakar"), (3.38, 6.52, "Lagos", "Africa/Lagos"),
    (18.42, -33.93, "Le Cap", "Africa/Johannesburg"), (55.45, -20.88, "La Réunion", "Indian/Reunion"),
    (55.27, 25.2, "Dubaï", "Asia/Dubai"), (77.21, 28.61, "New Delhi", "Asia/Kolkata"),
    (100.5, 13.75, "Bangkok", "Asia/Bangkok"), (116.4, 39.9, "Pékin", "Asia/Shanghai"),
    (139.69, 35.68, "Tokyo", "Asia/Tokyo"), (82.9, 55.0, "Novossibirsk", "Asia/Novosibirsk"),
    (131.9, 43.1, "Vladivostok", "Asia/Vladivostok"), (115.86, -31.95, "Perth", "Australia/Perth"),
    (151.21, -33.87, "Sydney", "Australia/Sydney"), (174.76, -36.85, "Auckland", "Pacific/Auckland"),
    (166.45, -22.27, "Nouméa", "Pacific/Noumea"), (-149.57, -17.53, "Papeete", "Pacific/Tahiti"),
]


def _signe(offset):
    """5.5 → « +5:30 »."""
    hours, minutes = divmod(round(abs(offset) * 60), 60)
    return ("-" if offset < 0 else "+") + str(hours) + (f":{minutes:02d}" if minutes else "")


def _heure_ville(zone):
    """Heure locale quand il est midi à Paris, en janvier."""
    midi = datetime.datetime.combine(FUS_JOUR, datetime.time(12), zoneinfo.ZoneInfo("Europe/Paris"))
    there = midi.astimezone(zoneinfo.ZoneInfo(zone))
    day = {1: " (demain)", -1: " (hier)"}.get((there.date() - FUS_JOUR).days, "")
    return f"{there.hour} h" + (f" {there.minute:02d}" if there.minute else "") + day


def _fus_teinte(offset):
    return FUS_TINTS[int(offset) % 4] if float(offset).is_integer() else FUS_DEMI


def carte_fuseaux(data):
    fig = E.new_figure()
    E.title_block(fig, "FUSEAUX HORAIRES",
                  "Vrais fuseaux, heures de janvier  ·  bandeau et villes : l’heure qu’il est quand il est midi à Paris", plate=False)
    extent = _fit((-180, 180, -56, 78), rect=FUS_RECT)
    ax = E.map_axes(fig, FUS_RECT)
    zones = gpd.read_file(E.DATA / "fuseaux" / "fuseaux.gpkg").dissolve("hiver").reset_index()
    land = unary_union(data["countries50"].geometry.buffer(0).values)
    zones["geometry"] = zones.geometry.intersection(land)
    zones.plot(ax=ax, facecolor=[_fus_teinte(o) for o in zones["hiver"]], edgecolor="#FFFFFF", linewidth=0.8, zorder=3.5)

    # bandeau : une case par heure, de la couleur des pays qui la suivent
    top, tall = FUS_RECT[1] + FUS_RECT[3], 0.036
    for off in range(-11, 13):
        left = (off * 15 - 7.5 + 180) / 360
        width = min(1.0, left + 15 / 360) - left
        here = off == 1
        fig.add_artist(Rectangle((left, top), width, tall, facecolor=_fus_teinte(off), transform=fig.transFigure, zorder=40,
                                 edgecolor="#FFFFFF" if here else E.BG, linewidth=1.6 if here else 0.6))
        hour = 11 + off
        fig.text(left + width / 2, top + tall * 0.70, "UTC" if off == 0 else f"UTC{_signe(off)}", fontproperties=E.FP["med"],
                 fontsize=7.0, color=E.TEXT, ha="center", va="center", zorder=42)
        fig.text(left + width / 2, top + tall * 0.28, f"{hour} h", fontproperties=E.FP["bold"], fontsize=10.0,
                 color="#FFFFFF", ha="center", va="center", zorder=42)

    def names(lab):
        for text, lon, lat, color in [("latitude de Paris : 48° 51′ N", -36, PARIS[1], LAT_C), ("équateur : latitude 0°", -118, 0, LAT_C)]:
            x, y = lab.px(lon, lat)
            lab.write(x, y + 16, text, "line", 7.4, color=color)
        for text, lat, side in [("longitude de Paris : 2° 21′ E", -41, 1), ("Greenwich : longitude 0°", -46, -1)]:
            x, y = lab.px(PARIS[0] if side > 0 else 0, lat)
            w, _ = E.text_px(text, "reg", 7.4)
            lab.write(x + side * (w / 2 + 10), y, text, "line", 7.4, color=LON_C)
        for lon, lat, name, zone in FUS_VILLES:
            if not lab.city(lon, lat, f"{name}  {_heure_ville(zone)}", True, fs=7.8):
                lab.missed.append(name)
        parts = zones.explode(index_parts=False)
        parts = parts.assign(px=[lab.to_px(g).area for g in parts.geometry]).sort_values("px", ascending=False)
        for _, row in parts[parts["px"] > 1500].iterrows():
            lab.area(row.geometry, [_signe(row["hiver"]) if row["hiver"] else "0"], "continent", [13, 11.5, 10, 8.6, 7.4], overflow=0.8,
                     color="#FFFFFF", quiet=True)

    E.draw_base_map(
        ax, data, extent, detail="50m", country_labels=2, city_rank=-1, rivers=False, graticule=15, marine_rank=-1,
        region_rank=0, show_cities=False, label_top=7.8, label_low=6.0, leaders=False, borders=0.45, geolines=False,
        country_aliases={"République populaire de Chine": "Chine", "République démocratique du Congo": "RDC"},
        skip_country=["ATA"], before_labels=names,
    )
    ax.axhline(0, color=LAT_C, lw=0.7, alpha=0.55, zorder=9.5)
    ax.axvline(0, color=LON_C, lw=0.7, alpha=0.55, zorder=9.5)
    _paris_lines(ax, extent)

    _coord_card(fig, data, [0.012, 0.030, 0.330, 0.192], scale=1.14)
    E.text_card(fig, [0.350, 0.030, 0.206, 0.192], "De la longitude à l’heure", [
        "La Terre tourne de 360° en 24 h :\n15° de longitude = 1 heure.",
        "Vers l’est il est plus tard,\nvers l’ouest il est plus tôt.",
        "Paris (2° E) devrait suivre UTC+0.\nPar choix politique, c’est UTC+1.",
    ], size=12.5)
    E.text_card(fig, [0.564, 0.030, 0.206, 0.192], "Heure d’été", [
        "France : UTC+1 en hiver, UTC+2 en été.\n+1 h le dernier dimanche de mars,\n-1 h le dernier dimanche d’octobre.",
        "En janvier, c’est l’été à Sydney : +11.",
        "Depuis 2026, le Maroc reste à UTC+0\net l’ouest du Canada ne change plus\nd’heure.",
    ], size=12.5)
    E.text_card(fig, [0.778, 0.030, 0.210, 0.192], "Ligne de changement de date", [
        "Elle suit à peu près 180°.\nVers l’ouest : on saute un jour.\nVers l’est : on revit le même jour.",
        "Premier au Nouvel An : Kiribati (+14).\nParmi les derniers : Samoa\naméricaines (-11), 25 h plus tard.",
    ], size=12.5)
    return _finish(fig, "fuseaux-horaires.png", foot_x=0.014,
                   source="Fuseaux : base IANA 2026f, timezone-boundary-builder, © contributeurs OpenStreetMap")


FR_DROM = [0.014, 0.036, 0.215, 0.560]
FR_CHEFS_LIEUX = [
    (3.06, 50.63, "Lille"), (1.10, 49.44, "Rouen"), (7.75, 48.58, "Strasbourg"), (-1.68, 48.11, "Rennes"),
    (-1.55, 47.22, "Nantes"), (1.91, 47.90, "Orléans"), (5.04, 47.32, "Dijon"), (-0.58, 44.84, "Bordeaux"),
    (4.84, 45.76, "Lyon"), (1.44, 43.60, "Toulouse"), (5.37, 43.30, "Marseille"), (8.74, 41.92, "Ajaccio"),
]
FR_PARIS = [0.553, 0.030, 0.098, 0.146]


def carte_france(data):
    fig = E.new_figure()
    title = E.title_block(fig, "FRANCE", "13 régions et leur chef-lieu  ·  96 départements métropolitains  ·  outre-mer  ·  UTC-10 à UTC+12")
    core = (-8.6, 10.0, 41.2, 51.3)
    extent = _fit(core, lon_bias=-0.5)
    ax = E.map_axes(fig)
    depts = _departements()
    regions = depts.dissolve("region")
    order = E._greedy(regions.geometry.values, len(E.TINTS), 0.05)
    tint = dict(zip(regions.index, (E.TINTS[k] for k in order)))
    shade = E._greedy(depts.geometry.values, 3, 0.01)
    depts.plot(ax=ax, zorder=3.6, edgecolor="none",
               facecolor=[E._shade(tint[r], (0.90, 1.0, 1.12)[k]) for r, k in zip(depts["region"], shade)])
    _plot_departements(ax, extent, width=0.6)
    regions.boundary.plot(ax=ax, color=E.BG, linewidth=3.2, alpha=0.75, zorder=8)
    regions.boundary.plot(ax=ax, color=E.BORDER, linewidth=1.3, zorder=9)

    def names(lab):
        x0, x1, y0, y1 = _PARIS_ZOOM
        a, b = lab.px(x0, y0), lab.px(x1, y1)
        for lon, lat, name in FR_CHEFS_LIEUX:
            if not lab.city(lon, lat, name, False, fs=7.8):
                lab.missed.append(name)
        for region, row in regions.iterrows():
            if region not in ("Île-de-France", "Corse"):
                lab.area(row.geometry, E._wraps(region.upper()), "continent", [9.6, 9.0, 8.4, 7.8, 7.2],
                         overflow=0.95, color=E.C("#FFD0F0"))
        corse = regions.loc["Corse"].geometry.representative_point()
        lab.leader(lab.px(corse.x, corse.y), ["CORSE"], "continent", 8.4, E.C("#FFD0F0"))
        lab.city(2.35, 48.86, "Paris", True, fs=8.6)
        lab.area(regions.loc["Île-de-France"].geometry, ["ÎLE-DE-\nFRANCE", "ÎLE-DE-FRANCE"], "continent",
                 [8.4, 7.8, 7.2, 6.6], overflow=0.9, color=E.C("#FFD0F0"))
        for lon, lat, name in _french_cities(data["places"], ["Nice"]):
            lab.city(lon, lat, name, False, fs=7.4)
        lab.boxes.append((*a, *b))
        for _, row in depts.assign(a=depts.area).sort_values("a").iterrows():
            if row["code"] in _PARIS_CODES:
                continue
            both = [f"{row['code']}\n{n}" for n in E._wraps(row["nom"])]
            if not lab.area(row.geometry, both, "number", [7.6, 7.0, 6.4, 5.8], overflow=0.93, quiet=True):
                lab.area(row.geometry, [row["code"]], "number", [7.6, 6.4], overflow=0.5)

    E.draw_base_map(
        ax, data, extent, reserve=[title, FR_DROM, FR_PARIS], scalebar=(200, (0.30, 0.045)),
        detail="10m", country_labels=6, city_rank=3, world_cities=False,
        rivers="10m", river_rank=6, graticule=2, marine_rank=2, region_rank=0,
        skip_country=["FRA"], skip_cities=[*FR_CITIES, "Paris"], before_labels=names,
        fills={"FRA": E.C("#6B2A5C")},
    )
    _draw_paris_inset(fig, depts, FR_PARIS, fs=10)
    _drom_grid(fig, data, FR_DROM, cols=2)

    cards = [
        ("France — chiffres clés", [
            ("Capitale", "Paris"),
            ("Population", "69,1 M (2026), dont métropole 66,8 M"),
            ("Superficie métropole", "551 695 km²"),
            ("Membre fondateur", "UE, OTAN, ONU"),
            ("Monnaie", "euro (franc CFP dans le Pacifique)"),
            ("Plus haut sommet", "mont Blanc  ·  4 807 m"),
            ("Plus long fleuve", "Loire  ·  1 006 km"),
            ("Chrétiens", _chr("FRA")),
        ], "Laïcité : l’État ne reconnaît aucun culte"),
        ("Outre-mer — fuseaux", [
            ("Guadeloupe, Martinique", "UTC-4"),
            ("Guyane", "UTC-3"),
            ("Saint-Pierre-et-Miquelon", "UTC-3 / -2"),
            ("Mayotte", "UTC+3"),
            ("La Réunion", "UTC+4"),
            ("Nouvelle-Calédonie", "UTC+11"),
            ("Wallis-et-Futuna", "UTC+12"),
            ("Polynésie française", "UTC-10 / -9"),
        ], "Du UTC-10 au UTC+12 : 22 h d’écart interne"),
        ("Lire Paris en 3 systèmes", [
            ("DMS", "48° 51′ 24″ N  ·  2° 21′ 08″ E"),
            ("Décimal", "48,8566° N  ·  2,3522° E"),
            ("UTM", "31U  452 483 E  /  5 411 717 N"),
            ("Heure légale", "UTC+1 hiver  ·  UTC+2 été"),
        ], None),
    ]
    _side(fig, extent, core, cards)
    return _finish(fig, "france.png", source="Départements : IGN (Admin Express)")


# ---------------------------------------------------------------------------
# France : fleuves et villes. Tracés du Sandre (BD Carthage), populations de l’Insee.
# ---------------------------------------------------------------------------
EAU, EAU_NOM = "#6EC1FF", "#BFE4FF"
FF_LEGENDE = [0.014, 0.036, 0.205, 0.240]
FF_FLEUVE = [0.014, 0.287, 0.205, 0.150]
FF_FLEUVES = ["Loire", "Seine", "Rhône", "Garonne", "Rhin"]
FF_GRANDES = [
    "Marne", "Meuse", "Lot", "Dordogne", "Saône", "Doubs", "Allier", "Cher", "Vienne", "Charente", "Tarn", "Aisne", "Oise",
    "Durance", "Loir", "Sarthe", "Moselle", "Adour", "Yonne", "Aveyron", "Isère", "Indre", "Creuse", "Vilaine", "Somme",
]
FF_AUTRES = ["Aube", "Eure", "Aude", "Mayenne", "Ain", "Ardèche", "Drôme", "Var", "Orne", "Ariège"]
# Au-dessous de 100 000 habitants, seulement quelques repères régionaux.
FF_REPERES = {
    "La Rochelle", "Poitiers", "Avignon", "Pau", "Bayonne", "Ajaccio", "Bastia", "Valence", "Troyes", "Bourges", "Quimper",
    "Chambéry", "Cherbourg-en-Cotentin", "Dunkerque", "Gap", "Nevers", "Périgueux", "Rodez",
}
FF_MASSIFS = [
    ("ALPES", 6.55, 44.95, 11), ("PYRÉNÉES", 0.55, 42.78, 10), ("MASSIF CENTRAL", 2.95, 45.12, 10.5), ("JURA", 5.95, 46.72, 9),
    ("VOSGES", 6.95, 48.12, 9), ("MASSIF ARMORICAIN", -2.95, 48.18, 8.6),
]
FF_SOMMETS = [
    ("mont Blanc 4 807 m", 6.865, 45.833), ("Vignemale 3 298 m", -0.147, 42.774), ("puy de Sancy 1 885 m", 2.814, 45.528),
    ("monte Cinto 2 706 m", 8.946, 42.38),
]


def _villes_france():
    with open(E.DATA / "france" / "villes.csv", encoding="utf-8") as f:
        return [(r["ville"], float(r["lon"]), float(r["lat"]), int(r["population_2023"])) for r in csv.DictReader(f)]


def _rayon_ville(pop):
    """Rayon du point, en pixels : la surface suit la population."""
    return max(5.0, min(19.0, math.sqrt(pop) / 48))


def _point_ville(ax, x, y, r, chef, z=31):
    ax.scatter([x], [y], s=(2 * r * 72 / E.DPI) ** 2, facecolors="#FFFFFF" if chef else E.COPPER_BRIGHT, edgecolors=E.BG, linewidths=1.0, zorder=z)


def _nom_ville(lab, name, lon, lat, pop, chef, fs):
    r = _rayon_ville(pop)
    dot = lab.dot_box(lon, lat, r)
    if not lab.free([dot], 0)[0]:
        return False
    x, y = lab.px(lon, lat)
    for size in (fs, fs - 0.8):
        w, h = E.text_px(name, "med", size)
        g = r + 4
        spots = [(g + w / 2, 0), (-g - w / 2, 0), (0, g + h / 2), (0, -g - h / 2)]
        spots += [(sx * (g * 0.7 + w / 2), sy * (g * 0.6 + h / 2)) for sx in (1, -1) for sy in (1, -1)]
        c = np.array(spots) + [x, y]
        b = lab.around(c, (w, h))
        ok = lab.free(b, 2)
        if ok.any():
            i = int(np.argmax(ok))
            _point_ville(lab.ax, lon, lat, r, chef)
            lab.boxes.append(dot)
            lab.write(*c[i], name, "capital", size, b[i], color="#FFFFFF" if chef else E.C("#F3DDEC"))
            return True
    return False


def _nom_eau(lab, geom, name, fs):
    """Nom couché le long du cours d’eau, là où il est le plus droit et le plus dégagé."""
    parts = sorted((g for g in getattr(lab.to_px(geom), "geoms", [lab.to_px(geom)]) if g.geom_type == "LineString"), key=lambda g: -g.length)
    w, h = E.text_px(name, "ital", fs)
    best = None
    for line in parts[:4]:
        if line.length < w * 1.1:
            continue
        for s in np.arange(w * 0.55, line.length - w * 0.55 + 1, 14):
            pts = np.array([line.interpolate(s + d).coords[0] for d in np.linspace(-w * 0.55, w * 0.55, 15)])
            way = pts[-1] - pts[0]
            size = np.hypot(*way)
            if size < w * 0.8:
                continue
            way = way / size * (1 if way[0] >= 0 else -1)
            normal = np.array([-way[1], way[0]])
            across = (pts - pts.mean(0)) @ normal
            for side in (1, -1):
                gap = (across.max() if side > 0 else -across.min()) + h * 0.5 + 3
                if gap > h * 2.0:
                    continue
                c = pts.mean(0) + normal * side * gap
                cells = np.array([[*(c + way * k - h * 0.42), *(c + way * k + h * 0.42)] for k in np.linspace(-w / 2 + h * 0.4, w / 2 - h * 0.4, max(3, int(w / h * 1.6)))])
                if lab.free(cells, 1).all():
                    score = gap + 0.012 * abs(s - line.length / 2) + 14 * abs(way[1])
                    if best is None or score < best[0]:
                        best = (score, c, way, cells)
    if best is None:
        return False
    _, c, way, cells = best
    lon, lat = lab.geo(*c)
    lab.ax.text(lon, lat, name, fontproperties=E.FP["ital"], fontsize=fs, color=EAU_NOM, ha="center", va="center", rotation=math.degrees(math.atan2(way[1], way[0])),
                rotation_mode="anchor", zorder=29, path_effects=E.HALO)
    lab.boxes.extend(tuple(b) for b in cells)
    return True


def _legende_france(fig, rect):
    x, y, w, h = rect
    E._frame(fig, rect)
    E._card_title(fig, rect, "Légende")
    ax = fig.add_axes(rect)
    ax.set_xlim(0, w * E.W)
    ax.set_ylim(0, h * E.H)
    ax.axis("off")
    ax.set_zorder(95)
    text = lambda px, py, s, **k: ax.text(px, py, s, fontproperties=E.FP[k.pop("font", "reg")], fontsize=9.4, va="center", color=k.pop("color", E.TEXT), **k)
    top = h * E.H - 105
    for k, (pop, name) in enumerate([(2_100_000, "Paris"), (500_000, "500 000 hab."), (200_000, "200 000"), (50_000, "50 000")]):
        px = [46, 180, 452, 640][k]
        _point_ville(ax, px, top, _rayon_ville(pop), k == 0)
        text(px + _rayon_ville(pop) + 12, top, name)
    rows = [("ville", "préfecture de région"), (3.4, "les 5 grands fleuves"), (1.9, "grandes rivières"), (0.9, "autres cours d’eau"), ("no", "numéro du département"), ("top", "sommet")]
    for k, (kind, name) in enumerate(rows):
        py = top - 57 - k * 55
        if kind == "ville":
            _point_ville(ax, 62, py, 9, True)
        elif kind == "no":
            text(62, py, "63", color=E.C("#A98BB0"), ha="center")
        elif kind == "top":
            ax.scatter([62], [py], marker="^", s=30, c="#FFD27F", linewidths=0)
        else:
            ax.plot([30, 94], [py, py], color=EAU, lw=kind, solid_capstyle="round")
        text(122, py, name)


def carte_france_fleuves(data):
    fig = E.new_figure()
    title = E.title_block(fig, "FRANCE : FLEUVES ET VILLES", "Cours d’eau  ·  villes principales  ·  départements  ·  massifs")
    core = (-5.2, 9.6, 41.25, 51.25)
    extent = _fit(core, lon_bias=-0.95)
    ax = E.map_axes(fig)
    eau = gpd.read_file(E.DATA / "france" / "cours_eau.gpkg").set_index("nom")
    france = data["countries"][data["countries"]["ADM0_A3"] == "FRA"].geometry.iloc[0]

    abroad = data["rivers10"].cx[extent[0]:extent[1], extent[2]:extent[3]]
    abroad = abroad[abroad["scalerank"] <= 8].geometry.difference(france.buffer(0.03))
    abroad[~abroad.is_empty].plot(ax=ax, color=EAU, linewidth=0.9, alpha=0.35, zorder=4.7)
    depts = _departements()
    depts.boundary.plot(ax=ax, color=E.ADMIN1, linewidth=0.45, alpha=0.45, zorder=4.5)
    rest = eau.loc[FF_AUTRES]
    for part, width, alpha in [(rest, 0.9, 0.7), (eau.loc[FF_GRANDES], 1.5, 0.9), (eau.loc[FF_FLEUVES], 3.2, 1.0)]:
        if width > 1:
            part.plot(ax=ax, color=EAU, linewidth=width * 3.4, alpha=0.13, zorder=5.0)
        part.plot(ax=ax, color=EAU, linewidth=width, alpha=alpha, zorder=5.2 + width / 10)

    villes = _villes_france()
    chefs = {name for _, _, name in FR_CHEFS_LIEUX} | {"Paris"}

    def names(lab):
        for name, lon, lat, pop in villes:
            if pop >= 100_000 and not _nom_ville(lab, name, lon, lat, pop, name in chefs, 9.6 if pop > 400_000 else 8.6 if pop > 200_000 else 7.8):
                lab.missed.append(name)
        for name in FF_FLEUVES:
            if not _nom_eau(lab, eau.loc[name].geometry, name, 11):
                lab.missed.append(name)
        for name, lon, lat in FF_SOMMETS:
            x, y = lab.px(lon, lat)
            w, h = E.text_px(name, "ital", 6.8)
            spots = lab.around([(x + dx, y + dy) for dx, dy in [(0, 9 + h / 2), (12 + w / 2, 0), (-12 - w / 2, 0), (0, -9 - h / 2)]], (w, h))
            ok = lab.free(spots, 2)
            if ok.any() and lab.free([lab.dot_box(lon, lat, 7)], 0)[0]:
                b = spots[int(np.argmax(ok))]
                ax.scatter([lon], [lat], marker="^", s=30, c="#FFD27F", linewidths=0, zorder=30)
                lab.boxes.append(lab.dot_box(lon, lat, 7))
                lab.write((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, name, "region", 6.8, b, color="#FFE2AE")
            else:
                lab.missed.append(name)
        for name, lon, lat, pop in villes:
            if name in FF_REPERES:
                if not _nom_ville(lab, name, lon, lat, pop, name in chefs, 7.2):
                    lab.missed.append(name)
        for _, row in depts.assign(a=depts.to_crs(2154).area).sort_values("a").iterrows():
            if row["code"] not in _PARIS_CODES:
                lab.area(row.geometry, [row["code"]], "line", [7.2, 6.6], overflow=0.5, color=E.C("#A98BB0"))
        for name, lon, lat, size in FF_MASSIFS:
            lab.spot(lon, lat, name, "region", size, reach=170, sea=False)
        lab.spot(-1.25, 45.62, "GIRONDE", "sea", 7.4, reach=120)
        for name in FF_GRANDES:
            if not _nom_eau(lab, eau.loc[name].geometry, name, 8.4):
                lab.missed.append(name)
        for name in FF_AUTRES:
            _nom_eau(lab, eau.loc[name].geometry, name, 7.2)

    dim = {c: E.C("#25122F") for c in data["countries"]["ADM0_A3"]}
    dim["FRA"] = E.C("#4A2468")
    E.draw_base_map(
        ax, data, extent, reserve=[title, FF_LEGENDE, FF_FLEUVE], scalebar=(200, (0.42, 0.045)),
        detail="10m", country_labels=6, city_rank=-1, show_cities=False, world_cities=False, rivers=False, graticule=2, marine_rank=2,
        region_rank=0, skip_country=["FRA", "JEY", "GGY"], before_labels=names, fills=dim, label_top=11,
    )
    _legende_france(fig, FF_LEGENDE)
    E.text_card(fig, FF_FLEUVE, "Fleuve ou rivière ?", [
        "Un fleuve se jette dans la mer :\nla Loire, la Seine, la Charente…",
        "Une rivière se jette dans un autre\ncours d’eau : la Marne dans la Seine.",
    ], size=12)

    top = villes[:8]
    cards = [
        ("Les 5 grands fleuves", [
            ("Loire", "1 006 km  ·  Ardèche – Atlantique"),
            ("Seine", "775 km  ·  Bourgogne – Manche"),
            ("Rhône", "812 km  ·  Suisse – Méditerranée"),
            ("Garonne", "529 km en France  ·  Espagne – Atlantique"),
            ("Rhin", "188 km de frontière  ·  Suisse – mer du Nord"),
        ], "Garonne + Dordogne = estuaire de la Gironde"),
        ("Grandes rivières", [
            ("Marne", "514 km  ·  rejoint la Seine"),
            ("Lot", "485 km  ·  la Garonne"),
            ("Dordogne", "483 km  ·  la Garonne"),
            ("Saône", "473 km  ·  le Rhône à Lyon"),
            ("Doubs", "452 km  ·  la Saône"),
            ("Allier", "420 km  ·  la Loire à Nevers"),
        ], None),
        ("Villes les plus peuplées", [
            (f"{k + 1}.  {n}", f"{round(p / 1000):,} 000".replace(",", " ")) for k, (n, _, _, p) in enumerate(top)
        ], "Communes seules, sans la banlieue  ·  Insee 2023"),
    ]
    _side(fig, extent, core, cards)
    return _finish(fig, "france-fleuves-villes.png", only="Sources : Sandre (BD Carthage)  ·  Insee 2023  ·  IGN (Admin Express)  ·  Natural Earth")


# ---------------------------------------------------------------------------
# Petits États : ceux que les cartes régionales ne peuvent pas nommer
# ---------------------------------------------------------------------------

# (code, nom, capitale, population ONU 2024, lon, lat de la capitale, emprise ou côté du nom)
PE_EUROPE = [
    ("AND", "Andorre", "Andorre-la-Vieille", "82 000 hab.", 1.522, 42.507, (1.36, 1.83, 42.40, 42.68)),
    ("MCO", "Monaco", "Monaco", "39 000 hab.", 7.421, 43.735, (7.34, 7.48, 43.705, 43.775)),
    ("LIE", "Liechtenstein", "Vaduz", "40 000 hab.", 9.521, 47.141, (9.42, 9.70, 47.03, 47.28)),
    ("SMR", "Saint-Marin", "Saint-Marin", "34 000 hab.", 12.447, 43.936, (12.36, 12.54, 43.88, 44.00)),
    ("VAT", "Cité du Vatican", "cité-État", "500 hab.", 12.453, 41.903, (12.445, 12.461, 41.897, 41.909)),
    ("MLT", "Malte", "La Valette", "540 000 hab.", 14.514, 35.899, (14.12, 14.64, 35.77, 36.10)),
]
PE_ILES = [
    ("CPV", "Cap-Vert", "Praia", "525 000 hab.", -23.51, 14.92, (-25.5, -22.5, 14.6, 17.4)),
    ("STP", "Sao Tomé-et-Principe", "São Tomé", "236 000 hab.", 6.73, 0.34, (6.2, 7.7, -0.1, 1.8)),
    ("COM", "Comores", "Moroni", "867 000 hab.", 43.255, -11.704, (43.1, 44.7, -12.5, -11.3)),
    ("SYC", "Seychelles", "Victoria", "130 000 hab.", 55.45, -4.62, (55.15, 56.05, -4.88, -4.22)),
    ("MUS", "Maurice", "Port-Louis", "1,27 M hab.", 57.50, -20.16, (57.2, 57.9, -20.56, -19.94)),
    ("MDV", "Maldives", "Malé", "528 000 hab.", 73.51, 4.175, (72.2, 74.3, -0.8, 7.2)),
]
PE_CARAIBES = [
    ("KNA", "Saint-Christophe-et-Niévès", "Basseterre", "47 000 hab.", -62.73, 17.30, "left"),
    ("ATG", "Antigua-et-Barbuda", "Saint John's", "94 000 hab.", -61.85, 17.12, "right"),
    ("DMA", "Dominique", "Roseau", "66 000 hab.", -61.39, 15.30, "right"),
    ("LCA", "Sainte-Lucie", "Castries", "180 000 hab.", -61.00, 14.01, "right"),
    ("VCT", "Saint-Vincent-et-les-Grenadines", "Kingstown", "101 000 hab.", -61.23, 13.16, "left"),
    ("BRB", "Barbade", "Bridgetown", "283 000 hab.", -59.62, 13.10, "right"),
    ("GRD", "Grenade", "Saint-Georges", "117 000 hab.", -61.75, 12.05, "right"),
    ("TTO", "Trinité-et-Tobago", "Port-d'Espagne", "1,5 M hab.", -61.52, 10.65, "right"),
]
# Longitudes de 0 à 360° : le Pacifique est à cheval sur la ligne de changement de date.
PE_PACIFIQUE = [
    ("PLW", "Palaos", "Ngerulmud", "18 000 hab.", 134.62, 7.50, "right"),
    ("FSM", "États fédérés de Micronésie", "Palikir", "113 000 hab.", 158.16, 6.92, "left"),
    ("MHL", "Îles Marshall", "Majuro", "38 000 hab.", 171.38, 7.09, "right"),
    ("NRU", "Nauru", "Yaren (siège)", "12 000 hab.", 166.92, -0.53, "left"),
    ("KIR", "Kiribati", "Tarawa-Sud", "135 000 hab.", 173.00, 1.33, "right"),
    ("SLB", "Îles Salomon", "Honiara", "820 000 hab.", 159.95, -9.43, "left"),
    ("TUV", "Tuvalu", "Funafuti", "9 600 hab.", 179.20, -8.52, "right"),
    ("WSM", "Samoa", "Apia", "218 000 hab.", 188.24, -13.83, "right"),
    ("VUT", "Vanuatu", "Port-Vila", "328 000 hab.", 168.32, -17.73, "left"),
    ("FJI", "Fidji", "Suva", "930 000 hab.", 178.44, -18.14, "left"),
    ("TON", "Tonga", "Nukuʻalofa", "104 000 hab.", 184.80, -21.14, "right"),
]

# Où se trouve chaque État présenté seul dans son cadre.
PE_OU = {
    "AND": "Pyrénées, entre France et Espagne", "MCO": "Côte d’Azur, entouré par la France",
    "LIE": "Alpes, entre Suisse et Autriche", "SMR": "enclavé dans l’Italie", "VAT": "enclavé dans Rome",
    "MLT": "Méditerranée, au sud de la Sicile", "CPV": "Atlantique, au large du Sénégal",
    "STP": "golfe de Guinée, face au Gabon", "COM": "entre Mozambique et Madagascar",
    "SYC": "au nord-est de Madagascar", "MUS": "à l’est de Madagascar", "MDV": "au sud-ouest de l’Inde",
}
# Planisphère : place du nom (lon, lat, alignement), au besoin reliée au point par un trait.
PE_MONDE = {
    "LIE": ("Liechtenstein", -14, 57.5, "right"), "MCO": ("Monaco", -14, 52.5, "right"),
    "AND": ("Andorre", -14, 47.5, "right"), "SMR": ("Saint-Marin", 27, 52.5, "left"),
    "VAT": ("Vatican", 27, 47.5, "left"), "MLT": ("Malte", 18, 35.2, "left"),
    "CPV": ("Cap-Vert", -23.5, 10.8, "center"), "STP": ("Sao Tomé-et-Principe", 4, -3.5, "right"),
    "COM": ("Comores", 40, -14, "right"), "SYC": ("Seychelles", 58, -4.6, "left"),
    "MUS": ("Maurice", 60, -20.2, "left"), "MDV": ("Maldives", 76, 3, "left"),
    "KNA": ("St-Christophe-et-Niévès", -53, 32, "left"), "ATG": ("Antigua-et-Barbuda", -53, 28, "left"),
    "DMA": ("Dominique", -53, 24, "left"), "LCA": ("Sainte-Lucie", -53, 20, "left"),
    "VCT": ("Saint-Vincent", -53, 16, "left"), "BRB": ("Barbade", -53, 12, "left"),
    "GRD": ("Grenade", -53, 8, "left"), "TTO": ("Trinité-et-Tobago", -53, 4, "left"),
    "PLW": ("Palaos", 137, 8.5, "left"), "FSM": ("Micronésie", 158, 10.6, "center"),
    "MHL": ("Îles Marshall", 174, 7.5, "left"), "NRU": ("Nauru", 164.5, -0.5, "right"),
    "KIR": ("Kiribati", 176, 1.6, "left"), "SLB": ("Îles Salomon", 157, -13.4, "center"),
    "TUV": ("Tuvalu", 182, -8.2, "left"), "WSM": ("Samoa", 191, -13.8, "left"),
    "VUT": ("Vanuatu", 165.5, -18.2, "right"), "FJI": ("Fidji", 178, -22.6, "center"),
    "TON": ("Tonga", 187.5, -21.2, "left"),
}
# Écart (px) entre le point et le nom, puis décalage vers le bas, quand l’île déborde sous le texte.
PE_ECART = {
    "KNA": (30, 0), "ATG": (40, 0), "DMA": (36, 0), "LCA": (30, 0), "VCT": (22, 0), "BRB": (40, 0), "GRD": (36, 0),
    "TTO": (86, 0), "SLB": (22, 34), "FJI": (12, 44), "VUT": (24, 0), "WSM": (22, 0),
}


def _cover(extent, aspect, flat=False):
    """Élargit l’emprise au format du cadre, y compris au-delà de 180° (≠ E.fit_extent)."""
    lon0, lon1, lat0, lat1 = extent
    k = 1.0 if flat else math.cos(math.radians((lat0 + lat1) / 2))
    grow_lon = max(0.0, aspect * (lat1 - lat0) / k - (lon1 - lon0)) / 2
    grow_lat = max(0.0, (lon1 - lon0) * k / aspect - (lat1 - lat0)) / 2
    return lon0 - grow_lon, lon1 + grow_lon, lat0 - grow_lat, lat1 + grow_lat


def _pe_axes(fig, data, rect, extent, codes, flat=False):
    """Petite carte : les États du sujet en clair, leurs voisins en sombre."""
    extent = _cover(extent, E.aspect_of(rect), flat)
    ax = fig.add_axes(rect)
    ax.set_zorder(90)
    window = shp_box(*(extent[i] for i in (0, 2, 1, 3))).buffer(0.5)
    land = data["countries"]
    parts = [land]
    if extent[1] > 180:
        parts.append(land.set_geometry(land.geometry.translate(xoff=360)))
    for part in parts:
        part = part[part.intersects(window)]
        ours = part["ADM0_A3"].isin(codes)
        for sub, face, edge, lw in ((part[~ours], E.C("#33203A"), E.COPPER_DIM, 0.8), (part[ours], E.C("#B5509E"), E.BORDER, 0.9)):
            if not sub.empty:
                sub.plot(ax=ax, facecolor=face, edgecolor=edge, linewidth=lw, zorder=3)
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect("auto")
    ax.set_position(rect)
    ax.set_facecolor(E.C("#120A14"))
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_visible(False)
    return ax


def _pe_dot(ax, lon, lat):
    ax.scatter([lon], [lat], s=30, facecolors="#FFFFFF", edgecolors=E.BG, linewidths=0.7, zorder=8)


def _pe_region(fig, data, rect, title, extent, states, minor=()):
    """Une mer et ses États, chacun avec sa capitale et sa population à côté du point."""
    x, y, w, h = rect
    E._frame(fig, rect)
    E._card_title(fig, rect, title)
    inner = [x + 0.005, y + 0.010, w - 0.010, h - 0.046]
    ax = _pe_axes(fig, data, inner, extent, {s[0] for s in states})
    for code, name, capital, people, lon, lat, side in states:
        _pe_dot(ax, lon, lat)
        gap, drop = (v * 72 / E.DPI for v in PE_ECART.get(code, (18, 0)))
        for text, font, size, color, dy in ((name, "semib", 9.0, E.TEXT, 1),
                                            (f"{capital}  ·  {people}", "reg", 7.6, E.COPPER_BRIGHT, -2)):
            ax.annotate(text, (lon, lat), xytext=(gap if side == "right" else -gap, dy - drop), textcoords="offset points",
                        ha="left" if side == "right" else "right", va="bottom" if dy > 0 else "top",
                        fontproperties=E.FP[font], fontsize=size, color=color, path_effects=E.HALO, zorder=9)
    for lon, lat, name in minor:
        ax.text(lon, lat, name, fontproperties=E.FP["ital"], fontsize=7.4, color=E.MUTED, ha="center", va="center",
                path_effects=E.HALO_SOFT, zorder=7)
    return ax


def _pe_grid(fig, data, rect, title, states, cols=3):
    """Un cadre par État, chacun à sa propre échelle."""
    x, y, w, h = rect
    E._frame(fig, rect)
    E._card_title(fig, rect, title)
    rows = (len(states) + cols - 1) // cols
    gap, cap_h, top = 0.006, 0.050, 0.036
    cw = (w - 0.012 - gap * (cols - 1)) / cols
    ch = (h - top - 0.010) / rows
    for i, (code, name, capital, people, lon, lat, extent) in enumerate(states):
        r, c = divmod(i, cols)
        cx, cy = x + 0.006 + c * (cw + gap), y + h - top - (r + 1) * ch
        ax = _pe_axes(fig, data, [cx, cy + cap_h, cw, ch - cap_h - 0.006], extent, {code})
        _pe_dot(ax, lon, lat)
        for text, font, size, color, dy in ((name, "semib", 8.8, E.TEXT, 0.0315),
                                            (f"{capital}  ·  {people}", "reg", 7.6, E.COPPER_BRIGHT, 0.017),
                                            (PE_OU[code], "ital", 7.4, E.MUTED, 0.003)):
            while E.text_px(text, font, size)[0] > cw * E.W:
                size -= 0.2
            fig.text(cx + cw / 2, cy + dy, text, fontproperties=E.FP[font], fontsize=size, color=color,
                     ha="center", va="bottom", zorder=94)


def _pe_monde(fig, data, rect):
    """Planisphère décalé vers l’est, pour garder le Pacifique d’un seul tenant."""
    x, y, w, h = rect
    E._frame(fig, rect)
    E._card_title(fig, rect, "Où sont-ils ?")
    states = [*PE_EUROPE, *PE_ILES, *PE_CARAIBES, *PE_PACIFIQUE]
    ax = _pe_axes(fig, data, [x + 0.005, y + 0.010, w - 0.010, h - 0.046], (-112, 214, -40, 66), {s[0] for s in states},
                  flat=True)
    for lat, name in ((0, "ÉQUATEUR"),):
        ax.axhline(lat, color=E.COPPER, lw=0.7, ls=(0, (4, 3)), alpha=0.6, zorder=2)
        ax.text(-104, lat + 0.6, name, fontproperties=E.FP["reg"], fontsize=6.2, color=E.COPPER, ha="left", va="bottom", zorder=7)
    for lon, lat, name in ((-100, 45, "AMÉRIQUE\nDU NORD"), (-57, -12, "AMÉRIQUE\nDU SUD"), (22, 8, "AFRIQUE"),
                           (92, 45, "ASIE"), (134, -25, "AUSTRALIE"), (42, 60.5, "EUROPE")):
        ax.text(lon, lat, name, fontproperties=E.FP["bold"], fontsize=8.4, color=E.COPPER, ha="center", va="center",
                linespacing=1.0, alpha=0.9, zorder=6)
    for lon, lat, name in ((-40, 40, "océan Atlantique"), (82, -28, "océan Indien"), (178, 30, "océan Pacifique")):
        ax.text(lon, lat, name.upper(), fontproperties=E.FP["ital"], fontsize=7.4, color=E.SEA_LABEL, ha="center",
                va="center", zorder=6)
    for code, _name, _capital, _people, lon, lat, _view in states:
        name, tx, ty, align = PE_MONDE[code]
        far = math.hypot(tx - lon, ty - lat) > 6 and align != "center"
        if far:
            pad = {"left": -0.8, "right": 0.8}[align]
            ax.plot([lon, tx + pad], [lat, ty], color=E.COPPER_BRIGHT, lw=0.7, alpha=0.75, zorder=7)
        ax.scatter([lon], [lat], s=17, facecolors="#FFFFFF", edgecolors=E.BG, linewidths=0.6, zorder=8)
        ax.text(tx, ty, name, fontproperties=E.FP["med"], fontsize=7.6, color=E.TEXT, ha=align, va="center",
                path_effects=E.HALO, zorder=9)


def carte_petits_etats(data):
    fig = E.new_figure()
    E.title_block(fig, "PETITS ÉTATS", "Micro-États  ·  Petites Antilles  ·  Pacifique  ·  îles d’Afrique et de l’océan Indien",
                  plate=False)
    _pe_monde(fig, data, [0.012, 0.500, 0.530, 0.405])
    _pe_region(fig, data, [0.550, 0.500, 0.250, 0.405], "Petites Antilles", (-64.5, -57.5, 9.9, 17.9), PE_CARAIBES, minor=[
        (-62.75, 16.25, "Guadeloupe (FR)"), (-62.3, 14.65, "Martinique (FR)"), (-63.6, 10.25, "Venezuela"),
    ])
    E.panel_card(fig, [0.808, 0.500, 0.180, 0.405], "Capitales à retenir", [
        ("Belize", "Belmopan"),
        ("Haïti", "Port-au-Prince"),
        ("Salvador", "San Salvador"),
        ("Rwanda  /  Burundi", "Kigali / Gitega"),
        ("Palestine", "Ramallah (siège du gouvernement)"),
        ("Plus petit État", "Vatican  ·  0,44 km²"),
        ("Plus petite république", "Nauru  ·  21 km²"),
        ("Enclavés dans l’Italie", "Saint-Marin, Vatican"),
    ], footnote="Avec cette carte, les 193 États de l’ONU sont tous nommés")
    ax = _pe_region(fig, data, [0.012, 0.036, 0.530, 0.455], "Pacifique", (130, 211, -24, 14), PE_PACIFIQUE, minor=[
        (142, -6.2, "Papouasie-N.-G."), (137, -21, "Australie"), (165.3, -23.0, "N.-Calédonie (FR)"),
        (200.5, -23.0, "îles Cook"), (190.2, -18.0, "Niue"), (209, -19.6, "Polynésie fr."),
    ])
    ax.axhline(0, color=E.COPPER, lw=0.7, ls=(0, (4, 3)), alpha=0.6, zorder=2)
    ax.text(196, 0.4, "ÉQUATEUR", fontproperties=E.FP["reg"], fontsize=6.4, color=E.COPPER, va="bottom", zorder=7)
    _pe_grid(fig, data, [0.550, 0.036, 0.215, 0.455], "Micro-États d’Europe", PE_EUROPE, cols=2)
    _pe_grid(fig, data, [0.773, 0.036, 0.215, 0.455], "Îles d’Afrique et de l’océan Indien", PE_ILES, cols=2)
    return _finish(fig, "petits-etats.png", foot_x=0.014)


MAPS = {
    "monde": carte_monde,
    "europe": carte_europe,
    "afrique": carte_afrique,
    "asie": carte_asie,
    "amerique-du-nord": carte_anord,
    "amerique-du-sud": carte_asud,
    "oceanie": carte_oceanie,
    "moyen-orient": carte_mo,
    "coordonnees-gps": carte_lire,
    "fuseaux-horaires": carte_fuseaux,
    "france": carte_france,
    "france-fleuves-villes": carte_france_fleuves,
    "petits-etats": carte_petits_etats,
}


def main(argv):
    wanted = argv[1:] or list(MAPS)
    unknown = [w for w in wanted if w not in MAPS]
    if unknown:
        raise SystemExit(f"inconnues : {unknown}\nchoix : {', '.join(MAPS)}")
    print("chargement Natural Earth…")
    data = E.load()
    for key in wanted:
        print(f"→ {key}")
        MAPS[key](data)


if __name__ == "__main__":
    main(sys.argv)
