#!/usr/bin/env bash
set -euo pipefail

# GitFlow branch rules, shared by the pre-push hook and pr-branch-policy.yml.
# Usage: validate-branch.sh <branch> [base]. Without a base only the name is checked.

branch="${1:?usage: validate-branch.sh <branch> [base]}"
base="${2:-}"

if [[ "$branch" =~ ^feature/[a-z0-9._-]+$ ]]; then
  expected=develop
elif [[ "$branch" =~ ^release/v[0-9]+\.[0-9]+\.[0-9]+$ || "$branch" =~ ^hotfix/[a-z0-9._-]+$ ]]; then
  expected=main
else
  echo "Nombre de rama no permitido por GitFlow: $branch" >&2
  echo "Patrones permitidos: feature/*, release/vX.Y.Z, hotfix/*" >&2
  exit 1
fi

if [[ -n "$base" && "$base" != "$expected" ]]; then
  echo "$branch solo puede abrir PR contra $expected" >&2
  exit 1
fi
