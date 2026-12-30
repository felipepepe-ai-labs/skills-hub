#!/usr/bin/env bash
set -euo pipefail

# Sube una skill instalada a skills-hub (público) o skills-casa (privado):
# rama desde develop y PR. Nunca mezcla. Trabaja en un worktree temporal para
# no tocar la rama ni los cambios del clon.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# shellcheck disable=SC1091 source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

usage() {
  echo "Uso: $0 <skill> --to=hub|casa [--from=<usuario@host>] [--dry-run] [--allow-private]" >&2
  exit 2
}

name="" target="" from="" dry_run=false allow_private=false
for arg in "$@"; do
  case "$arg" in
    --to=hub|--to=casa) target="${arg#--to=}" ;;
    --from=*) from="${arg#--from=}"; [[ "$from" =~ ^[A-Za-z0-9._][A-Za-z0-9._-]*(@[A-Za-z0-9._][A-Za-z0-9._-]*)?$ ]] || usage ;;
    --dry-run) dry_run=true ;;
    --allow-private) allow_private=true ;;
    -*) usage ;;
    *) [[ -z "$name" ]] || usage; name="$arg" ;;
  esac
done
[[ "$name" =~ ^[a-z0-9][a-z0-9-]*$ && -n "$target" ]] || usage

skills_hub_require_command git
skills_hub_require_command rsync
skills_hub_require_command node
$dry_run || skills_hub_require_command gh

if [[ "$target" == hub ]]; then
  repo="$ROOT_DIR"
  dest="projects/workflow/skills/common/$name"
else
  repo="$ROOT_DIR/external/skills-casa"
  dest="projects/casa/skills/common/$name"
fi
[[ -e "$repo/.git" ]] || skills_hub_die "No hay un clon git en $repo"
branch="feature/add-skill-$name"

while IFS= read -r source_dir; do
  [[ ! -e "$ROOT_DIR/$source_dir/$name" ]] || skills_hub_die "'$name' ya existe en el catálogo: $source_dir"
done < <(node "$ROOT_DIR/scripts/lib/catalog.mjs" all-skill-sources)

tmp="$(mktemp -d)"
stage="$tmp/skill"
worktree="$tmp/worktree"
branch_created=false
cleanup() {
  [[ ! -d "$worktree" ]] || git -C "$repo" worktree remove --force "$worktree" || true
  ! $branch_created || git -C "$repo" branch -q -D "$branch" || true
  rm -rf "$tmp"
}
trap cleanup EXIT

# 1. Traer la skill. Los enlaces se copian como enlaces para rechazarlos después.
copy=( rsync -rlpt --exclude=.git --exclude='.env*' --exclude=node_modules --exclude=__pycache__
  --exclude='*.pem' --exclude='*.key' --exclude=secrets )
if [[ -n "$from" ]]; then
  # El nombre y el host ya están validados: se pueden interpolar en la orden remota.
  path="$(ssh -o BatchMode=yes "$from" "for d in .claude .agents .copilot .codex; do if [ -f \"\$d/skills/$name/SKILL.md\" ]; then echo \"\$d/skills/$name\"; break; fi; done")"
  [[ -n "$path" ]] || skills_hub_die "No se encuentra la skill '$name' en $from"
  "${copy[@]}" -e 'ssh -o BatchMode=yes' "$from:$path/" "$stage/"
else
  path=""
  while IFS= read -r dir; do
    [[ -f "$dir/$name/SKILL.md" ]] || continue
    if [[ -z "$path" ]]; then
      path="$dir/$name"
    elif ! diff -rq "$path" "$dir/$name" >/dev/null 2>&1; then
      skills_hub_warn "$dir/$name es distinta; se usa $path"
    fi
  done < <(skills_hub_skill_dirs "$ROOT_DIR")
  [[ -n "$path" ]] || skills_hub_die "No se encuentra la skill '$name' en las apps de esta máquina"
  "${copy[@]}" "$path/" "$stage/"
fi

