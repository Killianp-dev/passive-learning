# Passive Learning

**Apprenez sans vous en rendre compte.**

Des cartes de géographie se relaient sur votre fond d'écran. Vous travaillez, elles sont là ; un jour, vous savez où se trouve Gitega.

![Un paysage orange sur un écran, la carte de l'Europe dans les mêmes couleurs sur l'autre](captures/bureau-orange.jpg)

- **13 cartes** : les continents, le monde, la France, les petits États, les fuseaux horaires, latitude et longitude.
- **À vos couleurs** : avec deux écrans, votre image reste sur l'un et les cartes prennent ses couleurs sur l'autre. Avec un seul, vous choisissez la couleur.
- **Un petit widget** : temps restant, carte suivante, pause.

![Un paysage bleu et la carte de l'Océanie en bleu](captures/bureau-bleu.jpg)

<img src="captures/fenetre.png" width="480" alt="La fenêtre de l'application : aperçu, rotation, couleur des cartes, choix du fond">

*English: detailed map wallpapers that change through the day and take the colours of your other screen, for Ubuntu 26.04 LTS (GNOME). The maps and the interface are in French.*

Il faut **Ubuntu 26.04 LTS ou plus récent**, avec son bureau d'origine (GNOME).

## Installer

```bash
sudo add-apt-repository ppa:killianp-dev/passive-learning
sudo apt install passive-learning
```

Les nouvelles versions arrivent ensuite avec les mises à jour du système. On peut aussi télécharger le paquet seul dans les [versions publiées](https://github.com/Killianp-dev/passive-learning/releases), mais il ne se mettra pas à jour tout seul.

Ouvrir ensuite **Passive Learning** depuis le menu des applications et cliquer sur « Commencer ». Rien ne change sur le bureau avant ce clic.

## Désinstaller

1. Dans l'application, menu « Arrêter Passive Learning » : votre fond d'écran d'avant revient.
2. `sudo apt remove passive-learning`

Dans l'autre ordre, la dernière carte reste affichée ; il suffit alors de choisir un fond dans les Paramètres. Les réglages restent dans `~/.config/passive-learning`, `~/.local/state/passive-learning` et `~/.cache/passive-learning`, à effacer si on le souhaite.

## Utiliser

| | Singlescreen | Dualscreen |
|---|---|---|
| Fond | Les cartes, sur tous les écrans | Les cartes sur un écran, l'image choisie sur les autres |
| Couleur des cartes | Au choix : pastilles ou « Autre couleur… » | Tirée de l'image ; une autre pastille la remplace |

- Avec un seul écran branché, c'est toujours Singlescreen ; Dualscreen revient de lui-même quand on rebranche le second.
- Une nouvelle couleur s'applique d'abord à la carte affichée, puis aux autres en arrière-plan : comptez quelques minutes sur une petite machine. Les 6 dernières couleurs sont gardées.
- 36 fonds 4K sont livrés avec l'application : 4 paysages dessinés pour elle, et une sélection libre de fonds de GNOME, de KDE et d'Ubuntu. Vos images viennent à la suite.
- « Ajouter des images… » copie des fonds dans votre dossier, vide au départ (`Images/Passive Learning`, modifiable).
- Des images placées dans `~/.local/share/passive-learning/fonds` rejoignent la collection, sur ce PC seulement.

**Widget**, sur la carte : clic pour l'ouvrir ou le replier, clic ailleurs pour le replier, glisser pour le déplacer, double-clic pour le remettre à sa place. Il affiche le temps restant, change de carte, met en pause.

Une carte n'est jamais rognée ni déformée. Entre 4:3 et 21:9, elle est redessinée au format de l'écran ; au-delà, elle est centrée. Sous 1920 pixels de large, les petits noms sont difficiles à lire.

En cas de problème : `journalctl --user -u 'passive-learning-*' --since today`

## Développer

```
passive-learning          commande : enable, disable, rotate, refresh, render, widget, ou rien pour la fenêtre
passive_learning/         l'application
  session.py              mise en route et arrêt pour la personne connectée
  config.py               réglages et emplacements
  ecrans.py               écrans branchés, zone libre sous la barre et le dock
  couleurs.py             pastilles tirées d'une image
  fond.py                 composition de l'image de fond
  rotation.py             choix de la carte et mise à l'écran
  rendu.py                cartes redessinées en arrière-plan
  pilote.py               commandes communes à la fenêtre et au widget
  fenetre.py, widget.py   ce qu'on voit
cartes/                   cartes d'origine, générateur (generate_cartes.py, _gen/), données (_data/)
fonds/                    fonds livrés avec l'application ; auteurs et licences dans credits.json
systemd/, bureau/         unités, lanceur, icône, fiche AppStream
outils/                   construire.sh : le paquet ; envoyer.sh : vers le PPA ; alleger_donnees.py : _data/ à partir de Natural Earth ; dessiner_paysages.py : les paysages de fonds/
debian/                   le paquet
```

```bash
python3 -m unittest discover -s tests    # ne touche ni au bureau ni aux réglages
outils/construire.sh                     # construit le paquet avec Docker, dans paquets/
cd cartes && PL_TEINTE=250:1.0 PL_SORTIE=/tmp python3 generate_cartes.py europe    # une carte, en bleu
```

Dans le générateur, écrire chaque couleur `E.C("#C24AAD")` (ou `C(...)` dans le moteur), dans sa version magenta : elle suivra la couleur choisie. Laisser telle quelle une couleur qui a un sens, comme le bleu des fleuves.

## Les cartes

| Fichier | Contenu | Cartouches |
|---|---|---|
| `amerique-du-nord.png` | Canada, USA (États + chaînes), Mexique, Groenland, Caraïbes | Canada, États-Unis, Mexique |
| `amerique-du-sud.png` | Continent, Andes, Amazonie, Patagonie | Brésil, Argentine, Colombie |
| `europe.png` | UK, Scandinavie, Balkans, Islande ; Alpes, Pyrénées, Carpates (France allégée) | France, Allemagne, Royaume-Uni |
| `afrique.png` | Continent + Madagascar ; Sahara, Nil, Grand Rift | Nigeria, Égypte, Afrique du Sud |
| `asie.png` | Inde, Chine, Japon, Asie du Sud-Est, Himalaya | Chine, Inde, Japon |
| `oceanie.png` | Australie, NZ, PNG, Mélanésie | Australie, Nouvelle-Zélande, Papouasie |
| `moyen-orient.png` | Anatolie → Iran + péninsule Arabique | Arabie saoudite, Iran, Turquie |
| `monde.png` | Pays, océans, continents | Population, religions, océans, records |
| `petits-etats.png` | Planisphère « Où sont-ils ? », puis micro-États, Petites Antilles, Pacifique, îles d’Afrique et de l’océan Indien | Capitales à retenir |
| `france.png` | Régions et chefs-lieux, départements, outre-mer | Chiffres clés, fuseaux d’outre-mer, Paris en 3 systèmes |
| `france-fleuves-villes.png` | Fleuves et rivières, 53 villes, numéros des départements, massifs | Fleuves, rivières, 8 plus grandes villes |
| `fuseaux-horaires.png` | Vrais fuseaux (heures de janvier), heure des villes quand il est midi à Paris, parallèle et méridien de Paris | Lire une coordonnée, heure d’été, changement de date |
| `coordonnees-gps.png` | Latitude, longitude, UTM, sur l’exemple de Paris | Globe, degrés-minutes-secondes et décimal, exercices, UTM |

Couverture vérifiée le 29 décembre 2026 : les 193 États de l’ONU, plus le Vatican, la Palestine, le Kosovo et Taïwan, ont leur nom et leur capitale (ou siège du gouvernement) sur au moins une carte hors `monde.png`.

### Sources et mises à jour (révision du 29 décembre 2026)

- Populations : ONU, World Population Prospects 2024, ou institut national quand il est plus récent (France : Insee, 1er janvier 2026).
- Part de chrétiens : Pew Research Center, année 2020, limitée aux pays cités par les fiches (`CHR` dans `generate_cartes.py`), car Pew n’autorise pas à redistribuer son tableau complet.
- Fuseaux : base IANA 2026f et timezone-boundary-builder, simplifiés dans `_data/fuseaux/fuseaux.gpkg`. Le fichier est figé : si un pays change d’heure, il faut le refaire.
- France : cours d’eau du Sandre (BD Carthage, classe 1) dans `_data/france/cours_eau.gpkg`, populations communales Insee 2023 dans `_data/france/villes.csv`, départements de l’IGN (Admin Express).
- Capitales corrigées à la main (Natural Earth est en retard) : `REAL_CAPITALS`, `FORMER_CAPITALS` et `NEW_CAPITALS` dans `_gen/engine.py`. Exemples : Gitega (Burundi), Ciudad de la Paz (Guinée équatoriale, janvier 2026).

Pas de carte dédiée Russie / Asie centrale (trop vide) ni Antarctique.

## Licence

Code et cartes : GPL-3.0 ou ultérieure. Les données gardent leur licence d'origine, détaillée dans `debian/copyright`. Les façons d'adapter une image à l'écran viennent de [HydraPaper](https://gitlab.com/gabmus/HydraPaper).
