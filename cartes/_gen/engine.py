"""Moteur cartographique sombre — Natural Earth 10 m. Couleur et format : voir theme.py."""

from __future__ import annotations

import hashlib
import math
import os
import warnings
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patheffects as pe
from matplotlib.font_manager import FontProperties
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle
import shapely
from matplotlib.path import Path as MplPath
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

from .theme import C, C01, H, REF_H, REF_W, W, pays, place_widget

warnings.filterwarnings("ignore", "GeoSeries.notna", UserWarning)
warnings.filterwarnings("ignore", message="Ignoring fixed")

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "_data"
OUT = Path(os.environ.get("PL_SORTIE") or ROOT)

# --- Thème (magenta / prune, calé sur manuej-Vor) ------------------------
BG = C("#08010A")
OCEAN = C("#08010A")
LAND = C("#1A121C")
LAND_HI = C("#261A28")
COPPER = C("#C24AAD")
COPPER_DIM = C("#6B2858")
COPPER_BRIGHT = C("#E8A0D8")
COPPER_GLOW = C("#C24AAD")
TEXT = C("#F5EAF2")
MUTED = C("#BFA6BA")
GRID = C("#2A1E2C")
PANEL = C("#100812")
PANEL_FILL = C("#100812EE")
SEA_LABEL = C("#A98BC4")
RIVER = C("#8F7FB4")
LAKE_EDGE = C("#3A2438")
ADMIN1 = C("#E3B4DA")
BORDER = C("#FFDDF5")
HIGHLIGHT = C("#D96BC4")

# Teintes des pays : toutes dans la famille prune / magenta / violet du thème,
# mais assez écartées pour que deux voisins ne se confondent jamais.
TINTS = pays(["#4B2462", "#8A3578", "#382058", "#66285A", "#A34C8E", "#623C8C", "#7E2354"])

DPI = 160
KX, KY = REF_W / W, REF_H / H  # une hauteur ou largeur fixe, quel que soit le format
# La carte occupe la gauche de l’écran, les fiches une colonne à droite :
# plus rien ne recouvre les pays.
MAP_RECT = (0.0, 0.0, 0.795, 1.0)
WORLD_RECT = (0.0, 0.232, 1.0, 0.692)
# Place du widget de bureau : aucun nom ne doit passer dessous.
WIDGET_RECT = place_widget(W, H)
FIGSIZE = (W / DPI, H / DPI)

# Medium, Light et SemiBold sont livrées ici : le paquet Ubuntu qui les contient pèse 330 Mo.
FONT_DIRS = (ROOT / "_polices", Path("/usr/share/fonts/truetype/noto"))


def _police(nom: str) -> FontProperties:
    return FontProperties(fname=str(next((d / nom for d in FONT_DIRS if (d / nom).is_file()), FONT_DIRS[-1] / nom)))


FP = {
    "reg": _police("NotoSans-Regular.ttf"),
    "med": _police("NotoSans-Medium.ttf"),
    "bold": _police("NotoSans-Bold.ttf"),
    "light": _police("NotoSans-Light.ttf"),
    "semib": _police("NotoSans-SemiBold.ttf"),
    "ital": _police("NotoSans-Italic.ttf"),
}

HALO = [pe.withStroke(linewidth=2.4, foreground=BG, capstyle="round")]
HALO_SOFT = [pe.withStroke(linewidth=1.6, foreground=BG, capstyle="round")]
HALO_CITY = [pe.withStroke(linewidth=3.2, foreground=BG, capstyle="round")]

_CACHE: dict = {}


def _read(name: str) -> gpd.GeoDataFrame:
    if name not in _CACHE:
        gdf = gpd.read_file(DATA / f"{name}.gpkg")
        if gdf.crs is None:
            gdf = gdf.set_crs(4326)
        _CACHE[name] = gdf
    return _CACHE[name]


def _crimee_ukraine(countries, admin1):
    """Natural Earth rattache la Crimée à la Russie ; on suit ici le droit international."""
    if countries.attrs.get("crimee"):
        return countries
    bits = admin1[admin1["name_fr"].isin(["République autonome de Crimée", "Sébastopol"])]
    zone = bits.geometry.union_all()
    # le léger tampon évite un liseré russe entre deux jeux de précision différente
    reach = zone.buffer(0.12)
    out = countries.copy()
    ru, ua = out.index[out["ADM0_A3"] == "RUS"][0], out.index[out["ADM0_A3"] == "UKR"][0]
    russia = out.at[ru, "geometry"]
    moved = [p for p in russia.geoms if p.intersection(reach).area > 0.5 * p.area]
    kept = [p for p in russia.geoms if p.intersection(reach).area <= 0.5 * p.area]
    out.at[ru, "geometry"] = unary_union(kept)
    out.at[ua, "geometry"] = unary_union([out.at[ua, "geometry"], *moved])
    out.attrs["crimee"] = True
    return out


def load() -> dict:
    admin1 = _read("ne_10m_admin_1_states_provinces")
    for name in ("ne_10m_admin_0_countries", "ne_50m_admin_0_countries"):
        _CACHE[name] = _crimee_ukraine(_read(name), admin1)
    return {
        "countries": _read("ne_10m_admin_0_countries"),
        "countries50": _read("ne_50m_admin_0_countries"),
        "countries110": _read("ne_110m_admin_0_countries"),
        "coast": _read("ne_10m_coastline"),
        "lakes": _read("ne_10m_lakes"),
        "lakes50": _read("ne_50m_lakes"),
        "rivers": _read("ne_50m_rivers_lake_centerlines"),
        "rivers10": _read("ne_10m_rivers_lake_centerlines"),
        "places": _read("ne_10m_populated_places"),
        "admin1": _read("ne_10m_admin_1_states_provinces"),
        "borders": _read("ne_10m_admin_0_boundary_lines_land"),
        "geolines": _read("ne_50m_geographic_lines"),
        "marine": _read("ne_10m_geography_marine_polys"),
        "regions": _read("ne_10m_geography_regions_polys"),
        "peaks": _read("ne_10m_geography_regions_elevation_points"),
    }


def txt(val, fallback=""):
    if val is None:
        return fallback
    try:
        if isinstance(val, float) and math.isnan(val):
            return fallback
    except TypeError:
        pass
    s = str(val).strip()
    return s if s and s.lower() != "nan" else fallback


def clip_gdf(gdf: gpd.GeoDataFrame, extent, pad=1.6) -> gpd.GeoDataFrame:
    lon0, lon1, lat0, lat1 = extent
    sub = gdf.cx[lon0 - pad : lon1 + pad, lat0 - pad : lat1 + pad]
    if sub.empty:
        return sub
    bbox = box(lon0 - pad, lat0 - pad, lon1 + pad, lat1 + pad)
    out = sub.copy()
    out["geometry"] = out.geometry.intersection(bbox)
    out = out[~out.geometry.is_empty & out.geometry.notna()]
    return out


_RELIEF = None
MICROSTATES = {"AND", "MCO", "SMR", "VAT", "LIE"}


