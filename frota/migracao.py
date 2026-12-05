"""Instalador com os dados: leva o sistema para outra máquina num único arquivo.

O sistema (na máquina atual) pega uma cópia do instalador e acrescenta, no fim do arquivo,
um pacote CRIPTOGRAFADO com os dados (banco + fotos). Na máquina nova, o instalador
instala o sistema normalmente e depois pede a senha para restaurar os dados.

Formato acrescentado ao fim do .exe (o instalador ignora o que vem depois dos seus próprios dados):
    [dados criptografados][cabeçalho JSON][tamanho do cabeçalho: 8 bytes][tamanho dos dados: 8 bytes][MARCA: 16 bytes]
Criptografia: AES-256-GCM, chave derivada da senha com scrypt (salt aleatório). Sem a senha, os dados não podem ser lidos.
"""
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import zipfile

MARCA = b"CMSEGFROTADADOS1"
RODAPE = struct.Struct("<QQ")
TAM_RODAPE = RODAPE.size + len(MARCA)
BLOCO = 1024 * 1024
KDF = {"n": 2 ** 15, "r": 8, "p": 1}


class SenhaIncorreta(Exception):
    pass


def _chaves(senha, salt, kdf):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    material = Scrypt(salt=salt, length=64, n=kdf["n"], r=kdf["r"], p=kdf["p"]).derive(senha.encode("utf-8"))
    return material[:32], hashlib.sha256(material[32:]).hexdigest()


def ler_info(exe):
    """Cabeçalho do pacote de dados no fim do .exe, ou None se for um instalador comum."""
    try:
        tamanho = os.path.getsize(exe)
        if tamanho < TAM_RODAPE:
            return None
        with open(exe, "rb") as f:
            f.seek(tamanho - TAM_RODAPE)
            fim = f.read(TAM_RODAPE)
            if fim[-len(MARCA):] != MARCA:
                return None
            tam_cab, tam_dados = RODAPE.unpack(fim[:RODAPE.size])
            inicio_cab = tamanho - TAM_RODAPE - tam_cab
            f.seek(inicio_cab)
            cab = json.loads(f.read(tam_cab).decode("utf-8"))
    except (OSError, ValueError):
        return None
    cab["_inicio"] = inicio_cab - tam_dados
    cab["_tamanho"] = tam_dados
    return cab


def tamanho_sem_pacote(exe):
    info = ler_info(exe)
    return info["_inicio"] if info else os.path.getsize(exe)


def remover_pacote(exe):
    """Deixa só o instalador (tira os dados acrescentados), se houver."""
    info = ler_info(exe)
    if info:
        with open(exe, "r+b") as f:
            f.truncate(info["_inicio"])
    return bool(info)


