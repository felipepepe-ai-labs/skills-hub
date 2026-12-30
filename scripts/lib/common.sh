#!/usr/bin/env bash

set -euo pipefail

skills_hub_root_dir() {
  local script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  cd "$script_dir/.." && pwd
}

skills_hub_info() {
  echo "[skills-hub] $*"
}

skills_hub_warn() {
  echo "WARN: $*" >&2
}

skills_hub_die() {
  echo "ERROR: $*" >&2
  exit 1
}

skills_hub_require_command() {
  local cmd="${1:?missing command name}"
  command -v "$cmd" >/dev/null 2>&1 || skills_hub_die "$cmd no esta instalado."
}

skills_hub_require_file() {
  local file="${1:?missing file path}"
  [[ -f "$file" ]] || skills_hub_die "No existe $file"
}

skills_hub_require_dir() {
  local dir="${1:?missing dir path}"
  [[ -d "$dir" ]] || skills_hub_die "No existe $dir"
}

skills_hub_validate_json() {
  local file="${1:?missing json file}"
  node -e 'JSON.parse(require("node:fs").readFileSync(process.argv[1], "utf8"))' "$file" \
    >/dev/null 2>&1 || skills_hub_die "JSON invalido en $file"
}

# Extrae metadata.version del frontmatter YAML de un SKILL.md. Devuelve "?"
# si el fichero no existe o no tiene ese campo.
skills_hub_skill_version() {
  local file="${1:?missing SKILL.md path}"
  local version=""
  if [[ -f "$file" ]]; then
    version="$(awk '/^---[[:space:]]*$/{c++; next} c==1' "$file" \
      | grep -m1 -E '^[[:space:]]*version:' \
      | sed -E 's/^[[:space:]]*version:[[:space:]]*"?([^"]*)"?[[:space:]]*$/\1/')"
  fi
  echo "${version:-?}"
}

skills_hub_source_sync_map() {
  local map_file="${1:?missing sync map path}"
  # shellcheck disable=SC1090
  source "$map_file"
}

# Aborta si la ruta vive en un filesystem de red (NAS). Invariante del proyecto:
# todo (clon y destinos de instalacion) debe quedar en disco local de la maquina.
# Detecta por TIPO de filesystem (no por ruta hardcodeada) usando findmnt.
skills_hub_assert_local() {
  local target="${1:?missing path}"
  local label="${2:-ruta}"

  command -v findmnt >/dev/null 2>&1 || {
    skills_hub_warn "findmnt no disponible: no se puede verificar que '$target' sea local."
    return 0
  }

  # Resuelve al mount mas cercano aunque el path aun no exista.
  local probe="$target"
  while [[ ! -e "$probe" && "$probe" != "/" ]]; do
    probe="$(dirname "$probe")"
  done

  # findmnt --target puede devolver varias lineas si hay mounts apilados
  # (p. ej. autofs + cifs sobre el mismo punto). Cualquier capa de red basta
  # para considerar la ruta remota.
  local fstype
  while IFS= read -r fstype; do
    [[ -n "$fstype" ]] || continue
    case "$fstype" in
      nfs | nfs4 | cifs | smb | smb2 | smb3 | smbfs | fuse.sshfs | afs | 9p)
        skills_hub_die "$label en filesystem de red ($fstype): $target. Debe estar en disco local (sin NAS). Clona el repo localmente."
        ;;
    esac
  done < <(findmnt -nro FSTYPE --target "$probe" 2>/dev/null || true)
}

# Lista local (por máquina) de skills que no se quieren subir a ningún repo.
skills_hub_ignore_file() {
  echo "$HOME/.config/skills-hub/ignored-skills"
}

# Autor declarado en el frontmatter de un SKILL.md, o "desconocido".
skills_hub_skill_author() {
  local file="${1:?missing SKILL.md path}" author
  author="$(awk '/^---[[:space:]]*$/{c++; next} c==1' "$file" \
    | sed -nE 's/^[[:space:]]*author:[[:space:]]*"?([^"]*)"?[[:space:]]*$/\1/p' | head -n 1)"
  echo "${author:-desconocido}"
}

# Directorios de skills de las apps detectadas en esta máquina.
skills_hub_skill_dirs() {
  local root="${1:?missing root dir}" install_path detect_csv sources_csv dp
  local -a detect_list
  while IFS=$'\t' read -r _ install_path detect_csv sources_csv; do
    [[ -n "$sources_csv" ]] || continue
    IFS=',' read -r -a detect_list <<< "$detect_csv"
    for dp in "${detect_list[@]}"; do
      [[ -n "$dp" && -e "$(eval echo "$dp")" ]] || continue
      eval echo "$install_path"
      break
    done
  done < <(node "$root/scripts/lib/catalog.mjs" app-sources)
}

# Imprime "nombre<TAB>ruta" de las skills que no son del catálogo, no las
# instaló sync y no están ignoradas. Argumentos: raíz del repo y directorios
# de skills. Los enlaces simbólicos los gestiona otra herramienta y se omiten.
skills_hub_new_skills() {
  local root="${1:?missing root dir}" source_dir dir skill_dir name file
  shift
  local -A known=([synced]=1)

  while IFS= read -r source_dir; do
    for skill_dir in "$root/$source_dir"/*/; do
      [[ -d "$skill_dir" ]] && known["$(basename "$skill_dir")"]=1
    done
  done < <(node "$root/scripts/lib/catalog.mjs" all-skill-sources)

  for dir in "$@"; do
    file="$dir/.skills-hub-manifest"
    [[ -f "$file" ]] || continue
    while IFS= read -r name; do
      [[ -n "$name" ]] && known["$name"]=1
    done < "$file"
  done

  file="$(skills_hub_ignore_file)"
  if [[ -f "$file" ]]; then
    while IFS= read -r name; do
      [[ -n "$name" ]] && known["$name"]=1
    done < "$file"
  fi

  for dir in "$@"; do
    for skill_dir in "$dir"/*/; do
      skill_dir="${skill_dir%/}"
      name="$(basename "$skill_dir")"
      [[ "$name" == _* || -L "$skill_dir" || ! -f "$skill_dir/SKILL.md" ]] && continue
      [[ -n "${known[$name]:-}" ]] && continue
      known["$name"]=1
      printf '%s\t%s\n' "$name" "$skill_dir"
    done
  done
}
