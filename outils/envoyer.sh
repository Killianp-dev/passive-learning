#!/bin/bash
# Signe la version décrite dans debian/changelog et l'envoie au PPA, où Launchpad construit le paquet.
#   outils/envoyer.sh           signe, montre ce qui va partir, demande confirmation, envoie
#   outils/envoyer.sh --essai   tout, sauf l'envoi
# Lancer outils/construire.sh avant : il vérifie le paquet et prépare l'image Docker qui contient dput.
set -euo pipefail
PROJET="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
PPA="${PPA:-ppa:killianp-dev/passive-learning}"
CLE="${CLE:-B4DEB45FCB71F3B10368A9048678646F17BBE32D}"
export GNUPGHOME="${GNUPGHOME:-$HOME/.gnupg-launchpad}"
export GPG_TTY="$(tty || true)"

cd "$PROJET"
NOM="$(dpkg-parsechangelog -S Source)_$(dpkg-parsechangelog -S Version)"
SORTIE="$PROJET/paquets/ppa"
rm -rf "$SORTIE"; mkdir -p "$SORTIE/source"
tar --exclude=./paquets --exclude=./.git --exclude=__pycache__ -cf - . | tar -C "$SORTIE/source" -xf -
(cd "$SORTIE/source" && dpkg-buildpackage -S -d -nc --sign-key="$CLE" > "$SORTIE/journal.txt" 2>&1) || { tail -15 "$SORTIE/journal.txt" >&2; exit 1; }
rm -rf "$SORTIE/source"
gpg --verify "$SORTIE/${NOM}_source.changes" 2>&1 | grep -iE "good|bonne"

echo; grep -E "^(Version|Distribution|Changed-By):" "$SORTIE/${NOM}_source.changes"; echo "Destination: $PPA"; echo
options=(-u -U -P)  # signature vérifiée ci-dessus ; dossier en lecture seule ; FTP passif, requis derrière Docker
if [ "${1:-}" = --essai ]; then
  options+=(-s)
else
  read -rp "Envoyer au PPA ? Cette version ne pourra plus être modifiée, seulement remplacée par une suivante. [oui/non] " reponse
  [ "$reponse" = oui ] || { echo "Rien n'a été envoyé."; exit 0; }
fi
# La clé reste sur ce PC : le conteneur ne reçoit que les fichiers déjà signés.
docker run --rm -v "$SORTIE":/ppa:ro passive-learning-construction dput "${options[@]}" "$PPA" "/ppa/${NOM}_source.changes"
