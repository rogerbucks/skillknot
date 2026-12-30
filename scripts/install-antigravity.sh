#!/usr/bin/env bash
# Copies the skills into Antigravity's folder. The work is in install_antigravity.py.
set -euo pipefail
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install_antigravity.py" "$@"
