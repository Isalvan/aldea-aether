#!/usr/bin/env bash
# Escribe en la salida estándar el paquete del último commit, con la web de solo mirar.
set -euo pipefail
cd "$(dirname "$0")/../.."
[ -z "$(git status --porcelain)" ] || { echo "Hay cambios sin commit: se publicaría otra cosa." >&2; exit 1; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
git archive HEAD backend | tar -x -C "$TMP"
(cd frontend && VITE_SPECTATOR=1 npx vite build --outDir "$TMP/web" --emptyOutDir) >&2
git rev-parse HEAD > "$TMP/web/version.txt"
tar -cz -C "$TMP" backend web
