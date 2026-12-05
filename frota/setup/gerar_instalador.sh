#!/usr/bin/env bash
# Gera o instalador do Windows (requer: makensis e pip)
# Uso: ./gerar_instalador.sh            -> setup/build/CMSeg-Frota-Setup.exe   (edição CMSeg)
#      ./gerar_instalador.sh clientes   -> setup/build/Sistema-Frota-Setup.exe (edição para clientes, sem a marca CMSeg)
set -euo pipefail
cd "$(dirname "$0")"
VERSAO=$(grep -oP '^VERSAO = "\K[^"]+' ../app.py)
EDICAO="${1:-cmseg}"
case "$EDICAO" in
    cmseg)    OPCOES=();            SAIDA="CMSeg-Frota-Setup.exe" ;;
    clientes) OPCOES=(-DCLIENTES);  SAIDA="Sistema-Frota-Setup.exe" ;;
    *) echo "Edição desconhecida: $EDICAO (use cmseg ou clientes)"; exit 1 ;;
esac
rm -rf build/wheels "build/$SAIDA" && mkdir -p build/wheels
# Componentes para Windows 64 bits / Python 3.12 (instalados sem internet pelo instalador)
python3 -m pip download -q --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp \
    -d build/wheels -r ../requirements.txt colorama
makensis -V2 -DVERSAO="$VERSAO" ${OPCOES[@]+"${OPCOES[@]}"} cmseg-frota.nsi
echo "Gerado: setup/build/$SAIDA (versão $VERSAO)"
