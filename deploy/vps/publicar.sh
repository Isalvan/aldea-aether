#!/usr/bin/env bash
# Publica el último commit en el VPS. Uso: deploy/vps/publicar.sh usuario@servidor
# En WSL, SSH=ssh.exe usa las claves de Windows.
set -euo pipefail
DEST="${1:?Uso: publicar.sh usuario@servidor}"
SSH="${SSH:-ssh}"
cd "$(dirname "$0")/../.."
[ -z "$(git status --porcelain)" ] || { echo "Hay cambios sin commit: se publicaría otra cosa."; exit 1; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

(cd frontend && VITE_SPECTATOR=1 npx vite build --outDir "$TMP/web" --emptyOutDir)
git archive --format=tar.gz -o "$TMP/codigo.tgz" HEAD backend deploy
tar -czf "$TMP/web.tgz" -C "$TMP/web" .
for f in codigo web; do "$SSH" "$DEST" "cat > /tmp/$f.tgz" < "$TMP/$f.tgz"; done

"$SSH" "$DEST" bash -s <<'REMOTO'
set -euo pipefail
umask 022
CASA="$HOME/aldea"
mkdir -p "$CASA"/{codigo,data}
mkdir -p -m 700 "$CASA/run"
[ -f "$CASA/aldea.env" ] || { echo "Falta $CASA/aldea.env (mira deploy/vps/README.md)"; exit 1; }

# Primero el servidor: si no arranca, la web no se cambia
rm -rf "$CASA/codigo.nuevo"; mkdir "$CASA/codigo.nuevo"
tar -xzf /tmp/codigo.tgz -C "$CASA/codigo.nuevo"
rm -rf "$CASA/codigo"; mv "$CASA/codigo.nuevo" "$CASA/codigo"
export ALDEA_HOME="$CASA" ALDEA_UID="$(id -u)" ALDEA_GID="$(id -g)"
cd "$CASA/codigo/deploy/vps"
docker compose up -d --build --wait

NUEVA=/srv/sites/.aldea.nueva
rm -rf "$NUEVA"; mkdir "$NUEVA"
tar -xzf /tmp/web.tgz -C "$NUEVA"
chmod -R a+rX "$NUEVA"
rm -rf /srv/sites/.prev/aldea
[ ! -d /srv/sites/aldea ] || mv /srv/sites/aldea /srv/sites/.prev/aldea
mv "$NUEVA" /srv/sites/aldea
rm -f /tmp/codigo.tgz /tmp/web.tgz
echo "Publicado."
REMOTO
