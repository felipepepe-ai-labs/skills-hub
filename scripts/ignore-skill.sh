#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# shellcheck disable=SC1091 source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

usage="Uso: $0 <skill>... | --all"

names=()
if [[ "${1:-}" == --all && "$#" -eq 1 ]]; then
  mapfile -t skill_dirs < <(skills_hub_skill_dirs "$ROOT_DIR")
  if [[ "${#skill_dirs[@]}" -gt 0 ]]; then
    mapfile -t names < <(skills_hub_new_skills "$ROOT_DIR" "${skill_dirs[@]}" | cut -f1)
  fi
else
  [[ "$#" -gt 0 ]] || { echo "$usage" >&2; exit 2; }
  for name in "$@"; do
    [[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "$usage" >&2; exit 2; }
  done
  names=( "$@" )
fi

[[ "${#names[@]}" -gt 0 ]] || { skills_hub_info "No hay skills nuevas que ignorar."; exit 0; }

file="$(skills_hub_ignore_file)"
mkdir -p "$(dirname "$file")"
touch "$file"
tmp="$(mktemp "$file.XXXXXX")"
{ cat "$file"; printf '%s\n' "${names[@]}"; } | sort -u > "$tmp"
mv "$tmp" "$file"
skills_hub_info "Ignoradas: ${names[*]} ($file)"
