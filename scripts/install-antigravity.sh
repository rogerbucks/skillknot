#!/usr/bin/env bash
set -euo pipefail

force=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -f|--force)
      force=1
      ;;
    -h|--help)
      echo "Usage: $0 [--force]"
      echo "Copies each skill under plugins/*/skills/* into ~/.gemini/config/skills/."
      echo "Existing files are skipped unless --force is passed."
      exit 0
      ;;
    *)
      echo "Error: unknown option: $1" >&2
      echo "Usage: $0 [--force]" >&2
      exit 2
      ;;
  esac
  shift
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${HOME}/.gemini/config/skills"

mkdir -p "${TARGET_DIR}"

copy_file() {
  local src="$1"
  local dst="$2"
  mkdir -p "$(dirname "${dst}")"
  if [ -e "${dst}" ] && [ "${force}" -eq 0 ]; then
    echo "Skipped existing: ${dst} (pass --force to overwrite)"
    return 0
  fi
  cp "${src}" "${dst}"
}

for skill_dir in "${REPO_ROOT}"/plugins/*/skills/*; do
  [ -d "${skill_dir}" ] || continue
  [ -f "${skill_dir}/SKILL.md" ] || continue
  skill_name="$(basename "${skill_dir}")"
  dest="${TARGET_DIR}/${skill_name}"
  mkdir -p "${dest}"
  copy_file "${skill_dir}/SKILL.md" "${dest}/SKILL.md"
  if [ -d "${skill_dir}/references" ]; then
    while IFS= read -r -d '' ref_file; do
      rel="${ref_file#"${skill_dir}/references/"}"
      copy_file "${ref_file}" "${dest}/references/${rel}"
    done < <(find "${skill_dir}/references" -type d -name '__pycache__' -prune -o -type f ! -name '*.pyc' -print0 | sort -z)
  fi
  if [ -d "${skill_dir}/scripts" ]; then
    while IFS= read -r -d '' script_file; do
      rel="${script_file#"${skill_dir}/scripts/"}"
      copy_file "${script_file}" "${dest}/scripts/${rel}"
    done < <(find "${skill_dir}/scripts" -type d -name '__pycache__' -prune -o -type f ! -name '*.pyc' -print0 | sort -z)
  fi
  echo "Processed: ${skill_name} -> ${dest}"
done

echo "Done. Existing files were left untouched unless --force was passed; nothing outside ~/.gemini/config/skills was modified."