# 2. Comprobaciones de la skill.
[[ -z "$(find "$stage" -type l)" ]] || skills_hub_die "La skill contiene enlaces simbólicos: sustitúyelos por los archivos."
declared="$(sed -n 's/^name:[[:space:]]*//p' "$stage/SKILL.md" | head -n 1 | tr -d '"' | xargs)"
[[ "$declared" == "$name" ]] || skills_hub_die "El name de SKILL.md ('$declared') no coincide con la carpeta '$name'."
[[ "$(wc -l < "$stage/SKILL.md")" -lt 300 ]] || skills_hub_die "SKILL.md debe tener menos de 300 líneas: divídelo en references/."

if [[ "$target" == hub && "$allow_private" == false ]]; then
  octet='[0-9]{1,3}'
  private="[A-Za-z0-9-]\.casa([^A-Za-z0-9_-]|\$)"
  private+="|(^|[^0-9.])(10\.$octet|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.$octet\.$octet"
  private+="|/(home|Users)/[A-Za-z_][A-Za-z0-9_.-]*"
  private+="|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
  if matches="$(cd "$stage" && grep -rnaE "$private" .)"; then
    cut -c1-160 <<< "$matches" >&2
    skills_hub_die "Posibles datos privados en un repo público. Revisa las líneas; si son correctas, usa --allow-private."
  fi
fi

# 3. Preparar la rama en un worktree aparte.
git -C "$repo" fetch -q origin develop
if git -C "$repo" show-ref --verify -q "refs/heads/$branch" \
  || [[ -n "$(git -C "$repo" ls-remote --heads origin "refs/heads/$branch")" ]]; then
  skills_hub_die "Ya existe la rama $branch en $target."
fi
git -C "$repo" worktree add -q --detach "$worktree" origin/develop
[[ ! -e "$worktree/$dest" ]] || skills_hub_die "'$name' ya existe en el catálogo de origin/develop."
mkdir -p "$(dirname "$worktree/$dest")"
rsync -rlpt "$stage/" "$worktree/$dest/"

if [[ "$target" == hub ]]; then
  node - "$worktree/CHANGELOG.md" "$name" <<'JS'
const fs = require("node:fs");
const [file, name] = process.argv.slice(2);
const text = fs.readFileSync(file, "utf8");
const start = text.indexOf("## [Sin publicar]");
if (start < 0) throw new Error("CHANGELOG.md sin la sección 'Sin publicar'");
const next = text.indexOf("\n## [", start + 1);
const end = next < 0 ? text.length : next;
let section = text.slice(start, end).trimEnd();
const bullet = `- Skill \`${name}\`.`;
section = section.includes("### Añadido\n\n")
  ? section.replace("### Añadido\n\n", `### Añadido\n\n${bullet}\n`)
  : section.replace("## [Sin publicar]", `## [Sin publicar]\n\n### Añadido\n\n${bullet}`);
fs.writeFileSync(file, `${text.slice(0, start)}${section}\n${text.slice(end)}`);
JS
  for check in doctor-skills.sh security-scan-skills.sh; do
    bash "$worktree/scripts/$check" > "$tmp/check.log" 2>&1 \
      || { grep -vE '^\[skills-hub\]' "$tmp/check.log" | tail -n 30 >&2; skills_hub_die "$check ha fallado."; }
  done
fi

skills_hub_info "Skill '$name' desde ${from:+$from:}$path -> $target:$dest"
(cd "$stage" && find . -type f | sed 's|^\./|  |' | sort)

if $dry_run; then
  skills_hub_info "Comprobaciones superadas. [dry-run] No se crea commit ni PR."
  exit 0
fi

# 4. Commit, push y PR.
git -C "$worktree" switch -q -c "$branch"
branch_created=true
git -C "$worktree" add -A
git -C "$worktree" commit -q -m "feat(skills): add $name skill"
git -C "$worktree" push -q origin "$branch"
(cd "$worktree" && gh pr create --base develop --head "$branch" \
  --title "feat(skills): add $name skill" --body "Adds the \`$name\` skill.")
skills_hub_info "PR abierto a develop. No se ha mezclado."
