#!/bin/sh
# Direkte Abhängigkeiten (samt Werkzeugen des Gates), von denen es eine neuere Version gibt, die mindestens so alt ist
# wie MIN_AGE — Schutz vor frisch kompromittierten Releases, dieselbe Regel wie in den Service-Vorlagen.
# Läuft im Dev-Container (Makefile, outdated). Exit 1: es gibt welche; scheitert uv, scheitert auch dieses Skript.
#
# `uv tree --outdated` kennt nur die direkten, beachtet das Alter aber nicht; `uv pip list --outdated` umgekehrt.
set -eu
MIN_AGE=${MIN_AGE:-7 days}

tree=$(uv tree --frozen --depth 1)
newer=$(uv pip list --python .venv --outdated --exclude-newer "$MIN_AGE")
direct=$(printf '%s\n' "$tree" | sed -n 's/^[├└]── \([A-Za-z0-9._-]*\).*/\1/p')
[ -n "$direct" ] || { echo "outdated: keine direkten Abhängigkeiten gelesen" >&2; exit 2; }

found=$(printf '%s\n--\n%s\n' "$direct" "$newer" |
    awk '$0 == "--" { list = 1; next } !list { direct[$1] = 1; next } $1 in direct { print $1, $2, "->", $3 }')
[ -z "$found" ] || { echo "$found"; exit 1; }
