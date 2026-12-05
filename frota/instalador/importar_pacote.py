"""Usado pelo importar_dados.ps1 (instalador com os dados). A senha é lida da entrada padrão.

    python importar_pacote.py info     INSTALADOR
    python importar_pacote.py senha    INSTALADOR            (< senha)
    python importar_pacote.py importar INSTALADOR PASTA_SISTEMA (< senha)
    python importar_pacote.py limpar   INSTALADOR
"""
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import migracao  # noqa: E402


def ler_senha():
    return sys.stdin.buffer.read().decode("utf-8", "replace").lstrip("﻿").rstrip("\r\n")


def main(args):
    if len(args) < 2:
        print(__doc__)
        return 2
    cmd, exe = args[0], args[1]
    if cmd == "info":
        info = migracao.ler_info(exe)
        if not info:
            return 3
        print(json.dumps(info["meta"]))
        return 0
    if cmd == "limpar":
        migracao.remover_pacote(exe)
        return 0
    if cmd == "senha":
        info = migracao.ler_info(exe)
        if not info:
            return 3
        try:
            migracao.conferir_senha(info, ler_senha())
        except migracao.SenhaIncorreta:
            return 1
        return 0
    if cmd == "importar" and len(args) >= 3:
        sistema = args[2]
        dados = os.path.join(sistema, "dados")
        carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
        novo = os.path.join(sistema, f"dados-importando-{carimbo}")
        try:
            meta = migracao.extrair(exe, ler_senha(), novo)
        except migracao.SenhaIncorreta:
            print("Senha incorreta.")
            return 1
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(novo, ignore_errors=True)
            print(f"ERRO: {e}")
            return 4
        # O destino da cópia extra de backup era de outro computador: configurar de novo nesta máquina
        con = sqlite3.connect(os.path.join(novo, "frota.db"))
        with con:
            con.execute("DELETE FROM config WHERE chave IN ('backup_extra', 'backup_extra_ultimo', 'backup_extra_erro',"
                        " 'backup_extra_erro_em', 'backup_exportado_em', 'backup_exportado_para', 'backup_ultimo',"
                        " 'backup_ultimo_arquivo')")
        con.close()
        anterior = None
        if os.path.isdir(dados):
            c = migracao.contar(os.path.join(dados, "frota.db")) if os.path.exists(os.path.join(dados, "frota.db")) else {}
            vazio = bool(c) and not any(c.get(k) for k in ("veiculos", "checklists", "manutencoes", "abastecimentos")) and c.get("usuarios", 0) <= 1
            if vazio:  # instalação nova, ainda sem cadastros: não há o que guardar
                shutil.rmtree(dados, ignore_errors=True)
            else:  # nunca apaga dados existentes: guarda ao lado
                anterior = os.path.join(sistema, f"dados-anterior-{carimbo}")
                os.rename(dados, anterior)
        os.rename(novo, dados)
        os.makedirs(os.path.join(dados, "fotos"), exist_ok=True)
        print(json.dumps({"meta": meta, "anterior": anterior}))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
