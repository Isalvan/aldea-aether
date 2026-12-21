#!/usr/bin/env bash
# Recibe un paquete (tar.gz con backend/ y web/) por la entrada estándar y lo publica.
# Es lo único que puede ejecutar la clave de GitHub, así que no se fía del paquete:
# ni compose.yml ni este script salen de él. Los instala publicar.sh en ~/aldea/vps.
set -euo pipefail
umask 022
die() { echo "ERROR: $*" >&2; exit 1; }

CASA="$HOME/aldea"
SITIOS=/srv/sites
MAX=$((50 * 1024 * 1024))
[ -f "$CASA/aldea.env" ] || die "falta $CASA/aldea.env (mira deploy/vps/README.md)"
exec 9>"$CASA/vps/candado"
flock -w 300 9 || die "hay otro despliegue en marcha"

TMP="$(mktemp -d "$CASA/vps/paquete-XXXXXX")"
NUEVA="$SITIOS/.aldea.nueva"
trap 'rm -rf "$TMP" "$NUEVA"' EXIT
head -c $((MAX + 1)) > "$TMP/p.tgz"
[ "$(stat -c %s "$TMP/p.tgz")" -le "$MAX" ] || die "paquete demasiado grande"
tar -tvzf "$TMP/p.tgz" > "$TMP/lista" 2>/dev/null || die "el paquete no es un tar.gz válido"
# Un enlace dentro de la web podría enseñar archivos de fuera
if grep -qv '^[-d]' "$TMP/lista"; then die "el paquete solo puede llevar archivos y carpetas"; fi
mkdir "$TMP/p"
tar -xzf "$TMP/p.tgz" -C "$TMP/p" --no-same-permissions
[ -f "$TMP/p/backend/Dockerfile" ] && [ -f "$TMP/p/web/index.html" ] || die "paquete incompleto"

# Primero el servidor: si no arranca, vuelve la versión anterior y la web no se cambia
rm -rf "$CASA/codigo"; mkdir -p "$CASA/codigo" "$CASA/data"
mkdir -p -m 700 "$CASA/run"
mv "$TMP/p/backend" "$CASA/codigo/backend"
export ALDEA_HOME="$CASA" ALDEA_UID="$(id -u)" ALDEA_GID="$(id -g)"
cd "$CASA/vps"
docker tag aldea-aether aldea-aether:anterior 2>/dev/null || true
if ! docker compose up -d --build --wait --quiet-pull </dev/null; then
  docker compose logs --tail 30 aldea >&2 || true
  if docker tag aldea-aether:anterior aldea-aether 2>/dev/null; then
    docker compose up -d --no-build --wait </dev/null && echo "Vuelve la versión anterior." >&2
  fi
  die "la versión nueva no arranca"
fi

rm -rf "$NUEVA"
mv "$TMP/p/web" "$NUEVA"
chmod -R a+rX "$NUEVA"
mkdir -p "$SITIOS/.prev"
rm -rf "$SITIOS/.prev/aldea"
[ ! -d "$SITIOS/aldea" ] || mv "$SITIOS/aldea" "$SITIOS/.prev/aldea"
mv "$NUEVA" "$SITIOS/aldea"
docker image prune -f --filter label=es.aetherhub.app=aldea >/dev/null
echo "Publicado: $(cat "$SITIOS/aldea/version.txt" 2>/dev/null)"