def contar(db_path):
    con = sqlite3.connect(db_path)
    try:
        q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
        return {"veiculos": q("SELECT COUNT(*) FROM veiculos"), "usuarios": q("SELECT COUNT(*) FROM usuarios"),
                "checklists": q("SELECT COUNT(*) FROM checklists"), "manutencoes": q("SELECT COUNT(*) FROM manutencoes"),
                "abastecimentos": q("SELECT COUNT(*) FROM abastecimentos")}
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def gerar(exe_base, saida, db_path, pasta_fotos, extras, senha, meta):
    """Cria `saida` = instalador + dados criptografados. extras: arquivos soltos da pasta de dados (ex.: secret.key)."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    tmp = tempfile.mkdtemp(prefix="cmseg_mig_")
    try:
        # 1) Cópia consistente do banco (mesmo com o sistema em uso)
        copia_db = os.path.join(tmp, "frota.db")
        src, dst = sqlite3.connect(db_path, timeout=30), sqlite3.connect(copia_db)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        meta = dict(meta, **contar(copia_db))
        # 2) Zip: banco + fotos (+ extras)
        caminho_zip = os.path.join(tmp, "dados.zip")
        fotos = 0
        with zipfile.ZipFile(caminho_zip, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            z.write(copia_db, "frota.db")
            for extra in extras:
                if os.path.isfile(extra):
                    z.write(extra, os.path.basename(extra))
            if os.path.isdir(pasta_fotos):
                for nome in sorted(os.listdir(pasta_fotos)):
                    p = os.path.join(pasta_fotos, nome)
                    if os.path.isfile(p):
                        z.write(p, "fotos/" + nome, compress_type=zipfile.ZIP_STORED)  # fotos já são comprimidas
                        fotos += 1
        meta["fotos"] = fotos
        # 3) Instalador + dados criptografados + cabeçalho
        salt, nonce = os.urandom(16), os.urandom(12)
        chave, verif = _chaves(senha, salt, KDF)
        enc = Cipher(algorithms.AES(chave), modes.GCM(nonce)).encryptor()
        parcial = saida + ".parcial"
        with open(parcial, "wb") as out:
            with open(exe_base, "rb") as f:
                restante = tamanho_sem_pacote(exe_base)
                while restante > 0:
                    bloco = f.read(min(BLOCO, restante))
                    if not bloco:
                        break
                    out.write(bloco)
                    restante -= len(bloco)
            tam_dados = 0
            with open(caminho_zip, "rb") as f:
                for bloco in iter(lambda: f.read(BLOCO), b""):
                    cifrado = enc.update(bloco)
                    out.write(cifrado)
                    tam_dados += len(cifrado)
            final = enc.finalize()
            out.write(final)
            tam_dados += len(final)
            cab = json.dumps({"versao_pacote": 1, "salt": salt.hex(), "nonce": nonce.hex(), "tag": enc.tag.hex(),
                              "verificador": verif, "kdf": KDF, "meta": meta}, ensure_ascii=False).encode("utf-8")
            out.write(cab)
            out.write(RODAPE.pack(len(cab), tam_dados))
            out.write(MARCA)
        os.replace(parcial, saida)
        return meta
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(saida + ".parcial"):
            try:
                os.remove(saida + ".parcial")
            except OSError:
                pass


def conferir_senha(info, senha):
    chave, verif = _chaves(senha, bytes.fromhex(info["salt"]), info["kdf"])
    if not hmac.compare_digest(verif, info["verificador"]):
        raise SenhaIncorreta()
    return chave


def extrair(exe, senha, destino):
    """Descriptografa e extrai os dados em `destino` (pasta nova). Confere a integridade antes de extrair."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    info = ler_info(exe)
    if not info:
        raise ValueError("Este instalador não contém dados.")
    chave = conferir_senha(info, senha)
    dec = Cipher(algorithms.AES(chave), modes.GCM(bytes.fromhex(info["nonce"]), bytes.fromhex(info["tag"]))).decryptor()
    tmp = tempfile.mkdtemp(prefix="cmseg_imp_")
    try:
        caminho_zip = os.path.join(tmp, "dados.zip")
        with open(exe, "rb") as f, open(caminho_zip, "wb") as out:
            f.seek(info["_inicio"])
            restante = info["_tamanho"]
            while restante > 0:
                bloco = f.read(min(BLOCO, restante))
                if not bloco:
                    raise ValueError("Arquivo incompleto (cópia interrompida?). Copie o instalador novamente.")
                out.write(dec.update(bloco))
                restante -= len(bloco)
            try:
                out.write(dec.finalize())
            except InvalidTag:
                raise ValueError("Os dados do instalador estão corrompidos. Copie o arquivo novamente.") from None
        os.makedirs(destino, exist_ok=True)
        base = os.path.realpath(destino)
        with zipfile.ZipFile(caminho_zip) as z:
            for item in z.infolist():
                alvo = os.path.realpath(os.path.join(destino, item.filename))
                if not alvo.startswith(base + os.sep):
                    raise ValueError(f"Item inválido no pacote: {item.filename}")
            z.extractall(destino)
        con = sqlite3.connect(os.path.join(destino, "frota.db"))
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("O banco de dados do pacote está danificado.")
        finally:
            con.close()
        return info["meta"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