def fit_extent(extent, lon_bias=0.0, lat_bias=0.0, aspect=None):
    """Élargit l’emprise pour remplir le 16:9 sans bandes noires.

    lon_bias -1 = n’élargir qu’à l’ouest, +1 = qu’à l’est (0 = des deux côtés).
    """
    lon0, lon1, lat0, lat1 = (float(v) for v in extent)
    fig_aspect = W / float(H) if aspect is None else float(aspect)
    lon_bias = max(-1.0, min(1.0, float(lon_bias)))
    lat_bias = max(-1.0, min(1.0, float(lat_bias)))
    for _ in range(10):
        mid = (lat0 + lat1) / 2.0
        geo = 1.0 / max(0.25, math.cos(math.radians(mid)))
        lon_span = lon1 - lon0
        lat_span = lat1 - lat0
        if lon_span <= 1e-6 or lat_span <= 1e-6:
            break
        visual = lon_span / (lat_span * geo)
        if abs(visual - fig_aspect) / fig_aspect < 0.002:
            break
        if visual < fig_aspect:
            need = fig_aspect * lat_span * geo
            extra = need - lon_span
            west = extra * (0.5 - 0.5 * lon_bias)
            east = extra - west
            lon0 -= west
            lon1 += east
        else:
            need = lon_span / fig_aspect / geo
            extra = need - lat_span
            south = extra * (0.5 - 0.5 * lat_bias)
            north = extra - south
            lat0 -= south
            lat1 += north
        if lat0 < -85.0:
            lat1 += -85.0 - lat0
            lat0 = -85.0
        if lat1 > 86.0:
            lat0 -= lat1 - 86.0
            lat1 = 86.0
        lat0 = max(lat0, -85.0)
        lat1 = min(lat1, 86.0)
        if lon0 < -180.0:
            spill = -180.0 - lon0
            lon0 = -180.0
            lon1 = min(180.0, lon1 + spill)
        if lon1 > 180.0:
            spill = lon1 - 180.0
            lon1 = 180.0
            lon0 = max(-180.0, lon0 - spill)
        lon0 = max(lon0, -180.0)
        lon1 = min(lon1, 180.0)
    return (lon0, lon1, lat0, lat1)


def new_figure():
    fig = plt.figure(figsize=FIGSIZE, dpi=DPI, facecolor=BG)
    fig.subplots_adjust(0, 0, 1, 1)
    return fig


def add_frame(fig):
    fig.add_artist(
        Rectangle(
            (0.007, 0.007),
            0.986,
            0.986,
            fill=False,
            edgecolor=COPPER,
            lw=1.15,
            transform=fig.transFigure,
            zorder=1000,
            alpha=0.85,
        )
    )
    fig.add_artist(
        Rectangle(
            (0.0105, 0.0105),
            0.979,
            0.979,
            fill=False,
            edgecolor=COPPER_DIM,
            lw=0.4,
            transform=fig.transFigure,
            zorder=1000,
            alpha=0.5,
        )
    )


def footer(fig, extra="", x=0.803, y=0.0115, only=None):
    base = only or "Sources : Natural Earth 10 m  ·  ONU 2024  ·  Pew Research 2020"
    if extra:
        base = extra + "   ·   " + base
    fig.text(
        x,
        y,
        base,
        fontproperties=FP["light"],
        fontsize=6.2,
        color=MUTED,
        ha="left",
        va="bottom",
        zorder=200,
        alpha=0.7,
    )


def locator(fig, rect, extent, highlight=None, title="DANS LE MONDE"):
    """Mini-carte mondiale : la fenêtre affichée est teintée et cernée."""
    x, y, w, h = rect
    _frame(fig, rect, z=88)
    ax = fig.add_axes([x + 0.006, y + 0.006, w - 0.012, h - 0.036])
    ax.set_facecolor(C("#0A050C"))
    ax.set_zorder(90)
    world = _read("ne_110m_admin_0_countries")
    world.plot(ax=ax, facecolor=C("#2A1E2C"), edgecolor=C("#3A2438"), linewidth=0.28, zorder=1)
    lon0, lon1, lat0, lat1 = highlight if highlight is not None else extent
    view = box(lon0, lat0, lon1, lat1)
    try:
        region = world.copy()
        region["geometry"] = region.geometry.intersection(view)
        region = region[~region.geometry.is_empty]
        if not region.empty:
            region.plot(ax=ax, facecolor=COPPER, edgecolor=COPPER_BRIGHT, linewidth=0.4, alpha=0.92, zorder=2)
    except Exception:
        pass
    hl_w = lon1 - lon0
    hl_h = lat1 - lat0
    if hl_w < 18:
        hl_w = 24.0
    if hl_h < 14:
        hl_h = 18.0
    cx, cy = (lon0 + lon1) / 2.0, (lat0 + lat1) / 2.0
    rx0, ry0 = cx - hl_w / 2.0, cy - hl_h / 2.0
    ax.add_patch(
        Rectangle(
            (rx0, ry0),
            hl_w,
            hl_h,
            facecolor=COPPER,
            edgecolor=COPPER_BRIGHT,
            lw=1.35,
            alpha=0.22,
            zorder=3,
        )
    )
    ax.add_patch(
        Rectangle(
            (rx0, ry0),
            hl_w,
            hl_h,
            fill=False,
            edgecolor=COPPER_BRIGHT,
            lw=1.45,
            zorder=4,
        )
    )
    ax.set_xlim(-180, 180)
    ax.set_ylim(-58, 84)
    ax.set_aspect("equal")
    ax.axis("off")
    for s in ax.spines.values():
        s.set_color(COPPER)
        s.set_linewidth(0.55)
        s.set_visible(True)
    ax.set_xticks([])
    ax.set_yticks([])
    fig.text(
        x + 26 / W,
        y + h - 20 / H,
        title,
        fontproperties=FP["semib"],
        fontsize=9.2,
        color=COPPER_BRIGHT,
        ha="left",
        va="top",
        zorder=92,
    )
    return ax


def draw_graticule(ax, extent, step=10):
    lon0, lon1, lat0, lat1 = extent
    lon_s = math.ceil(lon0 / step) * step
    lat_s = math.ceil(lat0 / step) * step
    for lon in range(int(lon_s), int(lon1) + 1, step):
        ax.plot([lon, lon], [lat0, lat1], color=GRID, lw=0.35, zorder=2, alpha=0.55)
        if lat1 - lat0 > 8:
            ax.text(
                lon,
                lat0 + (lat1 - lat0) * 0.012,
                f"{lon}°",
                fontproperties=FP["light"],
                fontsize=5.6,
                color=MUTED,
                ha="center",
                va="bottom",
                zorder=6,
                alpha=0.75,
            )
    for lat in range(int(lat_s), int(lat1) + 1, step):
        ax.plot([lon0, lon1], [lat, lat], color=GRID, lw=0.35, zorder=2, alpha=0.55)
        if lon1 - lon0 > 8:
            ax.text(
                lon0 + (lon1 - lon0) * 0.012,
                lat,
                f"{lat}°",
                fontproperties=FP["light"],
                fontsize=5.2,
                color=MUTED,
                ha="left",
                va="bottom",
                zorder=6,
                alpha=0.75,
            )


# ---------------------------------------------------------------------------
# Outils texte / cadres
# ---------------------------------------------------------------------------

_FONTS: dict = {}


def text_px(text: str, font: str, fs: float):
    """Largeur et hauteur réelles d’un texte, en pixels de l’image finale."""
    key = (font, round(fs * 4))
    if key not in _FONTS:
        _FONTS[key] = ImageFont.truetype(FP[font].get_file(), max(1, round(fs * DPI / 72 * 4)))
    pil = _FONTS[key]
    lines = str(text).split("\n")
    width = max(pil.getlength(line) for line in lines) / 4.0
    line_h = fs * DPI / 72.0
    return width, line_h * (0.95 + 1.18 * (len(lines) - 1))


