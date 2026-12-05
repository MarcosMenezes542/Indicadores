"""
Preserva os dados já registrados ao instalar/atualizar o CMSeg Frota.

Procura bancos de dados do sistema (dados/frota.db) já existentes neste computador — da instalação
atual, de instalações anteriores ou de pastas extraídas do ZIP (Downloads, Área de Trabalho...) —
e garante que a instalação use o MAIS RECENTE. Antes de qualquer troca, faz backup do banco atual.

Uso: python migrar_dados.py [--buscar PASTA ...]
"""
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PULAR = {"appdata", "node_modules", ".git", ".venv", "venv", "__pycache__", "windows", "program files",
         "program files (x86)", "programdata", "$recycle.bin", "backups", "fotos", "wheels"}
LIMITE_SEG = 90


def ler_configuracao():
    cfg = {}
    caminho = os.path.join(BASE, "configuracao.txt")
    if os.path.exists(caminho):
        with open(caminho, encoding="utf-8-sig", errors="replace") as f:
            for linha in f:
                linha = linha.strip()
                if linha and not linha.startswith("#") and "=" in linha:
                    k, v = linha.split("=", 1)
                    if v.strip():
                        cfg[k.strip()] = v.strip()
    return cfg


def norm(p):
    return os.path.normcase(os.path.realpath(p))


def ultima_alteracao(db):
    t = os.path.getmtime(db)
    for extra in ("-wal", "-shm"):
        if os.path.exists(db + extra):
            t = max(t, os.path.getmtime(db + extra))
    return t


def resumo(db):
    """Contagens do banco, ou None se não for um banco do CMSeg Frota."""
    try:
        con = sqlite3.connect(db, timeout=10)
        try:
            r = {}
            for t in ("veiculos", "checklists", "manutencoes", "usuarios"):
                r[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            # Data do último registro feito no sistema (o que realmente indica onde a equipe está lançando)
            r["ultimo_registro"] = con.execute(
                "SELECT MAX(d) FROM (SELECT MAX(data_hora) AS d FROM checklists"
                " UNION ALL SELECT MAX(COALESCE(data_conclusao, data_abertura)) FROM manutencoes"
                " UNION ALL SELECT MAX(data_abertura) FROM manutencoes"
                " UNION ALL SELECT MAX(criado_em) FROM veiculos"
                " UNION ALL SELECT MAX(criado_em) FROM usuarios)").fetchone()[0] or ""
            return r
        finally:
            con.close()
    except sqlite3.Error:
        return None


def raizes_de_busca(extras):
    raizes = list(extras)
    if os.name == "nt":
        drive = os.environ.get("SystemDrive", "C:") + "\\"
        raizes += [os.path.join(drive, "CMSegFrota"), os.path.join(drive, "Frota"), os.path.join(drive, "CMSeg")]
        users = os.path.join(drive, "Users")
        if os.path.isdir(users):
            for u in os.listdir(users):
                if u.lower() not in ("public", "default", "default user", "all users"):
                    raizes.append(os.path.join(users, u))
    return [r for r in raizes if os.path.isdir(r)]


def procurar(raizes, profundidade=6):
    achados, inicio = set(), time.time()
    for raiz in raizes:
        base_nivel = raiz.rstrip("\\/").count(os.sep)
        for atual, pastas, arquivos in os.walk(raiz, onerror=lambda e: None):
            if time.time() - inicio > LIMITE_SEG:
                print("  (busca interrompida por tempo)")
                return achados
            if atual.count(os.sep) - base_nivel >= profundidade:
                pastas[:] = []
            pastas[:] = [p for p in pastas if p.lower() not in PULAR and not p.startswith(".")]
            if "frota.db" in arquivos and os.path.basename(atual).lower() == "dados":
                achados.add(norm(os.path.join(atual, "frota.db")))
    return achados


def main():
    extras = []
    args = sys.argv[1:]
    while args:
        a = args.pop(0)
        if a == "--buscar" and args:
            extras.append(args.pop(0))

    cfg = ler_configuracao()
    destino_dir = cfg.get("FROTA_DADOS") or os.path.join(BASE, "dados")
    destino = os.path.join(destino_dir, "frota.db")
    os.makedirs(destino_dir, exist_ok=True)

    print("Procurando dados ja registrados neste computador...")
    candidatos = procurar(raizes_de_busca(extras + [destino_dir]))
    if os.path.exists(destino):
        candidatos.add(norm(destino))

    validos = []
    for c in sorted(candidatos):
        r = resumo(c)
        if r is None:
            continue
        validos.append(((r["ultimo_registro"][:16], ultima_alteracao(c)), c, r))
        print(f"  Encontrado: {c}")
        print(f"     {r['veiculos']} veiculo(s), {r['checklists']} check list(s), {r['manutencoes']} manutencao(oes),"
              f" {r['usuarios']} usuario(s) - ultimo registro {r['ultimo_registro'][:16] or '-'}")

    if not validos:
        print("Nenhum dado anterior encontrado: o sistema comecara vazio (usuario admin / senha admin123).")
        return 0

    validos.sort(key=lambda v: (v[0], v[1] == norm(destino)), reverse=True)
    _, escolhido, r = validos[0]
    if escolhido == norm(destino):
        print(f"Dados mantidos: {destino}")
        return 0

    print(f"Os dados mais recentes estao em: {escolhido}")
    if os.path.exists(destino):
        pasta_bkp = os.path.join(destino_dir, "backups")
        os.makedirs(pasta_bkp, exist_ok=True)
        bkp = os.path.join(pasta_bkp, f"antes_da_atualizacao_{datetime.now():%Y%m%d_%H%M%S}.db")
        _copiar_banco(destino, bkp)
        print(f"  Backup do banco anterior da instalacao: {bkp}")

    _copiar_banco(escolhido, destino)
    origem_dir = os.path.dirname(escolhido)
    copiadas = 0
    fotos_origem, fotos_destino = os.path.join(origem_dir, "fotos"), os.path.join(destino_dir, "fotos")
    if os.path.isdir(fotos_origem):
        os.makedirs(fotos_destino, exist_ok=True)
        for f in os.listdir(fotos_origem):
            alvo = os.path.join(fotos_destino, f)
            if not os.path.exists(alvo):
                shutil.copy2(os.path.join(fotos_origem, f), alvo)
                copiadas += 1
    chave = os.path.join(origem_dir, "secret.key")
    if os.path.exists(chave):
        shutil.copy2(chave, os.path.join(destino_dir, "secret.key"))
    novo = resumo(destino)
    print(f"Dados trazidos para {destino}: {novo['veiculos']} veiculo(s), {novo['checklists']} check list(s), "
          f"{novo['manutencoes']} manutencao(oes), {novo['usuarios']} usuario(s), {copiadas} foto(s).")
    print(f"A pasta antiga NAO foi apagada: {origem_dir}")
    return 0


def _copiar_banco(origem, destino):
    """Cópia consistente (inclui o que estiver no arquivo -wal)."""
    src = sqlite3.connect(origem, timeout=30)
    dst = sqlite3.connect(destino + ".novo")
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for extra in ("-wal", "-shm"):
        if os.path.exists(destino + extra):
            os.remove(destino + extra)
    os.replace(destino + ".novo", destino)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print(f"ERRO na verificacao dos dados: {e}")
        sys.exit(2)
