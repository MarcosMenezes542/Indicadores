#!/usr/bin/env bash
# Gera setup/build/CMSeg-Frota-Setup.exe (requer: makensis e pip)
# Uso: ./gerar_instalador.sh
set -euo pipefail
cd "$(dirname "$0")"
VERSAO=$(grep -oP '^VERSAO = "\K[^"]+' ../app.py)
rm -rf build && mkdir -p build/wheels
# Componentes para Windows 64 bits / Python 3.12 (instalados sem internet pelo instalador)
python3 -m pip download -q --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp \
    -d build/wheels -r ../requirements.txt colorama
makensis -V2 -DVERSAO="$VERSAO" cmseg-frota.nsi
echo "Gerado: setup/build/CMSeg-Frota-Setup.exe (versão $VERSAO)"
