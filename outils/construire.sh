#!/bin/bash
# Construit le paquet dans un conteneur Ubuntu 26.04 (Docker) et le range dans paquets/. Rien n'est installé sur ce PC.
set -euo pipefail
PROJET="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
mkdir -p "$PROJET/paquets"
docker build -q -t passive-learning-construction - >/dev/null <<'IMAGE'
FROM ubuntu:26.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends build-essential debhelper dh-python lintian appstream desktop-file-utils gir1.2-adw-1 gir1.2-gtk-4.0 gsettings-desktop-schemas python3-gi python3-pil python3 dput ca-certificates >/dev/null
IMAGE
docker run --rm --network none -e MOI="$(id -u):$(id -g)" -v "$PROJET":/projet:ro -v "$PROJET/paquets":/paquets passive-learning-construction bash -ec '
  mkdir -p /b/passive-learning && tar -C /projet --exclude=./paquets --exclude=./.git --exclude=__pycache__ -cf - . | tar -C /b/passive-learning -xf -
  cd /b/passive-learning && dpkg-buildpackage -us -uc
  cd .. && lintian --fail-on error *.changes
  rm -rf passive-learning && cp ./* /paquets/ && chown "$MOI" /paquets/*'