def _frame(fig, rect, z=80, alpha=0.96, edge=COPPER, lw=0.8):
    x, y, w, h = rect
    r = 0.006
    fig.patches.append(
        FancyBboxPatch(
            (x + r, y + r), w - 2 * r, h - 2 * r,
            boxstyle=f"round,pad={r},rounding_size={r}",
            mutation_aspect=1.0,
            facecolor=PANEL, edgecolor=edge, linewidth=lw, alpha=alpha,
            transform=fig.transFigure, zorder=z,
        )
    )


def title_rect(title, subtitle, x=0.022, y=0.972):
    width = max(text_px(title, "bold", 26)[0], text_px(subtitle, "reg", 9.0)[0])
    return (x - 0.006, y - 0.082 * KY, width / W + 0.016, 0.092 * KY)


def title_block(fig, title: str, subtitle: str, x=0.022, y=0.972, plate=True):
    rect = title_rect(title, subtitle, x, y)
    if not plate:
        y += 0.013 * KY
    if plate:
        _frame(fig, rect, z=180, alpha=0.82, edge="none", lw=0)
    fig.text(x, y, title, fontproperties=FP["bold"], fontsize=26, color=COPPER_BRIGHT,
             ha="left", va="top", zorder=200)
    fig.text(x, y - (0.046 if plate else 0.034) * KY, subtitle, fontproperties=FP["reg"], fontsize=9.0, color=MUTED,
             ha="left", va="top", zorder=200)
    return rect


def _card_title(fig, rect, title, fs=9.2):
    x, y, w, h = rect
    px, py = 26 / W, 20 / H
    fig.text(x + px, y + h - py, title.upper(), fontproperties=FP["semib"], fontsize=fs,
             color=COPPER_BRIGHT, ha="left", va="top", zorder=92)
    ry = y + h - py - 32 / H
    fig.add_artist(plt.Line2D([x + px, x + px + text_px(title.upper(), "semib", fs)[0] / W], [ry, ry],
                              color=COPPER, lw=1.15, transform=fig.transFigure, zorder=92))
    return ry


def panel_card(fig, rect, title: str, rows: list, footnote: str | None = None):
    x, y, w, h = rect
    _frame(fig, rect)
    top = _card_title(fig, rect, title) - 10 / H
    bot = y + (40 if footnote else 16) / H
    pitch = (top - bot) / max(len(rows), 1)
    fs = min(8.2, pitch * H * 72 / DPI / 1.32)
    left, right = x + 26 / W, x + w - 26 / W
    for i, (label, value) in enumerate(rows):
        yy = top - (i + 0.5) * pitch
        size = fs
        while size > 5.5 and text_px(label, "reg", size)[0] + text_px(value, "med", size)[0] + 24 > (right - left) * W:
            size -= 0.2
        fig.text(left, yy, label, fontproperties=FP["reg"], fontsize=size, color=MUTED,
                 ha="left", va="center", zorder=92)
        fig.text(right, yy, value, fontproperties=FP["med"], fontsize=size, color=TEXT,
                 ha="right", va="center", zorder=92)
    if footnote:
        size = 6.8
        while size > 5 and text_px(footnote, "reg", size)[0] > (right - left) * W:
            size -= 0.2
        fig.text(left, y + 14 / H, footnote, fontproperties=FP["reg"], fontsize=size, color=COPPER_BRIGHT,
                 ha="left", va="bottom", zorder=92, alpha=0.8)


def text_card(fig, rect, title: str, paragraphs: list[str], size=10.2):
    x, y, w, h = rect
    _frame(fig, rect)
    top = _card_title(fig, rect, title, max(9.2, size * 0.92)) - 20 / H
    avail_w, avail_h = w * W - 52, (top - y) * H - 14
    lines = sum(p.count("\n") + 1 for p in paragraphs)
    while size > 5:
        lh = size * DPI / 72 * 1.42
        need = lines * lh + (len(paragraphs) - 1) * lh * 0.55
        if need <= avail_h and max(text_px(p, "reg", size)[0] for p in paragraphs) <= avail_w:
            break
        size -= 0.1
    lh = size * DPI / 72 * 1.42
    yy = top
    for para in paragraphs:
        for line in para.split("\n"):
            fig.text(x + 26 / W, yy, line, fontproperties=FP["reg"], fontsize=size, color=TEXT,
                     ha="left", va="top", zorder=92)
            yy -= lh / H
        yy -= lh * 0.55 / H


# ---------------------------------------------------------------------------
# Fond : teintes, relief
# ---------------------------------------------------------------------------

def _shade(color, k):
    rgb = np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], float)
    rgb = rgb * k
    return "#%02x%02x%02x" % tuple(int(v) for v in np.clip(rgb, 0, 255))


def _greedy(geoms, n, reach):
    """Coloration de graphe : deux voisins (à moins de `reach` degrés) n’ont jamais le même numéro."""
    geoms = np.asarray(geoms, dtype=object)
    tree = shapely.STRtree(geoms)
    a, b = tree.query(geoms, predicate="dwithin", distance=reach)
    near = [set() for _ in geoms]
    for i, j in zip(a, b):
        if i != j:
            near[i].add(int(j))
    colors, used = {}, [0] * n
    for i in sorted(range(len(geoms)), key=lambda k: -len(near[k])):
        clash = [sum(colors.get(j) == c for j in near[i]) for c in range(n)]
        best = min(range(n), key=lambda c: (clash[c], used[c]))
        colors[i] = best
        used[best] += 1
    return [colors[i] for i in range(len(geoms))]


_TINT_OF: dict = {}


def land_tint(code: str) -> str:
    if not _TINT_OF:
        world = _read("ne_50m_admin_0_countries")
        for key, c in zip(world["ADM0_A3"], _greedy(world.geometry.simplify(0.05).values, len(TINTS), 0.4)):
            _TINT_OF[key] = TINTS[c]
    return _TINT_OF.get(code, TINTS[3])


