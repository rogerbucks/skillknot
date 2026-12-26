#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${HOME}/.gemini/config/skills"

mkdir -p "${TARGET_DIR}"

for skill_dir in "${REPO_ROOT}"/plugins/*/skills/*; do
  [ -d "${skill_dir}" ] || continue
  skill_name="$(basename "${skill_dir}")"
  dest="${TARGET_DIR}/${skill_name}"
  mkdir -p "${dest}"
  cp "${skill_dir}/SKILL.md" "${dest}/SKILL.md"
  if [ -d "${skill_dir}/references" ]; then
    mkdir -p "${dest}/references"
    cp -R "${skill_dir}/references/." "${dest}/references/"
  fi
  echo "Installed: ${skill_name} -> ${dest}"
done

echo "Done. User-local overlay files (e.g. ~/.config/skillknot/* or custom reference files) were preserved."
