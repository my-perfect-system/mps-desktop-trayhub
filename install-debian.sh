#!/usr/bin/env bash
# Debian package prerequisites for mps-trayhub: the PyQt6 runtime.
# Gated by MPS_TRAYHUB_ENABLE_PACKAGES (mirrors the odem.desktop.trayhub
# trayhub_enable_packages toggle).
set -euo pipefail

ENABLE_PACKAGES="${MPS_TRAYHUB_ENABLE_PACKAGES:-1}"
if [[ "${ENABLE_PACKAGES}" != 1 ]]; then
    echo "==> MPS_TRAYHUB_ENABLE_PACKAGES=${ENABLE_PACKAGES} — skipping distro packages"
    exit 0
fi

SUDO=""
[[ ${EUID} -eq 0 ]] || SUDO="sudo"

${SUDO} apt-get update
${SUDO} apt-get install -y python3-pyqt6