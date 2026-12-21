#!/usr/bin/env bash
# Publica a mano el último commit y actualiza en el VPS recibir.sh y compose.yml.
# Uso: deploy/vps/publicar.sh usuario@servidor
# En WSL, SSH=ssh.exe usa las claves de Windows.
set -euo pipefail
DEST="${1:?Uso: publicar.sh usuario@servidor}"
SSH="${SSH:-ssh}"
cd "$(dirname "$0")"
PAQUETE="$(mktemp)"
trap 'rm -f "$PAQUETE"' EXIT
./empaquetar.sh > "$PAQUETE"
tar -cz recibir.sh compose.yml | "$SSH" "$DEST" 'mkdir -p ~/aldea/vps && tar -xz -C ~/aldea/vps'
"$SSH" "$DEST" '~/aldea/vps/recibir.sh' < "$PAQUETE"