def _polys(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [q for p in getattr(geom, "geoms", []) for q in _polys(p)]


def _land_path(geoms):
    verts, codes = [], []
    for poly in (p for g in geoms for p in _polys(g)):
        for ring in (poly.exterior, *poly.interiors):
            xy = np.asarray(ring.coords)[:, :2]
            verts.append(xy)
            codes += [MplPath.MOVETO] + [MplPath.LINETO] * (len(xy) - 2) + [MplPath.CLOSEPOLY]
    return MplPath(np.concatenate(verts), codes) if verts else None


_RELIEF = None
MICROSTATES = {"AND", "MCO", "SMR", "VAT", "LIE"}


def draw_relief(ax, extent, land, strength=1.0):
    """Relief en simple ombrage : il modèle la teinte du pays sans la remplacer."""
    global _RELIEF
    if _RELIEF is None:
        Image.MAX_IMAGE_PIXELS = None
        _RELIEF = np.asarray(Image.open(DATA / "GRAY_50M_SR_W.tif"))
    lon0, lon1, lat0, lat1 = extent
    h, w = _RELIEF.shape
    x0, x1 = int(max(0, (lon0 + 180) / 360 * w)), int(min(w, (lon1 + 180) / 360 * w + 1))
    y0, y1 = int(max(0, (90 - lat1) / 180 * h)), int(min(h, (90 - lat0) / 180 * h + 1))
    crop = _RELIEF[y0:y1, x0:x1].astype(np.float32)
    path = _land_path(land)
    if crop.size == 0 or path is None:
        return
    t = (crop - 178.0) / 60.0
    rgba = np.zeros((*crop.shape, 4), np.float32)
    for i, (clair, ombre) in enumerate(zip(C01((1.0, 0.80, 0.95)), C01((0.03, 0.0, 0.04)))):
        rgba[..., i] = np.where(t > 0, clair, ombre)
    rgba[..., 3] = np.where(t > 0, np.clip(t * 0.16, 0, 0.12), np.clip(-t * 0.55, 0, 0.42)) * strength
    im = ax.imshow(
        rgba, origin="upper", interpolation="bilinear", zorder=4, aspect="auto",
        extent=(x0 / w * 360 - 180, x1 / w * 360 - 180, 90 - y1 / h * 180, 90 - y0 / h * 180),
    )
    im.set_clip_path(path, ax.transData)


def set_geo_view(ax, extent, free_aspect=False):
    # L’emprise est déjà calée sur le cadre par fit_extent : aucun recadrage ici.
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.margins(0)
    ax.set_aspect("auto")
    if getattr(ax, "_lock_rect", None) is not None:
        ax.set_position(ax._lock_rect)
    ax.set_facecolor(OCEAN)
    ax.axis("off")


def map_axes(fig, rect=MAP_RECT):
    ax = fig.add_axes(rect)
    ax.set_facecolor(OCEAN)
    ax.set_zorder(1)
    ax._lock_rect = list(rect)
    return ax


def aspect_of(rect):
    return rect[2] * W / (rect[3] * H)


# ---------------------------------------------------------------------------
# Placement des noms
# ---------------------------------------------------------------------------

STYLES = {
    #            police   couleur          contour  z   opacité
    "country": ("semib", C("#FFEAF8"), 3.0, 30, 1.0),
    "state": ("med", C("#F0C6E6"), 2.2, 26, 1.0),
    "capital": ("med", "#FFFFFF", 2.8, 32, 1.0),
    "city": ("reg", C("#E2CBDC"), 2.4, 28, 1.0),
    "sea": ("ital", SEA_LABEL, 1.6, 22, 1.0),
    "region": ("ital", C("#CFA3C8"), 1.8, 21, 0.85),
    "line": ("reg", COPPER, 1.6, 20, 0.95),
    "continent": ("bold", COPPER, 2.4, 24, 1.0),
    "number": ("semib", "#FFF3E2", 2.0, 27, 1.0),
}


def _wraps(name):
    """« Bosnie-Herzégovine » → aussi en deux ou trois lignes."""
    out = [name]
    cuts = [i for i, ch in enumerate(name) if ch in " -" and 1 < i < len(name) - 2]

    def split(ids):
        parts, last = [], 0
        for i in ids:
            parts.append(name[last:i + 1].strip())
            last = i + 1
        return "\n".join(parts + [name[last:].strip()])

    if cuts:
        out.append(min((split([i]) for i in cuts), key=lambda s: max(map(len, s.split("\n")))))
    if len(cuts) > 1:
        pairs = [(i, j) for k, i in enumerate(cuts) for j in cuts[k + 1:]]
        out.append(min((split(p) for p in pairs), key=lambda s: max(map(len, s.split("\n")))))
    return out


class Labeler:
    """Place les noms un par un, en pixels, et refuse tout chevauchement."""

    def __init__(self, ax, extent, reserve=()):
        self.ax, self.extent = ax, extent
        self.rect = ax._lock_rect
        self.w, self.h = self.rect[2] * W, self.rect[3] * H
        self.boxes = []
        self.missed = []
        self.reach = 230
        self.mask = None
        self.edge = 34
        for r in reserve:
            self.reserve_fig(r)
        self.fixed = list(self.boxes)

    def px(self, lon, lat):
        a, b, c, d = self.extent
        return (lon - a) / (b - a) * self.w, (lat - c) / (d - c) * self.h

    def geo(self, x, y):
        a, b, c, d = self.extent
        return a + x / self.w * (b - a), c + y / self.h * (d - c)

    def to_px(self, geom):
        a, b, c, d = self.extent
        kx, ky = self.w / (b - a), self.h / (d - c)
        g = shapely.transform(geom, lambda p: (p - [a, c]) * [kx, ky])
        g = shapely.simplify(g, 1.0)
        return g if g.is_valid else shapely.make_valid(g)

    def reserve_fig(self, r, pad=8):
        x, y, w, h = r
        x0, y0 = (x - self.rect[0]) * W, (y - self.rect[1]) * H
        self.boxes.append((x0 - pad, y0 - pad, x0 + w * W + pad, y0 + h * H + pad))

    def set_land(self, geoms):
        """Masque terre/mer au quart de la résolution, pour poser les renvois plutôt en mer."""
        k = 4
        im = Image.new("L", (int(self.w // k) + 1, int(self.h // k) + 1), 0)
        dr = ImageDraw.Draw(im)
        for g in geoms:
            for p in _polys(self.to_px(g)):
                pts = [(x / k, y / k) for x, y in p.exterior.coords]
                if len(pts) > 2:
                    dr.polygon(pts, fill=1)
        self.mask = np.pad(np.asarray(im, np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        self.k = k

    def land_share(self, b):
        k, m = self.k, self.mask
        x0, x1 = np.clip((b[:, 0] / k).astype(int), 0, m.shape[1] - 2), np.clip((b[:, 2] / k).astype(int) + 1, 1, m.shape[1] - 1)
        y0, y1 = np.clip((b[:, 1] / k).astype(int), 0, m.shape[0] - 2), np.clip((b[:, 3] / k).astype(int) + 1, 1, m.shape[0] - 1)
        s = m[y1, x1] - m[y0, x1] - m[y1, x0] + m[y0, x0]
        return s / np.maximum((x1 - x0) * (y1 - y0), 1)

    def free(self, b, pad=4):
        b = np.atleast_2d(np.asarray(b, float))
        ok = (b[:, 0] > self.edge) & (b[:, 1] > self.edge) & (b[:, 2] < self.w - 12) & (b[:, 3] < self.h - self.edge)
        if self.boxes:
            o = np.asarray(self.boxes)
            hit = ((b[:, None, 0] - pad < o[None, :, 2]) & (b[:, None, 2] + pad > o[None, :, 0])
                   & (b[:, None, 1] - pad < o[None, :, 3]) & (b[:, None, 3] + pad > o[None, :, 1])).any(1)
            ok &= ~hit
        return ok

    @staticmethod
    def around(c, size):
        c = np.atleast_2d(c)
        w, h = size
        return np.column_stack([c[:, 0] - w / 2, c[:, 1] - h / 2, c[:, 0] + w / 2, c[:, 1] + h / 2])

    def write(self, x, y, text, style, fs, box_=None, color=None):
        font, col, halo, z, alpha = STYLES[style]
        lon, lat = self.geo(x, y)
        self.ax.text(lon, lat, text, fontproperties=FP[font], fontsize=fs, color=color or col, alpha=alpha,
                     ha="center", va="center", linespacing=1.0, zorder=z,
                     path_effects=[pe.withStroke(linewidth=halo, foreground=BG, alpha=0.9)])
        self.boxes.append(tuple(box_ if box_ is not None else self.around((x, y), text_px(text, font, fs))[0]))

    def area(self, geom, names, style, sizes, anchor=None, overflow=0.6, leader=False, color=None, quiet=False,
             max_land=1.0):
        """Nom à l’intérieur d’un polygone ; sinon léger débord ; sinon renvoi par un trait."""
        font = STYLES[style][0]
        g = self.to_px(geom)
        view = box(self.edge, self.edge, self.w - 12, self.h - self.edge)
        parts = sorted(_polys(g.intersection(view)), key=lambda p: -p.area)
        if not parts or parts[0].area < 3:
            return False
        full = MultiPolygon(parts) if len(parts) > 1 else parts[0]
        if not full.is_valid:
            full = shapely.make_valid(full)
        main = parts[0]
        start = None
        if anchor is not None:
            ax_, ay_ = self.px(*anchor)
            if full.distance(Point(ax_, ay_)) < 60:
                start = (ax_, ay_)
        if start is None:
            c = shapely.maximum_inscribed_circle(main, tolerance=2).coords[0] if main.area > 60 else main.centroid.coords[0]
            start = c
        grids = []
        for part in parts[:5]:
            if part.area < main.area * 0.15:
                break
            x0, y0, x1, y1 = part.bounds
            step = max(5.0, math.sqrt((x1 - x0) * (y1 - y0) / 700))
            gx, gy = np.meshgrid(np.arange(x0, x1 + step, step), np.arange(y0, y1 + step, step))
            grids.append(np.column_stack([gx.ravel(), gy.ravel()]))
        cand = np.vstack(grids)
        cand = cand[np.argsort(np.hypot(cand[:, 0] - start[0], cand[:, 1] - start[1]))]
        cand = np.vstack([[start], cand])
        shapely.prepare(full)
        for fs in sizes:
            for text in names:
                b = self.around(cand, text_px(text, font, fs))
                b, c = b[(k := self.free(b))], cand[k]
                if len(b):
                    inside = shapely.covers(full, shapely.box(*b.T))
                    if inside.any():
                        i = int(np.argmax(inside))
                        self.write(*c[i], text, style, fs, b[i], color)
                        return True
        for fs in (sizes[len(sizes) // 2], sizes[-1]):
            best = None
            for text in names:
                b = self.around(cand, text_px(text, font, fs))
                b, c = b[(k := self.free(b))][:900], cand[k][:900]
                if len(b):
                    cells = shapely.box(*b.T)
                    share = shapely.area(shapely.intersection(full, cells)) / shapely.area(cells)
                    i = int(np.argmax(share))
                    if share[i] >= overflow and (best is None or share[i] > best[0]):
                        best = (share[i], c[i], text, b[i])
            if best:
                self.write(*best[1], best[2], style, fs, best[3], color)
                return True
        if leader and self.leader(start, names, style, sizes[-1], color, max_land=max_land):
            return True
        if not quiet:
            self.missed.append(names[0].replace("\n", " "))
        return False

    def leader(self, start, names, style, fs, color=None, reach=None, max_land=1.0):
        font = STYLES[style][0]
        reach = reach or self.reach
        x, y = start
        if not (self.edge < x < self.w - 12 and self.edge < y < self.h - self.edge) or any(
                a < x < c and b < y < d for a, b, c, d in self.fixed):
            return False  # le pays est sous un encart ou coupé par le bord
        ang, rad = np.meshgrid(np.linspace(0, 2 * np.pi, 36, endpoint=False), np.arange(26, reach, 12))
        ang, rad = ang.ravel(), rad.ravel()
        best = None
        for text in names[:2]:
            w, h = text_px(text, font, fs)
            tip = np.column_stack([start[0] + np.cos(ang) * rad, start[1] + np.sin(ang) * rad])
            c = tip + np.column_stack([np.cos(ang) * w / 2, np.sin(ang) * h / 2])
            b = self.around(c, (w, h))
            ok = self.free(b, 5)
            for f in np.linspace(0.3, 0.95, 9):
                p = np.asarray(start) + (tip - start) * f
                ok &= self.free(np.column_stack([p - 2, p + 2]), 0)
            score = rad + (110 * self.land_share(b) if self.mask is not None else 0)
            if max_land < 1:
                ok &= self.land_share(b) <= max_land
            score = np.where(ok, score, np.inf)
            i = int(np.argmin(score))
            if np.isfinite(score[i]) and (best is None or score[i] < best[0]):
                best = (score[i], c[i], tip[i], text, b[i])
        if best is None:
            return False
        _, c, tip, text, b = best
        p, q = self.geo(*start), self.geo(*tip)
        self.ax.plot([p[0], q[0]], [p[1], q[1]], color=BG, lw=2.2, zorder=24, alpha=0.8)
        self.ax.plot([p[0], q[0]], [p[1], q[1]], color=color or STYLES[style][1], lw=0.8, zorder=25)
        for f in np.linspace(0.1, 1, 8):
            m = np.asarray(start) + (np.asarray(tip) - start) * f
            self.boxes.append((m[0] - 2, m[1] - 2, m[0] + 2, m[1] + 2))
        self.write(*c, text, style, fs, b, color)
        return True

    def spot(self, lon, lat, text, style, fs, reach=260, sea=True):
        """Nom libre (océan, continent) : au plus près du point voulu, sans rien toucher."""
        x, y = self.px(lon, lat)
        size = text_px(text, STYLES[style][0], fs)
        gx, gy = np.meshgrid(np.arange(-reach, reach + 1, 13), np.arange(-reach, reach + 1, 13))
        c = np.column_stack([x + gx.ravel(), y + gy.ravel()])
        c = c[np.argsort(np.hypot(gx.ravel(), gy.ravel()))]
        b = self.around(c, size)
        ok = self.free(b, 6)
        if sea and self.mask is not None:
            ok &= self.land_share(b) < 0.02
        if not ok.any():
            self.missed.append(text)
            return False
        i = int(np.argmax(ok))
        self.write(*c[i], text, style, fs, b[i])
        return True

    def dot_box(self, lon, lat, r):
        x, y = self.px(lon, lat)
        return (x - r, y - r, x + r, y + r)

    def city(self, lon, lat, name, capital, fs=None, reserved=None):
        """Point + nom collé au point. Rien n’est dessiné si le nom ne tient pas."""
        style = "capital" if capital else "city"
        fs = fs or (7.8 if capital else 6.8)
        r = 7.5 if capital else 5.5
        dot = self.dot_box(lon, lat, r)
        if reserved in self.boxes:
            self.boxes.remove(reserved)
        if not self.free([dot], 0)[0]:
            return False
        x, y = self.px(lon, lat)
        for size in (fs, fs - 0.9):
            w, h = text_px(name, STYLES[style][0], size)
            g = r + 4
            opts = [(g + w / 2, 0), (-g - w / 2, 0), (0, g + h / 2), (0, -g - h / 2)]
            opts += [(sx * (g * 0.7 + w / 2), sy * (g * 0.5 + h / 2)) for sx in (1, -1) for sy in (1, -1)]
            opts += [(sx * w * 0.3, sy * (g + h / 2)) for sx in (1, -1) for sy in (1, -1)]
            c = np.array(opts) + [x, y]
            b = self.around(c, (w, h))
            ok = self.free(b, 2)
            if ok.any():
                i = int(np.argmax(ok))
                self.ax.scatter([lon], [lat], s=34 if capital else 15, linewidths=0.7,
                                facecolors="#FFFFFF" if capital else COPPER_BRIGHT, edgecolors=BG, zorder=31)
                self.boxes.append(dot)
                self.write(*c[i], name, style, size, b[i])
                return True
        return False


# ---------------------------------------------------------------------------
# Couches de noms
# ---------------------------------------------------------------------------

STATE_NAMES = {
    "État de New York": "New York", "fédéral": "District fédéral", "Níngxià": "Ningxia",
    "État de Mexico": "Mexico (État)", "Pernambouc": "Pernambouc",
}
STATE_SKIP = {
    ("USA", "DC"), ("MEX", "DF"), ("AUS", "JB"), ("AUS", "CT"), ("IND", "CH"), ("IND", "LD"),
    ("IND", "PY"), ("IND", "DH"), ("IND", "DL"), ("BRA", "DF"), ("ARG", "DF"),
}
STATE_CODES = {"USA", "CAN", "BRA"}


def label_countries(lab, countries, rank_max, skip, aliases, top=13.0, low=6.4, leaders=True, suffix=None):
    rows = []
    for _, row in countries.iterrows():
        code = txt(row.get("ADM0_A3"))
        try:
            rank = int(row.get("LABELRANK", 9))
        except (TypeError, ValueError):
            rank = 9
        if rank > rank_max or code in skip or code in MICROSTATES:
            continue
        name = txt(row.get("NAME_FR"), txt(row.get("NAME")))
        name = (aliases or {}).get(name, name)
        if name:
            rows.append((lab.to_px(row.geometry).area, rank, code, name.upper(), row))
    # Les petits d’abord : ils n’ont qu’une place possible, les grands s’arrangent.
    # Sur les cartes du monde, la place manque : les pays majeurs passent avant.
    rows.sort(key=lambda r: (leaders == "mer" and r[1] > 4, r[0]))
    for area, rank, code, name, row in rows:
        fs = min(top, {1: 13, 2: 13, 3: 11.5, 4: 10}.get(rank, 9), max(low, 4.2 + math.sqrt(max(area, 1)) / 26))
        sizes = list(np.arange(fs, low - 0.01, -0.6)) or [low]
        x, y = row.get("LABEL_X"), row.get("LABEL_Y")
        anchor = None if x is None or (isinstance(x, float) and math.isnan(x)) else (float(x), float(y))
        names = _wraps(name)
        if suffix and code in suffix:
            names = [n + "\n" + suffix[code] for n in names]
        # leaders="mer" : renvoi seulement si le nom tombe en mer (cartes du monde, trop denses à terre)
        at_sea = leaders == "mer"
        lab.area(row.geometry, names, "country", sizes, anchor, overflow=0.62,
                 leader=bool(leaders) and (not at_sea or area > 30), max_land=0.12 if at_sea else 1.0)


def label_states(lab, states, top=7.6, low=5.6):
    rows = []
    for _, r in states.iterrows():
        key = (r["adm0_a3"], txt(r.get("postal")))
        name = txt(r.get("name_fr"))
        if not name or key in STATE_SKIP:
            continue
        rows.append((lab.to_px(r.geometry).area, STATE_NAMES.get(name, name), key, r))
    rows.sort(key=lambda r: r[0])
    for area, name, (country, code), r in rows:
        if area < 60:
            continue
        sizes = list(np.arange(top, low - 0.01, -0.5))
        anchor = (float(r["longitude"]), float(r["latitude"]))
        names = _wraps(name)
        if lab.area(r.geometry, names, "state", sizes, anchor, overflow=0.80, quiet=True):
            continue
        start = lab.px(*anchor)
        if country in ("USA", "MEX", "CAN") and lab.leader(start, names, "state", low + 0.4, reach=330, max_land=0.12):
            continue
        if country in STATE_CODES and code and lab.area(r.geometry, [code], "state", [low], anchor, overflow=0.5, quiet=True):
            continue
        lab.missed.append(name)


# Natural Earth marque aussi des sièges secondaires ou d’anciennes capitales.
REAL_CAPITALS = {"Dodoma", "Porto-Novo", "Sri Jayawardenapura", "Gitega"}
FORMER_CAPITALS = {"Dar es Salam", "Abidjan", "Rangoun", "Bujumbura", "Malabo"}
# Capitales trop récentes pour Natural Earth (Guinée équatoriale : décret de janvier 2026)
NEW_CAPITALS = [(10.82, 1.59, "Ciudad de la Paz", "GNQ")]
CITY_NAMES = {"Noursoultan": "Astana"}
REGION_NAMES = {
    "Asir Mountains": "Hedjaz", "Kilimanjaro": "Kilimandjaro", "Chaîne montagneuse Asir": "monts Asir", "Alborz Mountains": "Elbourz", "Cordillera Oriental": "cordillère Orientale",
    "Amazon Delta": "delta de l’Amazone", "Aldanskoye Nagor'ye": "plateau de l’Aldan",
    "Khorat Plateau": "plateau de Khorat", "Central Lowlands": "Basses terres centrales",
}


def pick_cities(places, extent, city_rank, include_capitals, world_cities, skip_country):
    lon0, lon1, lat0, lat1 = extent
    p = places.cx[lon0:lon1, lat0:lat1]
    if p.empty:
        return []
    cap = ((p["FEATURECLA"] == "Admin-0 capital") & ~p["NAME_FR"].isin(FORMER_CAPITALS)) | p["NAME_FR"].isin(REAL_CAPITALS)
    p = p.assign(CAP=cap)
    keep = p["SCALERANK"] <= city_rank
    if include_capitals:
        keep |= cap
    if world_cities:
        keep |= p["WORLDCITY"] == 1
    # une petite ville n’apparaît que si elle est capitale d’un État ou d’une province
    keep &= cap | (p["POP_MAX"] >= 300000) | p["FEATURECLA"].astype(str).str.contains("Admin-1 capital|Admin-0")
    p = p[keep & ~p["ADM0_A3"].isin(MICROSTATES | set(skip_country or ()))]
    p = p.sort_values(["SCALERANK", "POP_MAX"], ascending=[True, False])
    out = []
    for _, r in p.iterrows():
        name = txt(r.get("NAME_FR"), txt(r.get("NAME")))
        if name:
            out.append((float(r.geometry.x), float(r.geometry.y), CITY_NAMES.get(name, name), bool(r["CAP"])))
    if include_capitals:
        out[:0] = [(lon, lat, name, True) for lon, lat, name, code in NEW_CAPITALS
                   if lon0 < lon < lon1 and lat0 < lat < lat1 and code not in (skip_country or ())]
    return out


def label_seas(lab, data, extent, rank, anchors, skip, extra):
    for lon, lat, name, *size in extra or []:
        lab.spot(lon, lat, str(name).upper(), "sea", max(size[0] if size else 7.4, 6.4) + 0.6)
    if rank < 0:
        return
    marine = clip_gdf(data["marine"], extent, pad=0)
    if marine.empty:
        return
    marine = marine[(marine["scalerank"] <= rank)
                    & marine["featurecla"].isin({"ocean", "sea", "gulf", "bay", "channel", "strait"})]
    anchors = {str(k).lower(): v for k, v in (anchors or {}).items()}
    skip = {str(s).lower() for s in (skip or [])}
    seen = set()
    for _, row in marine.sort_values("scalerank").iterrows():
        name = txt(row.get("name_fr"), txt(row.get("name")))
        key = name.lower()
        if not name or key in skip or key in seen:
            continue
        sr = int(row.get("scalerank", 3) or 3)
        fs = 9.4 if sr <= 0 else 7.8 if sr <= 1 else 7.0
        if lab.area(row.geometry, _wraps(name.upper()), "sea", list(np.arange(fs, 5.7, -0.6)),
                    anchors.get(key), overflow=0.9, quiet=True):
            seen.add(key)


def label_regions(lab, data, extent, rank, skip):
    keep = {"Range/mtn", "Desert", "Basin", "Plateau", "Geoarea", "Pen/cape", "Plain", "Lowland", "Peninsula", "Delta"}
    gdf = clip_gdf(data["regions"], extent, pad=0)
    skip = {s.casefold() for s in (skip or [])}
    if not gdf.empty:
        cols = {c.upper(): c for c in gdf.columns}
        gdf = gdf[(gdf[cols["SCALERANK"]] <= rank) & gdf[cols["FEATURECLA"]].isin(keep)]
        for _, row in gdf.sort_values(cols["SCALERANK"]).iterrows():
            name = txt(row.get(cols.get("NAME_FR")), txt(row.get(cols.get("NAME"))))
            name = REGION_NAMES.get(name, name)
            if name and name.casefold() not in skip:
                lab.area(row.geometry, _wraps(name), "region", [6.8, 6.2], overflow=0.75, quiet=True)
    lon0, lon1, lat0, lat1 = extent
    pk = data["peaks"].cx[lon0:lon1, lat0:lat1]
    for _, row in pk[pk["scalerank"] <= min(2, int(rank))].iterrows():
        name = txt(row.get("name_fr"), txt(row.get("name")))
        name = REGION_NAMES.get(name, name)
        x, y = float(row.geometry.x), float(row.geometry.y)
        px, py = lab.px(x, y)
        w, h = text_px(name, "ital", 6.4)
        b = lab.around((px, py + 9 + h / 2), (w, h))
        if name and lab.free(b, 3)[0] and lab.free([lab.dot_box(x, y, 5)], 0)[0]:
            lab.ax.scatter([x], [y], s=12, c=COPPER_BRIGHT, marker="^", zorder=23, linewidths=0)
            lab.write(px, py + 9 + h / 2, name, "region", 6.4, b[0])


def draw_geolines(ax, geo, extent, lab=None):
    gl = clip_gdf(geo, extent, pad=0)
    if gl.empty:
        return
    gl.plot(ax=ax, color=COPPER, linewidth=0.7, linestyle=(0, (4, 3)), zorder=2.5, alpha=0.6)
    if lab is None:
        return
    for _, row in gl.iterrows():
        name = txt(row.get("name_fr"), txt(row.get("name")))
        if not name:
            continue
        for f in np.linspace(0.04, 0.96, 24):
            m = row.geometry.interpolate(f, normalized=True)
            x, y = lab.px(m.x, m.y)
            w, h = text_px(name.upper(), "reg", 6.2)
            b = lab.around((x, y + h / 2 + 5), (w, h))
            if lab.free(b, 4)[0] and lab.land_share(b)[0] < 0.02:
                lab.write(x, y + h / 2 + 5, name.upper(), "line", 6.2, b[0])
                break


def scale_bar(lab, length_km, loc):
    """Échelle ; à dessiner avant les noms pour qu’ils l’évitent."""
    lon0, lon1, lat0, lat1 = lab.extent
    lat = lat0 + (lat1 - lat0) * loc[1]
    lon = lon0 + (lon1 - lon0) * loc[0]
    dlon = length_km / (111.32 * max(0.2, math.cos(math.radians(lat))))
    x0, y = lab.px(lon, lat)
    x1, _ = lab.px(lon + dlon, lat)
    ends = [lab.geo(x, yy) for x, yy in ((x0, y + 8), (x0, y), (x1, y), (x1, y + 8))]
    lab.ax.plot(*zip(*ends), color=COPPER_BRIGHT, lw=1.5, zorder=33, solid_joinstyle="miter")
    label = f"{length_km:,} km".replace(",", " ")
    lab.write((x0 + x1) / 2, y + 16, label, "city", 6.8)
    lab.boxes.append((x0 - 6, y - 6, x1 + 6, y + 30))


# ---------------------------------------------------------------------------
# Carte complète
# ---------------------------------------------------------------------------

NO_DATA = "#45434C"


def draw_base_map(
    ax, data: dict, extent, *,
    detail="10m", admin1_iso=None, admin1_labels=None, rivers="50m", river_rank=5,
    country_labels=5, city_rank=3, region_skip=None, extra_cities=None, skip_country=None,
    choropleth=None, graticule=10, geolines=True, marine_rank=2, marine_anchors=None,
    marine_skip=None, extra_marine=None, show_cities=True, world_cities=True, skip_cities=None,
    include_capitals=True, relief=True, region_rank=3, plain_land=False, country_aliases=None,
    free_aspect=False, reserve=(), scalebar=None, label_top=13.0, label_low=6.4, leaders=True,
    label_suffix=None, before_labels=None, after_countries=None, borders=1.25, fills=None,
):
    countries = clip_gdf(data["countries"] if detail == "10m" else data["countries50"], extent)
    codes = [txt(c) for c in countries["ADM0_A3"]]

    if choropleth:
        colors = [NO_DATA if choropleth.get(c) is None else _copper_ramp(choropleth[c] / 100.0) for c in codes]
    elif plain_land:
        colors = [C("#9A4A88")] * len(codes)
    else:
        colors = [(fills or {}).get(c) or land_tint(c) for c in codes]
    if not countries.empty:
        countries.plot(ax=ax, facecolor=colors, edgecolor=COPPER_BRIGHT if plain_land else colors,
                       linewidth=1.15 if plain_land else 0.3, zorder=3)

    states = None
    if admin1_iso:
        a1 = data["admin1"]
        states = clip_gdf(a1[a1["adm0_a3"].isin(admin1_iso)], extent, pad=0.5)
        steps = (0.78, 0.94, 1.12, 1.30)
        shade = _greedy(states.geometry.simplify(0.02).values, 4, 0.03)
        states.plot(ax=ax, facecolor=[_shade(land_tint(c), steps[s]) for c, s in zip(states["adm0_a3"], shade)],
                    edgecolor="none", zorder=3.5)
        states.boundary.plot(ax=ax, color=BG, linewidth=1.3, alpha=0.55, zorder=4.4)
        states.boundary.plot(ax=ax, color=ADMIN1, linewidth=0.6, alpha=0.85, zorder=4.5)

    if relief and not countries.empty:
        draw_relief(ax, extent, countries.geometry)

    lakes = clip_gdf(data["lakes"] if detail == "10m" else data["lakes50"], extent, pad=0.8)
    lakes = lakes[lakes["scalerank"] <= 4]
    if not lakes.empty:
        lakes.plot(ax=ax, facecolor=OCEAN, edgecolor=COPPER_DIM, linewidth=0.4, zorder=5)
    if rivers:
        rv = data["rivers10"] if rivers == "10m" else data["rivers"]
        rv = clip_gdf(rv[rv["scalerank"] <= river_rank], extent, pad=0.8)
        if not rv.empty:
            rv.plot(ax=ax, color=RIVER, linewidth=0.6, zorder=4.8, alpha=0.7)

    # côtes : fines, avec leur lueur ; ce sont les frontières qui doivent ressortir
    coast = clip_gdf(data["coast"], extent, pad=0.5)
    if not coast.empty:
        coast.plot(ax=ax, color=COPPER, linewidth=1.2 if plain_land else 2.6 * borders, alpha=0.16, zorder=6)
        coast.plot(ax=ax, color=COPPER_BRIGHT, linewidth=1.35 if plain_land else 0.56 * borders, alpha=0.95, zorder=7)

    if not plain_land and borders:
        lines = clip_gdf(data["borders"], extent, pad=0.5)
        sure = lines["FEATURECLA"].str.startswith("International")
        for part, dash in ((lines[sure], "-"), (lines[~sure], (0, (2.6, 1.8)))):
            if not part.empty:
                part.plot(ax=ax, color=BG, linewidth=borders * 2.6, alpha=0.75, zorder=8)
                part.plot(ax=ax, color=BORDER, linewidth=borders, linestyle=dash, zorder=9)

    if graticule:
        draw_graticule(ax, extent, step=graticule)
    set_geo_view(ax, extent)
    if plain_land:
        return None

    if tuple(ax._lock_rect) == MAP_RECT:
        reserve = [*reserve, WIDGET_RECT]
    lab = Labeler(ax, extent, reserve)
    lab.set_land(countries.geometry)
    if leaders == "mer":
        lab.reach = 95
    if scalebar:
        scale_bar(lab, *scalebar)
    if before_labels:
        before_labels(lab)

    skip_country = set(skip_country or [])
    skip_low = {str(s).lower() for s in (skip_cities or [])}
    cities = []
    if show_cities:
        cities = [(float(a), float(b), n, c) for a, b, n, c in extra_cities or []]
        known = {c[2].lower() for c in cities}
        cities += [c for c in pick_cities(data["places"], extent, city_rank, include_capitals, world_cities, skip_country)
                   if c[2].lower() not in known]
        cities = [c for c in cities if c[2].lower() not in skip_low]
    # Les points des capitales sont réservés avant tout : aucun nom de pays ne les couvre.
    held = {}
    for lon, lat, name, cap in cities:
        if cap:
            held[name] = lab.dot_box(lon, lat, 8)
            lab.boxes.append(held[name])

    if country_labels is not None:
        label_countries(lab, countries, country_labels, skip_country, country_aliases,
                        label_top, label_low, leaders, label_suffix)
    if after_countries:
        after_countries(lab)
    for lon, lat, name, cap in cities:
        if cap and not lab.city(lon, lat, name, True, reserved=held.get(name)):
            lab.missed.append(f"({name})")
    if states is not None and admin1_labels:
        label_states(lab, states[states["adm0_a3"].isin(admin1_labels)])
    label_seas(lab, data, extent, marine_rank, marine_anchors, marine_skip, extra_marine)
    for lon, lat, name, cap in cities:
        if not cap:
            lab.city(lon, lat, name, False)
    if geolines:
        draw_geolines(ax, data["geolines"], extent, lab)
    if region_rank:
        label_regions(lab, data, extent, region_rank, region_skip)
    set_geo_view(ax, extent)
    if lab.missed:
        print("   sans place :", ", ".join(lab.missed))
    return lab


def _copper_ramp(t: float) -> str:
    t = min(1.0, max(0.0, t))
    # sombre -> clair
    (r1, g1, b1), (r2, g2, b2) = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (C("#2A1222"), C("#E090D0")))
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def mini_map(fig, rect, data, extent, title, detail="10m", labels=None, emphasize=False):
    x, y, w, h = rect
    ax = fig.add_axes(rect)
    ax.set_facecolor(C("#120A14"))
    ax.patch.set_facecolor(C("#120A14"))
    ax.patch.set_alpha(1.0)
    ax.set_zorder(90)
    extent = fit_extent(extent, aspect=(w * W) / (h * H))
    lon0, lon1, lat0, lat1 = (float(v) for v in extent)
    pad = 0.03 if emphasize else 0.12
    floor = 0.006 if emphasize else 0.02
    pad_lon = max((lon1 - lon0) * pad, floor)
    pad_lat = max((lat1 - lat0) * pad, floor)
    extent = (lon0 - pad_lon, lon1 + pad_lon, lat0 - pad_lat, lat1 + pad_lat)
    draw_base_map(
        ax,
        data,
        extent,
        detail=detail,
        country_labels=None,
        city_rank=0,
        rivers=False,
        graticule=0,
        geolines=False,
        marine_rank=-1,
        show_cities=False,
        river_rank=0,
        region_rank=0,
        relief=False,
        plain_land=True,
        free_aspect=True,
    )
    if emphasize:
        _emphasize_french_land(ax, data, extent)
    ax.set_facecolor(C("#120A14"))
    for s in ax.spines.values():
        s.set_visible(True)
        s.set_color(COPPER)
        s.set_linewidth(0.65)
    lon0, lon1, lat0, lat1 = extent
    for item in labels or []:
        lx, ly, lname = item[0], item[1], item[2]
        ax.scatter(
            [lx], [ly], s=14, facecolors=COPPER_BRIGHT, edgecolors=BG,
            marker="o", linewidths=0.4, zorder=18,
        )
        ax.text(
            lx + (lon1 - lon0) * 0.03,
            ly + (lat1 - lat0) * 0.03,
            lname,
            fontproperties=FP["med"],
            fontsize=7.2,
            color=TEXT,
            ha="left",
            va="bottom",
            zorder=19,
            path_effects=HALO_SOFT,
        )
    if title:
        ax.text(
            0.05,
            0.08,
            title,
            transform=ax.transAxes,
            fontproperties=FP["semib"],
            fontsize=7.2 if emphasize else 6.0,
            color=COPPER_BRIGHT,
            ha="left",
            va="bottom",
            zorder=20,
            path_effects=HALO,
        )
    return ax


def _emphasize_french_land(ax, data, extent):
    """Repasse le territoire français en clair, pour qu’une île se lise dans un petit cadre."""
    countries = data.get("countries")
    if countries is None or "SOVEREIGNT" not in countries.columns:
        return
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    lon0, lon1, lat0, lat1 = extent
    window = box(lon0, lat0, lon1, lat1)
    fr = countries[countries["SOVEREIGNT"] == "France"]
    if fr.empty:
        return
    piece = fr.copy()
    piece["geometry"] = piece.geometry.intersection(window)
    piece = piece[~piece.geometry.is_empty & piece.geometry.notna()]
    if piece.empty:
        ax.set_xlim(xlim)
        ax.set_ylim(ylim)
        return
    piece.plot(ax=ax, facecolor=C("#E8B0D8"), edgecolor=C("#FCE8F6"), linewidth=1.7, zorder=9)
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    ax.set_aspect("auto")
    ax.axis("off")


def save(fig, name: str):
    path = OUT / name
    draft = path.with_name(f".{name}.{os.getpid()}")  # jamais de carte à moitié écrite à l'écran
    fig.savefig(
        draft,
        format="png",
        dpi=DPI,
        facecolor=fig.get_facecolor(),
        edgecolor="none",
        pad_inches=0,
    )
    plt.close(fig)
    os.replace(draft, path)
    print(f"écrit {path} ({W}×{H})")
    return path
