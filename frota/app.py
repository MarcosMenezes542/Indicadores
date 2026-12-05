"""
Sistema de Gestão de Frotas
- Check list de viaturas (VTR) pelo celular
- Controle de KM rodado
- Manutenções preventivas e corretivas com alertas (pop-up)

Banco de dados: SQLite (arquivo local em ./dados/frota.db)
"""
import csv
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sqlite3
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, make_response, redirect, render_template,
                   request, send_file, send_from_directory, session, url_for)
from markupsafe import Markup
from flask.sessions import SecureCookieSessionInterface
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

VERSAO = "2.3.0"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _ler_configuracao_local():
    """Lê configuracao.txt (ao lado do app.py): linhas CHAVE=valor, ex.: FROTA_BACKUP=D:\\Backups\\Frota"""
    caminho = os.path.join(BASE_DIR, "configuracao.txt")
    if os.path.exists(caminho):
        with open(caminho, encoding="utf-8-sig") as f:
            for linha in f:
                linha = linha.strip()
                if linha and not linha.startswith("#") and "=" in linha:
                    k, v = linha.split("=", 1)
                    if v.strip():
                        os.environ.setdefault(k.strip(), v.strip())


_ler_configuracao_local()


def _ler_edicao():
    """Edição do sistema: "cmseg" (instalação da CMSeg) ou "clientes" (marca de cada cliente, com assistente inicial).
    Definida pelo instalador no arquivo edicao.txt (ao lado do app.py) ou pela variável FROTA_EDICAO."""
    e = os.environ.get("FROTA_EDICAO", "")
    caminho = os.path.join(BASE_DIR, "edicao.txt")
    if not e and os.path.exists(caminho):
        with open(caminho, encoding="utf-8-sig") as f:
            e = f.read().strip()
    return "clientes" if e.lower() == "clientes" else "cmseg"


EDICAO = _ler_edicao()
CLIENTES = EDICAO == "clientes"
PRODUTO = "Sistema de Frota" if CLIENTES else "CMSeg Frota"
PREFIXO_ARQ = "Sistema-Frota" if CLIENTES else "CMSeg-Frota"   # nomes de arquivos/pastas gerados
PORTA_PADRAO = "5001" if CLIENTES else "5000"
FUNNEL_PORTA = 8443 if CLIENTES else 443                        # porta do link HTTPS dos celulares
DATA_DIR = os.environ.get("FROTA_DADOS", os.path.join(BASE_DIR, "dados"))
DB_PATH = os.path.join(DATA_DIR, "frota.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "fotos")
# Os backups podem ir para outro disco do servidor (ex.: D:\\Backups\\Frota ou HD externo) via FROTA_BACKUP
BACKUP_DIR = os.environ.get("FROTA_BACKUP", os.path.join(DATA_DIR, "backups"))
for d in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR):
    os.makedirs(d, exist_ok=True)


def _secret_key():
    path = os.path.join(DATA_DIR, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app = Flask(__name__)
app.config.update(
    SECRET_KEY=_secret_key(),
    MAX_CONTENT_LENGTH=40 * 1024 * 1024,  # até 40 MB por envio (fotos)
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

# Acesso pela internet: o sistema fica atrás de um túnel HTTPS (Cloudflare Tunnel ou
# Tailscale Funnel). O ProxyFix faz o Flask enxergar o protocolo (https) e o IP real.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


class SessaoSegura(SecureCookieSessionInterface):
    """Cookie 'Secure' quando o acesso vem por HTTPS (internet); continua funcionando por HTTP na rede local."""
    def get_cookie_secure(self, app_):
        try:
            return request.is_secure
        except RuntimeError:
            return False


app.session_interface = SessaoSegura()

SENHA_MIN = 8
# Proteção contra tentativas de adivinhar senha: 5 erros = bloqueio de 15 minutos
MAX_TENTATIVAS, BLOQUEIO_SEG = 5, 15 * 60
_tentativas = {}
_tent_lock = threading.Lock()


def ip_cliente():
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or "?"


def _chaves_login(login_):
    return ("ip:" + ip_cliente(), "login:" + login_.lower())


def login_bloqueado(login_):
    agora_ = time.time()
    with _tent_lock:
        for k in _chaves_login(login_):
            falhas, ate = _tentativas.get(k, (0, 0))
            if ate > agora_:
                return int((ate - agora_) // 60) + 1
    return 0


def registrar_falha(login_):
    with _tent_lock:
        for k in _chaves_login(login_):
            falhas, _ = _tentativas.get(k, (0, 0))
            falhas += 1
            _tentativas[k] = (0, time.time() + BLOQUEIO_SEG) if falhas >= MAX_TENTATIVAS else (falhas, 0)


def limpar_falhas(login_):
    with _tent_lock:
        for k in _chaves_login(login_):
            _tentativas.pop(k, None)

STATUS_VEICULO = ["Ativo", "Em manutenção", "Inativo"]
STATUS_MANUT = ["Aberta", "Em andamento", "Concluída", "Cancelada"]
COMBUSTIVEL = ["Reserva", "1/4", "1/2", "3/4", "Cheio"]
TIPOS_COMBUSTIVEL_PADRAO = "Gasolina\nEtanol\nDiesel S10\nDiesel\nGNV"
TIPOS_CORRETIVA_PADRAO = ["Troca de pneu", "Reparo de freios", "Suspensão", "Sistema elétrico", "Bateria",
                          "Funilaria e pintura", "Vidros", "Ar-condicionado", "Giroflex / sirene", "Guincho / socorro"]
TIPOS_FORNECEDOR = ["Oficina", "Posto de combustível", "Autopeças", "Borracharia", "Concessionária", "Outro"]

# Perfis de acesso. O perfil "admin" (Administrador) sempre pode tudo. Os demais perfis — inclusive os criados pelo
# administrador em Cadastros → Perfis de acesso — têm exatamente as permissões marcadas abaixo.
PERMISSOES = [
    # (chave, nome, descrição, grupo)
    ("checklist", "Fazer check list da VTR", "Check list de saída/retorno com fotos e GPS.", "Operação"),
    ("abastecer", "Registrar abastecimentos", "Lançar abastecimentos (litros, valor, KM).", "Operação"),
    ("solicitar_manutencao", "Solicitar manutenção", "Pedir manutenção de uma VTR (placa, KM, tipo e motivo).",
     "Operação"),
    ("computador", "Acessar pelo computador ou tablet", "Se desmarcado, o perfil só entra pelo celular.", "Operação"),
    ("ver_equipe", "Ver registros de toda a equipe",
     "Painel da frota e check lists de todos. Sem isso, a pessoa vê apenas os próprios registros.", "Gestão"),
    ("alertas", "Receber alertas de manutenção", "Pop-up de preventivas vencidas/próximas e corretivas pendentes.",
     "Gestão"),
    ("relatorios", "Relatório de KM rodado", "Relatório por período e exportação para Excel.", "Gestão"),
    ("valores", "Ver valores (R$), gráficos e painel de gestão",
     "Custos de manutenção, lista de abastecimentos, painel de gestão e exportações com valores.", "Gestão"),
    ("responsavel", "Pode ser responsável por veículos",
     "Aparece como opção de supervisor responsável e nos gastos por responsável.", "Gestão"),
    ("veiculos", "Consultar veículos", "Lista de veículos, situação e planos preventivos.", "Frota"),
    ("veiculos_editar", "Cadastrar e editar veículos", "Inclui os planos de manutenção preventiva.", "Frota"),
    ("manutencoes", "Abrir e atualizar manutenções", "Preventivas e corretivas.", "Frota"),
    ("imprimir", "Imprimir", "Botão Imprimir em check lists, relatórios e painel. Sem isso, a impressão fica bloqueada.",
     "Gestão"),
]
PERMISSOES_CHAVES = [p[0] for p in PERMISSOES]
PERFIS_SISTEMA = {
    "admin": ("Administrador", "Acesso completo, inclusive cadastros, configurações e backup."),
    "supervisor": ("Supervisor", "Acompanha a equipe, os veículos e as manutenções."),
    "vigilante": ("Vigilante", "Faz check lists e abastecimentos pelo celular."),
}
PERMISSOES_PADRAO = {
    "supervisor": {"checklist": "1", "abastecer": "1", "solicitar_manutencao": "1", "computador": "0", "ver_equipe": "1", "alertas": "1",
                   "veiculos": "1", "veiculos_editar": "0", "manutencoes": "1", "relatorios": "1", "valores": "0",
                   "responsavel": "1"},
    "vigilante": {"checklist": "1", "abastecer": "1", "computador": "0", "solicitar_manutencao": "1"},
}
STATUS_GPS = {
    "ok": "Localização registrada", "negado": "Usuário não permitiu a localização",
    "indisponivel": "GPS indisponível", "sem_https": "Acesso sem HTTPS (rede local)", "tempo": "GPS não respondeu a tempo",
}
FOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic"}

ITENS_CHECKLIST_PADRAO = """Pneus (calibragem e desgaste)
Estepe, macaco e chave de roda
Nível do óleo do motor
Nível da água / arrefecimento
Fluido de freio
Freios e freio de mão
Faróis, lanternas e setas
Luz de freio e ré
Giroflex / sirene
Rádio comunicador
Buzina
Limpador e lavador de para-brisa
Retrovisores
Cintos de segurança
Extintor (validade)
Triângulo
Documentação do veículo (CRLV)
Lataria (amassados / riscos)
Vidros e para-brisa
Limpeza interna
Luzes de alerta no painel"""

PLANOS_PADRAO = [
    # (serviço, intervalo_km, intervalo_dias)
    ("Troca de óleo do motor", 10000, 180),
    ("Filtro de óleo", 10000, 180),
    ("Filtro de ar", 20000, 365),
    ("Filtro de combustível", 20000, 365),
    ("Alinhamento e balanceamento", 10000, None),
    ("Rodízio de pneus", 10000, None),
    ("Revisão do sistema de freios", 20000, 365),
    ("Correia dentada", 50000, None),
    ("Fluido de arrefecimento", 40000, 730),
    ("Revisão geral", 30000, 365),
]

CONFIG_PADRAO = {
    "empresa": "" if CLIENTES else "CMSeg",
    "antecedencia_km": "300",
    "antecedencia_dias": "15",
    "itens_checklist": ITENS_CHECKLIST_PADRAO,
    "gps_obrigatorio": "0",
    "somente_celular": "1",
    "mapa_externo": "0",  # 0 = nenhuma coordenada é enviada a serviços de mapa externos
    "tipos_combustivel": TIPOS_COMBUSTIVEL_PADRAO,
    "link_celular": "",  # vazio = detectar automaticamente (Tailscale Funnel)
    **{f"perm_{pf}_{k}": d[k] for pf, d in PERMISSOES_PADRAO.items() for k in ("abastecer", "computador", "valores")
       if k in d},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    login TEXT NOT NULL UNIQUE COLLATE NOCASE,
    senha_hash TEXT NOT NULL,
    perfil TEXT NOT NULL DEFAULT 'vigilante',
    ativo INTEGER NOT NULL DEFAULT 1,
    trocar_senha INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS veiculos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prefixo TEXT NOT NULL,
    placa TEXT NOT NULL UNIQUE COLLATE NOCASE,
    marca TEXT, modelo TEXT, ano TEXT, cor TEXT,
    km_atual INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Ativo',
    observacoes TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS planos_preventivos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veiculo_id INTEGER NOT NULL REFERENCES veiculos(id) ON DELETE CASCADE,
    servico TEXT NOT NULL,
    intervalo_km INTEGER,
    intervalo_dias INTEGER,
    ultima_km INTEGER,
    ultima_data TEXT,
    ativo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS checklists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veiculo_id INTEGER NOT NULL REFERENCES veiculos(id),
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    data_hora TEXT NOT NULL,
    tipo TEXT NOT NULL,
    km INTEGER NOT NULL,
    combustivel TEXT,
    observacoes TEXT,
    qtd_problemas INTEGER NOT NULL DEFAULT 0,
    gps_lat REAL, gps_lng REAL, gps_precisao REAL, gps_status TEXT
);
CREATE TABLE IF NOT EXISTS checklist_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checklist_id INTEGER NOT NULL REFERENCES checklists(id) ON DELETE CASCADE,
    item TEXT NOT NULL,
    status TEXT NOT NULL,
    observacao TEXT
);
CREATE TABLE IF NOT EXISTS checklist_fotos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checklist_id INTEGER NOT NULL REFERENCES checklists(id) ON DELETE CASCADE,
    arquivo TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS manutencoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veiculo_id INTEGER NOT NULL REFERENCES veiculos(id),
    tipo TEXT NOT NULL,
    descricao TEXT NOT NULL,
    data_abertura TEXT NOT NULL,
    data_conclusao TEXT,
    km INTEGER,
    oficina TEXT,
    custo REAL,
    status TEXT NOT NULL DEFAULT 'Aberta',
    checklist_id INTEGER REFERENCES checklists(id),
    usuario_id INTEGER REFERENCES usuarios(id),
    observacoes TEXT
);
CREATE TABLE IF NOT EXISTS manutencao_planos (
    manutencao_id INTEGER NOT NULL REFERENCES manutencoes(id) ON DELETE CASCADE,
    plano_id INTEGER NOT NULL REFERENCES planos_preventivos(id) ON DELETE CASCADE,
    PRIMARY KEY (manutencao_id, plano_id)
);
CREATE TABLE IF NOT EXISTS config (
    chave TEXT PRIMARY KEY,
    valor TEXT
);
CREATE TABLE IF NOT EXISTS abastecimentos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veiculo_id INTEGER NOT NULL REFERENCES veiculos(id),
    usuario_id INTEGER REFERENCES usuarios(id),
    supervisor_id INTEGER REFERENCES usuarios(id),
    data TEXT NOT NULL,
    km INTEGER,
    litros REAL NOT NULL,
    valor_total REAL NOT NULL,
    preco_litro REAL,
    combustivel TEXT,
    posto TEXT,
    tanque_cheio INTEGER NOT NULL DEFAULT 1,
    observacoes TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tipos_manutencao (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
    categoria TEXT NOT NULL DEFAULT 'Preventiva',
    intervalo_km INTEGER,
    intervalo_dias INTEGER,
    padrao_novos INTEGER NOT NULL DEFAULT 1,
    ativo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS perfis (
    chave TEXT PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
    descricao TEXT,
    sistema INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS perfil_permissoes (
    perfil TEXT NOT NULL REFERENCES perfis(chave) ON DELETE CASCADE,
    permissao TEXT NOT NULL,
    PRIMARY KEY (perfil, permissao)
);
CREATE TABLE IF NOT EXISTS solicitacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    veiculo_id INTEGER NOT NULL REFERENCES veiculos(id) ON DELETE CASCADE,
    usuario_id INTEGER REFERENCES usuarios(id),
    data_hora TEXT NOT NULL,
    km INTEGER NOT NULL,
    tipo_servico TEXT NOT NULL,
    motivo TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pendente',
    resposta TEXT,
    manutencao_id INTEGER REFERENCES manutencoes(id) ON DELETE SET NULL,
    respondido_por INTEGER REFERENCES usuarios(id),
    respondido_em TEXT
);
CREATE TABLE IF NOT EXISTS fornecedores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'Oficina',
    cnpj TEXT, telefone TEXT, contato TEXT, endereco TEXT, observacoes TEXT,
    ativo INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_abast_veic ON abastecimentos(veiculo_id, data);
CREATE INDEX IF NOT EXISTS ix_check_veic ON checklists(veiculo_id, data_hora);
CREATE INDEX IF NOT EXISTS ix_manut_veic ON manutencoes(veiculo_id, status);
"""


# --------------------------------------------------------------------------- #
# Banco de dados
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(SCHEMA)
    # Atualização de bancos criados antes da versão com GPS
    cols = {r[1] for r in db.execute("PRAGMA table_info(checklists)")}
    for col, tipo in (("gps_lat", "REAL"), ("gps_lng", "REAL"), ("gps_precisao", "REAL"), ("gps_status", "TEXT")):
        if col not in cols:
            db.execute(f"ALTER TABLE checklists ADD COLUMN {col} {tipo}")
    # Versão 1.2: supervisor responsável pelo veículo e pela manutenção
    for tabela in ("veiculos", "manutencoes"):
        if "supervisor_id" not in {r[1] for r in db.execute(f"PRAGMA table_info({tabela})")}:
            db.execute(f"ALTER TABLE {tabela} ADD COLUMN supervisor_id INTEGER REFERENCES usuarios(id)")
    # Versão 1.3: dados extras de usuários e manutenção, cadastros
    cols_u = {r[1] for r in db.execute("PRAGMA table_info(usuarios)")}
    for col in ("matricula", "telefone"):
        if col not in cols_u:
            db.execute(f"ALTER TABLE usuarios ADD COLUMN {col} TEXT")
    if "preco_litro" not in {r[1] for r in db.execute("PRAGMA table_info(abastecimentos)")}:
        db.execute("ALTER TABLE abastecimentos ADD COLUMN preco_litro REAL")
    if "tipo_servico" not in {r[1] for r in db.execute("PRAGMA table_info(manutencoes)")}:
        db.execute("ALTER TABLE manutencoes ADD COLUMN tipo_servico TEXT")
    if not db.execute("SELECT 1 FROM tipos_manutencao LIMIT 1").fetchone():
        for nome, ikm, idias in PLANOS_PADRAO:
            db.execute("INSERT INTO tipos_manutencao (nome, categoria, intervalo_km, intervalo_dias) VALUES (?,?,?,?)",
                       (nome, "Preventiva", ikm, idias))
        for nome in TIPOS_CORRETIVA_PADRAO:
            db.execute("INSERT OR IGNORE INTO tipos_manutencao (nome, categoria, padrao_novos) VALUES (?, 'Corretiva', 0)",
                       (nome,))
    existentes = {r[0] for r in db.execute("SELECT chave FROM config")}
    if "perm_supervisor_computador" not in existentes and "somente_celular" in existentes:
        # quem já tinha liberado o computador para todos continua liberado
        livre = db.execute("SELECT valor FROM config WHERE chave='somente_celular'").fetchone()[0] != "1"
        for pf in ("supervisor", "vigilante"):
            db.execute("INSERT OR IGNORE INTO config (chave, valor) VALUES (?, ?)",
                       (f"perm_{pf}_computador", "1" if livre else "0"))
    for k, v in CONFIG_PADRAO.items():
        db.execute("INSERT OR IGNORE INTO config (chave, valor) VALUES (?, ?)", (k, v))
    if not CLIENTES:
        db.execute("UPDATE config SET valor = 'CMSeg' WHERE chave = 'empresa' AND valor = 'Minha Empresa'")
    # Versão 1.4: perfis cadastráveis. Cria os perfis do sistema mantendo as permissões já configuradas.
    if not db.execute("SELECT 1 FROM perfis LIMIT 1").fetchone():
        conf = {r[0]: r[1] for r in db.execute("SELECT chave, valor FROM config WHERE chave LIKE 'perm_%'")}
        for chave, (nome, desc) in PERFIS_SISTEMA.items():
            db.execute("INSERT INTO perfis (chave, nome, descricao, sistema) VALUES (?,?,?,1)", (chave, nome, desc))
            for perm, padrao in PERMISSOES_PADRAO.get(chave, {}).items():
                if conf.get(f"perm_{chave}_{perm}", padrao) == "1":
                    db.execute("INSERT INTO perfil_permissoes (perfil, permissao) VALUES (?,?)", (chave, perm))
    # Versão 2.1: alerta com 300 km de antecedência (se ainda estiver no padrão antigo de 1000 km)
    if not db.execute("SELECT 1 FROM config WHERE chave = 'mig_antecedencia_300'").fetchone():
        db.execute("UPDATE config SET valor = '300' WHERE chave = 'antecedencia_km' AND valor = '1000'")
        db.execute("INSERT INTO config (chave, valor) VALUES ('mig_antecedencia_300', '1')")
    if not db.execute("SELECT 1 FROM config WHERE chave = 'mig_solicitar_manutencao'").fetchone():
        for pf in ("vigilante", "supervisor"):
            if db.execute("SELECT 1 FROM perfis WHERE chave = ?", (pf,)).fetchone() and not db.execute(
                    "SELECT 1 FROM perfil_permissoes WHERE perfil = ? AND permissao = 'solicitar_manutencao'", (pf,)).fetchone():
                db.execute("INSERT INTO perfil_permissoes (perfil, permissao) VALUES (?, 'solicitar_manutencao')", (pf,))
        db.execute("INSERT INTO config (chave, valor) VALUES ('mig_solicitar_manutencao', '1')")
    if not db.execute("SELECT 1 FROM usuarios LIMIT 1").fetchone():
        db.execute(
            "INSERT INTO usuarios (nome, login, senha_hash, perfil, trocar_senha) VALUES (?,?,?,?,1)",
            ("Administrador", "admin", generate_password_hash("admin123"), "admin"),
        )
    db.commit()
    db.close()


def cfg(chave):
    row = get_db().execute("SELECT valor FROM config WHERE chave = ?", (chave,)).fetchone()
    return row["valor"] if row else CONFIG_PADRAO.get(chave, "")


def tipos_combustivel():
    return [t.strip() for t in (cfg("tipos_combustivel") or TIPOS_COMBUSTIVEL_PADRAO).splitlines() if t.strip()]


def perfis_dict():
    """{chave: nome} de todos os perfis, na ordem: sistema primeiro, depois os criados pelo administrador."""
    if "_perfis" not in g:
        g._perfis = {r["chave"]: r["nome"] for r in get_db().execute(
            "SELECT chave, nome FROM perfis ORDER BY sistema DESC, chave = 'vigilante', chave = 'supervisor', nome")}
    return g._perfis


def permissoes_do_perfil(perfil):
    if "_perms" not in g:
        g._perms = {}
        for r in get_db().execute("SELECT perfil, permissao FROM perfil_permissoes"):
            g._perms.setdefault(r[0], set()).add(r[1])
    return g._perms.get(perfil, set())


def pode(perm, user=None):
    """Permissão do perfil do usuário (Cadastros → Perfis de acesso). Administrador sempre pode tudo."""
    u = user if user is not None else g.get("user")
    if not u:
        return False
    if u["perfil"] == "admin":
        return True
    return perm in permissoes_do_perfil(u["perfil"])


def perfis_com(perm):
    """Chaves dos perfis que têm a permissão (o administrador sempre incluso)."""
    return ["admin"] + [r[0] for r in get_db().execute(
        "SELECT perfil FROM perfil_permissoes WHERE permissao = ? AND perfil != 'admin'", (perm,))]


def requer(perm):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not pode(perm):
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def cfg_int(chave, padrao=0):
    try:
        return int(cfg(chave))
    except (TypeError, ValueError):
        return padrao


def agora():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def hoje():
    return date.today().isoformat()


def to_int(v, padrao=None):
    try:
        return int(str(v).replace(".", "").replace(" ", "").strip())
    except (TypeError, ValueError):
        return padrao


def to_float(v, padrao=None):
    if v is None or str(v).strip() == "":
        return padrao
    s = str(v).strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return padrao


def ler_gps(f):
    """Lê a localização enviada pelo celular. Retorna (lat, lng, precisão_m, status)."""
    lat, lng, prec = to_float(f.get("gps_lat")), to_float(f.get("gps_lng")), to_float(f.get("gps_precisao"))
    if lat is not None and lng is not None and -90 <= lat <= 90 and -180 <= lng <= 180 and (lat, lng) != (0, 0):
        return round(lat, 6), round(lng, 6), round(prec, 1) if prec is not None else None, "ok"
    status = f.get("gps_status", "")
    return None, None, None, status if status in ("negado", "indisponivel", "sem_https", "tempo") else "indisponivel"


def link_mapa(lat, lng):
    return f"https://www.google.com/maps?q={lat},{lng}" if lat is not None and lng is not None else ""


def lista_supervisores(db, incluir_id=None):
    """Usuários que podem ser responsáveis por veículos (supervisores e administradores ativos)."""
    ps = perfis_com("responsavel")
    return db.execute(f"SELECT id, nome, perfil FROM usuarios WHERE (perfil IN ({','.join('?' * len(ps))}) AND ativo = 1)"
                      " OR id = ? ORDER BY perfil = 'admin', nome", (*ps, incluir_id or 0)).fetchall()


def supervisor_valido(db, sid):
    sid = to_int(sid)
    ps = perfis_com("responsavel")
    if sid and db.execute(f"SELECT 1 FROM usuarios WHERE id = ? AND perfil IN ({','.join('?' * len(ps))})",
                          (sid, *ps)).fetchone():
        return sid
    return None


def atualizar_km(db, veiculo_id, km):
    db.execute("UPDATE veiculos SET km_atual = ? WHERE id = ? AND km_atual < ?", (km, veiculo_id, km))


def criar_planos_padrao(db, veiculo_id, km, data_ref):
    tipos = [(t["nome"], t["intervalo_km"], t["intervalo_dias"]) for t in db.execute(
        "SELECT * FROM tipos_manutencao WHERE ativo = 1 AND padrao_novos = 1 AND categoria IN ('Preventiva','Ambas')"
        " AND (intervalo_km IS NOT NULL OR intervalo_dias IS NOT NULL) ORDER BY nome")]
    for servico, ikm, idias in tipos:
        db.execute(
            "INSERT INTO planos_preventivos (veiculo_id, servico, intervalo_km, intervalo_dias, ultima_km, ultima_data)"
            " VALUES (?,?,?,?,?,?)",
            (veiculo_id, servico, ikm, idias, km, data_ref),
        )


# --------------------------------------------------------------------------- #
# Cálculo de alertas de manutenção
# --------------------------------------------------------------------------- #
def situacao_plano(plano, km_atual, ant_km, ant_dias):
    """Retorna dict com próxima km/data, quanto falta e situação: ok / proximo / vencido."""
    res = {"prox_km": None, "prox_data": None, "falta_km": None, "falta_dias": None, "situacao": "ok"}
    niveis = []
    if plano["intervalo_km"] and plano["ultima_km"] is not None:
        res["prox_km"] = plano["ultima_km"] + plano["intervalo_km"]
        res["falta_km"] = res["prox_km"] - km_atual
        niveis.append("vencido" if res["falta_km"] <= 0 else "proximo" if res["falta_km"] <= ant_km else "ok")
    if plano["intervalo_dias"] and plano["ultima_data"]:
        try:
            ult = datetime.strptime(plano["ultima_data"][:10], "%Y-%m-%d").date()
            prox = ult + timedelta(days=plano["intervalo_dias"])
            res["prox_data"] = prox.isoformat()
            res["falta_dias"] = (prox - date.today()).days
            niveis.append("vencido" if res["falta_dias"] <= 0 else "proximo" if res["falta_dias"] <= ant_dias else "ok")
        except ValueError:
            pass
    if "vencido" in niveis:
        res["situacao"] = "vencido"
    elif "proximo" in niveis:
        res["situacao"] = "proximo"
    return res


def calcular_alertas(veiculo_id=None):
    db = get_db()
    ant_km, ant_dias = cfg_int("antecedencia_km", 300), cfg_int("antecedencia_dias", 15)
    sql = ("SELECT p.*, v.prefixo, v.placa, v.km_atual, v.modelo FROM planos_preventivos p "
           "JOIN veiculos v ON v.id = p.veiculo_id WHERE p.ativo = 1 AND v.status != 'Inativo'")
    params = []
    if veiculo_id:
        sql += " AND v.id = ?"
        params.append(veiculo_id)
    preventivas = []
    for p in db.execute(sql, params):
        s = situacao_plano(p, p["km_atual"], ant_km, ant_dias)
        if s["situacao"] != "ok":
            preventivas.append({
                "veiculo_id": p["veiculo_id"], "prefixo": p["prefixo"], "placa": p["placa"],
                "modelo": p["modelo"], "plano_id": p["id"], "servico": p["servico"],
                "km_atual": p["km_atual"], **s,
            })
    preventivas.sort(key=lambda a: (a["situacao"] != "vencido", a["prefixo"]))

    sql = ("SELECT m.id, m.veiculo_id, m.descricao, m.status, m.data_abertura, v.prefixo, v.placa, v.modelo "
           "FROM manutencoes m JOIN veiculos v ON v.id = m.veiculo_id "
           "WHERE m.tipo = 'Corretiva' AND m.status IN ('Aberta','Em andamento')")
    params = []
    if veiculo_id:
        sql += " AND v.id = ?"
        params.append(veiculo_id)
    corretivas = [dict(r) for r in db.execute(sql + " ORDER BY m.data_abertura", params)]
    return {
        "preventivas": preventivas,
        "corretivas": corretivas,
        "qtd_vencidas": sum(1 for a in preventivas if a["situacao"] == "vencido"),
        "qtd_proximas": sum(1 for a in preventivas if a["situacao"] == "proximo"),
        "qtd_corretivas": len(corretivas),
    }


# --------------------------------------------------------------------------- #
# Autenticação, perfis e CSRF
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Restrição de dispositivo: computador/tablet só para administradores
# --------------------------------------------------------------------------- #
MSG_SOMENTE_CELULAR = ("O seu perfil de acesso permite entrar no sistema somente pelo celular. "
                       "Abra o endereço no navegador do seu celular. Se já estiver no celular, desative a opção "
                       "\"Versão para computador\" (ou \"Site para desktop\") no menu do navegador.")


def tipo_dispositivo(ua=None):
    """Classifica o aparelho pelo navegador: 'celular', 'tablet' ou 'computador'."""
    ua = (ua if ua is not None else request.headers.get("User-Agent", "")).lower()
    if "ipad" in ua or "tablet" in ua or "kindle" in ua or "silk/" in ua:
        return "tablet"
    if "iphone" in ua or "ipod" in ua or "windows phone" in ua or "mobi" in ua:
        return "celular"  # Android de celular sempre traz "Mobile" no navegador
    if "android" in ua:
        return "tablet"  # Android sem "Mobile" = tablet
    return "computador"  # Windows, Mac (inclui iPad em modo computador), Linux


def acesso_permitido_no_dispositivo(user):
    if cfg("somente_celular") != "1" or pode("computador", user):
        return True
    return tipo_dispositivo() == "celular"


@app.before_request
def carregar_usuario():
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = get_db().execute("SELECT * FROM usuarios WHERE id = ? AND ativo = 1", (uid,)).fetchone()
        if g.user is None:
            session.clear()
        elif not acesso_permitido_no_dispositivo(g.user) and request.endpoint not in ("static", "logout", "manifest"):
            session.clear()
            g.user = None
            return render_template("erro.html", titulo="Acesso somente pelo celular",
                                   msg=MSG_SOMENTE_CELULAR), 403
    if request.method == "POST":
        token = request.form.get("_csrf") or request.headers.get("X-CSRF")
        if not token or token != session.get("csrf"):
            abort(400, "Sessão expirada. Volte e tente novamente.")


@app.context_processor
def contexto():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return {
        "csrf": session["csrf"], "user": g.get("user"), "PERFIS": perfis_dict() if g.get("user") else {}, "pode": pode,
        "ver_valores": pode("valores"),
        "VERSAO": VERSAO, "empresa": cfg("empresa") or (identidade()["nome"] if CLIENTES else ""),
        "ident": identidade(), "CLIENTES": CLIENTES, "PRODUTO": PRODUTO, "PREFIXO_ARQ": PREFIXO_ARQ, "mapa_externo": cfg("mapa_externo") == "1", "agora_ano": date.today().year, "agora_txt": datetime.now().strftime("%d/%m/%Y %H:%M"), "STATUS_GPS": STATUS_GPS, "link_mapa": link_mapa,
    }


def login_required(*perfis):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                return redirect(url_for("login", next=request.path))
            if g.user["trocar_senha"] and request.endpoint not in ("minha_senha", "logout"):
                flash("Por segurança, defina uma nova senha.", "aviso")
                return redirect(url_for("minha_senha"))
            if perfis and g.user["perfil"] not in perfis:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco




@app.template_filter("dt")
def fmt_dt(v):
    if not v:
        return "-"
    try:
        if len(v) > 10:
            return datetime.strptime(v[:16], "%Y-%m-%d %H:%M").strftime("%d/%m/%Y %H:%M")
        return datetime.strptime(v, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return v


@app.template_filter("km")
def fmt_km(v):
    if v is None or v == "":
        return "-"
    return f"{int(v):,}".replace(",", ".")


@app.template_filter("moeda")
def fmt_moeda(v):
    if v is None or v == "":
        return "-"
    return "R$ " + f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# --------------------------------------------------------------------------- #
# Login
# --------------------------------------------------------------------------- #
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        login_ = request.form.get("login", "").strip()
        minutos = login_bloqueado(login_)
        if minutos:
            flash(f"Muitas tentativas incorretas. Aguarde {minutos} minuto(s) e tente novamente.", "erro")
            return render_template("login.html")
        u = get_db().execute("SELECT * FROM usuarios WHERE login = ? AND ativo = 1", (login_,)).fetchone()
        if u and check_password_hash(u["senha_hash"], request.form.get("senha", "")):
            limpar_falhas(login_)
            if not acesso_permitido_no_dispositivo(u):
                app.logger.warning("Login de '%s' recusado: dispositivo %s", login_, tipo_dispositivo())
                flash(MSG_SOMENTE_CELULAR, "erro")
                return render_template("login.html")
            csrf = session.get("csrf")
            session.clear()
            session.permanent = True
            session["uid"] = u["id"]
            session["csrf"] = csrf or secrets.token_hex(16)
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("inicio"))
        registrar_falha(login_)
        app.logger.warning("Falha de login para '%s' a partir de %s", login_, ip_cliente())
        flash("Usuário ou senha inválidos.", "erro")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/minha-senha", methods=["GET", "POST"])
@login_required()
def minha_senha():
    if request.method == "POST":
        atual, nova, conf = (request.form.get(k, "") for k in ("atual", "nova", "confirma"))
        if not check_password_hash(g.user["senha_hash"], atual):
            flash("Senha atual incorreta.", "erro")
        elif len(nova) < SENHA_MIN:
            flash(f"A nova senha deve ter pelo menos {SENHA_MIN} caracteres.", "erro")
        elif nova == atual or nova.lower() in ("admin123", "12345678", "senha123", g.user["login"].lower()):
            flash("Escolha uma senha diferente e mais difícil de adivinhar.", "erro")
        elif nova != conf:
            flash("A confirmação não confere.", "erro")
        else:
            db = get_db()
            db.execute("UPDATE usuarios SET senha_hash = ?, trocar_senha = 0 WHERE id = ?",
                       (generate_password_hash(nova), g.user["id"]))
            db.commit()
            flash("Senha alterada com sucesso.", "ok")
            return redirect(url_for("inicio"))
    return render_template("minha_senha.html")


# --------------------------------------------------------------------------- #
# Painel
# --------------------------------------------------------------------------- #
@app.route("/")
@login_required()
def inicio():
    if pode("valores"):   # quem vê valores usa o Painel como tela inicial (evita duas telas de resumo)
        return redirect(url_for("painel"))
    db = get_db()
    if not pode("ver_equipe"):
        meus = db.execute(
            "SELECT c.*, v.prefixo, v.placa FROM checklists c JOIN veiculos v ON v.id = c.veiculo_id "
            "WHERE c.usuario_id = ? ORDER BY c.data_hora DESC LIMIT 15", (g.user["id"],)).fetchall()
        abast = db.execute(
            "SELECT a.*, v.prefixo FROM abastecimentos a JOIN veiculos v ON v.id = a.veiculo_id "
            "WHERE a.usuario_id = ? ORDER BY a.data DESC, a.id DESC LIMIT 5", (g.user["id"],)).fetchall()
        return render_template("inicio_vigilante.html", checklists=meus, abast=abast)

    alertas = calcular_alertas()
    totais = {
        "veiculos": db.execute("SELECT COUNT(*) FROM veiculos WHERE status != 'Inativo'").fetchone()[0],
        "em_manut": db.execute("SELECT COUNT(*) FROM veiculos WHERE status = 'Em manutenção'").fetchone()[0],
        "check_hoje": db.execute("SELECT COUNT(*) FROM checklists WHERE substr(data_hora,1,10) = ?",
                                 (hoje(),)).fetchone()[0],
    }
    ini_mes = date.today().replace(day=1).isoformat()
    totais["km_mes"] = sum(r["rodado"] for r in km_rodado_periodo(ini_mes, hoje()))
    totais["custo_mes"] = db.execute(
        "SELECT COALESCE(SUM(custo),0) FROM manutencoes WHERE status='Concluída' AND data_conclusao >= ?",
        (ini_mes,)).fetchone()[0]
    totais["comb_mes"] = db.execute("SELECT COALESCE(SUM(valor_total),0) FROM abastecimentos WHERE data >= ?",
                                    (ini_mes,)).fetchone()[0]
    recentes = db.execute(
        "SELECT c.*, v.prefixo, v.placa, u.nome AS usuario FROM checklists c "
        "JOIN veiculos v ON v.id = c.veiculo_id JOIN usuarios u ON u.id = c.usuario_id "
        "ORDER BY c.data_hora DESC LIMIT 10").fetchall()
    return render_template("inicio.html", alertas=alertas, totais=totais, recentes=recentes)


@app.route("/api/alertas")
@login_required()
def api_alertas():
    vid = to_int(request.args.get("veiculo"))
    d = calcular_alertas(vid)
    d["solicitacoes"] = [dict(r) for r in get_db().execute(
        "SELECT s.id, s.km, s.tipo_servico, s.motivo, s.data_hora, v.prefixo, v.placa, u.nome AS usuario FROM solicitacoes s"
        " JOIN veiculos v ON v.id = s.veiculo_id LEFT JOIN usuarios u ON u.id = s.usuario_id"
        " WHERE s.status = 'Pendente' ORDER BY s.data_hora")] if pode("manutencoes") else []
    d["qtd_solicitacoes"] = len(d["solicitacoes"])
    return jsonify(d)


# --------------------------------------------------------------------------- #
# Veículos
# --------------------------------------------------------------------------- #
@app.route("/veiculos")
@login_required()
@requer("veiculos")
def veiculos():
    db = get_db()
    lista = db.execute("SELECT v.*, s.nome AS supervisor FROM veiculos v LEFT JOIN usuarios s ON s.id = v.supervisor_id"
                       " ORDER BY v.status = 'Inativo', v.prefixo").fetchall()
    alertas = calcular_alertas()
    por_veic = {}
    for a in alertas["preventivas"]:
        d = por_veic.setdefault(a["veiculo_id"], {"vencido": 0, "proximo": 0, "corretiva": 0})
        d[a["situacao"]] += 1
    for c in alertas["corretivas"]:
        por_veic.setdefault(c["veiculo_id"], {"vencido": 0, "proximo": 0, "corretiva": 0})["corretiva"] += 1
    ultimos = {r["veiculo_id"]: r for r in db.execute(
        "SELECT c.veiculo_id, c.data_hora, c.gps_lat, c.gps_lng FROM checklists c WHERE c.id = "
        "(SELECT id FROM checklists c2 WHERE c2.veiculo_id = c.veiculo_id ORDER BY data_hora DESC, id DESC LIMIT 1)")}
    return render_template("veiculos.html", veiculos=lista, por_veic=por_veic, ultimos=ultimos)


def _form_veiculo():
    f = request.form
    return {
        "prefixo": f.get("prefixo", "").strip().upper(),
        "placa": f.get("placa", "").strip().upper().replace(" ", ""),
        "marca": f.get("marca", "").strip(), "modelo": f.get("modelo", "").strip(),
        "ano": f.get("ano", "").strip(), "cor": f.get("cor", "").strip(),
        "km_atual": to_int(f.get("km_atual"), 0),
        "status": f.get("status") if f.get("status") in STATUS_VEICULO else "Ativo",
        "observacoes": f.get("observacoes", "").strip(),
        "supervisor_id": supervisor_valido(get_db(), f.get("supervisor_id")),
    }


@app.route("/veiculos/novo", methods=["GET", "POST"])
@login_required()
@requer("veiculos_editar")
def veiculo_novo():
    v = _form_veiculo() if request.method == "POST" else {"status": "Ativo", "km_atual": 0}
    if request.method == "POST":
        if not v["prefixo"] or not v["placa"]:
            flash("Informe prefixo e placa.", "erro")
        else:
            db = get_db()
            try:
                cur = db.execute(
                    "INSERT INTO veiculos (prefixo, placa, marca, modelo, ano, cor, km_atual, status, observacoes, supervisor_id)"
                    " VALUES (:prefixo,:placa,:marca,:modelo,:ano,:cor,:km_atual,:status,:observacoes,:supervisor_id)", v)
                if request.form.get("planos_padrao"):
                    criar_planos_padrao(db, cur.lastrowid, v["km_atual"], hoje())
                db.commit()
                flash("Veículo cadastrado. Confira os planos de manutenção preventiva.", "ok")
                return redirect(url_for("veiculo_planos", vid=cur.lastrowid))
            except sqlite3.IntegrityError:
                flash("Já existe um veículo com essa placa.", "erro")
    return render_template("veiculo_form.html", v=v, novo=True, STATUS_VEICULO=STATUS_VEICULO,
                           supervisores=lista_supervisores(get_db()))


@app.route("/veiculos/<int:vid>/editar", methods=["GET", "POST"])
@login_required()
@requer("veiculos_editar")
def veiculo_editar(vid):
    db = get_db()
    atual = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone() or abort(404)
    v = dict(atual)
    if request.method == "POST":
        v = _form_veiculo()
        v["id"] = vid
        try:
            db.execute("UPDATE veiculos SET prefixo=:prefixo, placa=:placa, marca=:marca, modelo=:modelo, ano=:ano,"
                       " cor=:cor, km_atual=:km_atual, status=:status, observacoes=:observacoes, supervisor_id=:supervisor_id"
                       " WHERE id=:id", v)
            db.commit()
            flash("Veículo atualizado.", "ok")
            return redirect(url_for("veiculo_ver", vid=vid))
        except sqlite3.IntegrityError:
            flash("Já existe um veículo com essa placa.", "erro")
    return render_template("veiculo_form.html", v=v, novo=False, STATUS_VEICULO=STATUS_VEICULO,
                           supervisores=lista_supervisores(db, v.get("supervisor_id")))


@app.route("/veiculos/<int:vid>")
@login_required()
@requer("veiculos")
def veiculo_ver(vid):
    db = get_db()
    v = db.execute("SELECT v.*, s.nome AS supervisor FROM veiculos v LEFT JOIN usuarios s ON s.id = v.supervisor_id"
                   " WHERE v.id = ?", (vid,)).fetchone() or abort(404)
    ant_km, ant_dias = cfg_int("antecedencia_km", 300), cfg_int("antecedencia_dias", 15)
    abast = db.execute("SELECT * FROM abastecimentos WHERE veiculo_id = ? ORDER BY data DESC, id DESC LIMIT 15",
                       (vid,)).fetchall()
    planos = [{**dict(p), **situacao_plano(p, v["km_atual"], ant_km, ant_dias)} for p in db.execute(
        "SELECT * FROM planos_preventivos WHERE veiculo_id = ? AND ativo = 1 ORDER BY servico", (vid,))]
    checklists = db.execute(
        "SELECT c.*, u.nome AS usuario FROM checklists c JOIN usuarios u ON u.id = c.usuario_id "
        "WHERE c.veiculo_id = ? ORDER BY c.data_hora DESC LIMIT 20", (vid,)).fetchall()
    manuts = db.execute("SELECT * FROM manutencoes WHERE veiculo_id = ? ORDER BY data_abertura DESC, id DESC LIMIT 30",
                        (vid,)).fetchall()
    return render_template("veiculo_ver.html", v=v, planos=planos, checklists=checklists, manuts=manuts, abast=abast)


@app.route("/veiculos/<int:vid>/planos", methods=["GET", "POST"])
@login_required()
@requer("veiculos_editar")
def veiculo_planos(vid):
    db = get_db()
    v = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone() or abort(404)
    if request.method == "POST":
        f = request.form
        for pid in f.getlist("plano_id"):
            if f.get(f"excluir_{pid}"):
                db.execute("DELETE FROM planos_preventivos WHERE id = ? AND veiculo_id = ?", (pid, vid))
                continue
            db.execute(
                "UPDATE planos_preventivos SET servico=?, intervalo_km=?, intervalo_dias=?, ultima_km=?, ultima_data=?"
                " WHERE id = ? AND veiculo_id = ?",
                (f.get(f"servico_{pid}", "").strip() or "Serviço", to_int(f.get(f"ikm_{pid}")),
                 to_int(f.get(f"idias_{pid}")), to_int(f.get(f"ukm_{pid}")), f.get(f"udata_{pid}") or None, pid, vid))
        if f.get("novo_servico", "").strip():
            db.execute(
                "INSERT INTO planos_preventivos (veiculo_id, servico, intervalo_km, intervalo_dias, ultima_km, ultima_data)"
                " VALUES (?,?,?,?,?,?)",
                (vid, f["novo_servico"].strip(), to_int(f.get("novo_ikm")), to_int(f.get("novo_idias")),
                 to_int(f.get("novo_ukm"), v["km_atual"]), f.get("novo_udata") or hoje()))
        db.commit()
        flash("Planos de manutenção salvos.", "ok")
        return redirect(url_for("veiculo_planos", vid=vid))
    planos = db.execute("SELECT * FROM planos_preventivos WHERE veiculo_id = ? ORDER BY servico", (vid,)).fetchall()
    return render_template("veiculo_planos.html", tipos_prev=[r[0] for r in db.execute("SELECT nome FROM tipos_manutencao WHERE ativo = 1 AND categoria != 'Corretiva' ORDER BY nome")], v=v, planos=planos, hoje=hoje())


# --------------------------------------------------------------------------- #
# Check list
# --------------------------------------------------------------------------- #
def itens_checklist():
    return [i.strip() for i in cfg("itens_checklist").splitlines() if i.strip()]


@app.route("/checklist/novo", methods=["GET", "POST"])
@login_required()
@requer("checklist")
def checklist_novo():
    db = get_db()
    veics = db.execute("SELECT * FROM veiculos WHERE status != 'Inativo' ORDER BY prefixo").fetchall()
    itens = itens_checklist()
    if request.method == "POST":
        f = request.form
        vid = to_int(f.get("veiculo_id"))
        km = to_int(f.get("km"))
        v = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone()
        erro = None
        if not v:
            erro = "Selecione o veículo."
        elif km is None or km < 0:
            erro = "Informe o KM do odômetro."
        elif km < v["km_atual"]:
            erro = (f"O KM informado ({fmt_km(km)}) é menor que o último KM registrado da {v['prefixo']} "
                    f"({fmt_km(v['km_atual'])}). Confira o odômetro.")
        elif cfg("gps_obrigatorio") == "1" and ler_gps(f)[3] != "ok":
            erro = ("A localização (GPS) é obrigatória para enviar o check list. Ative a localização do celular, "
                    "permita o acesso quando o navegador pedir e toque em \"Tentar novamente\" no quadro de localização.")
        elif km - v["km_atual"] > 5000 and not f.get("confirma_km"):
            erro = (f"O KM informado é {fmt_km(km - v['km_atual'])} km maior que o último registro. "
                    "Se estiver correto, marque a confirmação e envie novamente.")
        if erro:
            flash(erro, "erro")
            return render_template("checklist_form.html", veiculos=veics, itens=itens, f=f,
                                   COMBUSTIVEL=COMBUSTIVEL, pedir_confirma="maior que o último" in erro,
                                   gps_obrigatorio=cfg("gps_obrigatorio") == "1")

        respostas, problemas = [], []
        for i, item in enumerate(itens):
            st = f.get(f"item_{i}", "OK")
            st = st if st in ("OK", "NOK", "NA") else "OK"
            obs = f.get(f"obs_{i}", "").strip()
            respostas.append((item, st, obs))
            if st == "NOK":
                problemas.append(f"{item}" + (f": {obs}" if obs else ""))

        tipo = f.get("tipo") if f.get("tipo") in ("Saída", "Retorno") else "Saída"
        cur = db.execute(
            "INSERT INTO checklists (veiculo_id, usuario_id, data_hora, tipo, km, combustivel, observacoes, qtd_problemas,"
            " gps_lat, gps_lng, gps_precisao, gps_status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (vid, g.user["id"], agora(), tipo, km, f.get("combustivel"), f.get("observacoes", "").strip(),
             len(problemas), *ler_gps(f)))
        cid = cur.lastrowid
        db.executemany("INSERT INTO checklist_itens (checklist_id, item, status, observacao) VALUES (?,?,?,?)",
                       [(cid, *r) for r in respostas])
        for foto in request.files.getlist("fotos"):
            if not foto or not foto.filename:
                continue
            ext = os.path.splitext(foto.filename)[1].lower()
            if ext not in FOTO_EXT:
                continue
            nome = f"{cid}_{uuid.uuid4().hex[:10]}{ext}"
            foto.save(os.path.join(UPLOAD_DIR, nome))
            db.execute("INSERT INTO checklist_fotos (checklist_id, arquivo) VALUES (?,?)", (cid, nome))
        atualizar_km(db, vid, km)

        if problemas:
            db.execute(
                "INSERT INTO manutencoes (veiculo_id, tipo, descricao, data_abertura, km, status, checklist_id, usuario_id)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (vid, "Corretiva", "Problemas apontados no check list #%d:\n- %s" % (cid, "\n- ".join(problemas)),
                 hoje(), km, "Aberta", cid, g.user["id"]))
        db.commit()
        if problemas:
            flash(f"Check list registrado. {len(problemas)} problema(s) encontrado(s) — "
                  "uma manutenção corretiva foi aberta e o supervisor será alertado.", "aviso")
        else:
            flash("Check list registrado com sucesso. Boa viagem!", "ok")
        return redirect(url_for("checklist_ver", cid=cid, enviado=1))
    return render_template("checklist_form.html", veiculos=veics, itens=itens, f={},
                           COMBUSTIVEL=COMBUSTIVEL, pedir_confirma=False,
                           gps_obrigatorio=cfg("gps_obrigatorio") == "1")


@app.route("/checklists")
@login_required()
def checklists():
    db = get_db()
    a = request.args
    sql = ("SELECT c.*, v.prefixo, v.placa, u.nome AS usuario FROM checklists c "
           "JOIN veiculos v ON v.id = c.veiculo_id JOIN usuarios u ON u.id = c.usuario_id WHERE 1=1")
    p = []
    if not pode("ver_equipe"):
        sql += " AND c.usuario_id = ?"
        p.append(g.user["id"])
    if a.get("veiculo"):
        sql += " AND c.veiculo_id = ?"
        p.append(a["veiculo"])
    if a.get("de"):
        sql += " AND c.data_hora >= ?"
        p.append(a["de"])
    if a.get("ate"):
        sql += " AND substr(c.data_hora,1,10) <= ?"
        p.append(a["ate"])
    if a.get("problemas"):
        sql += " AND c.qtd_problemas > 0"
    lista = db.execute(sql + " ORDER BY c.data_hora DESC LIMIT 300", p).fetchall()
    veics = db.execute("SELECT id, prefixo, placa FROM veiculos ORDER BY prefixo").fetchall()
    return render_template("checklists.html", lista=lista, veiculos=veics, a=a)


@app.route("/checklists/<int:cid>")
@login_required()
def checklist_ver(cid):
    db = get_db()
    c = db.execute("SELECT c.*, v.prefixo, v.placa, v.modelo, u.nome AS usuario FROM checklists c "
                   "JOIN veiculos v ON v.id = c.veiculo_id JOIN usuarios u ON u.id = c.usuario_id WHERE c.id = ?",
                   (cid,)).fetchone() or abort(404)
    if not pode("ver_equipe") and c["usuario_id"] != g.user["id"]:
        abort(403)
    itens = db.execute("SELECT * FROM checklist_itens WHERE checklist_id = ? ORDER BY id", (cid,)).fetchall()
    fotos = db.execute("SELECT * FROM checklist_fotos WHERE checklist_id = ?", (cid,)).fetchall()
    anterior = db.execute("SELECT km, data_hora FROM checklists WHERE veiculo_id = ? AND data_hora < ? "
                          "ORDER BY data_hora DESC LIMIT 1", (c["veiculo_id"], c["data_hora"])).fetchone()
    alerta_veic = calcular_alertas(c["veiculo_id"]) if request.args.get("enviado") else None
    return render_template("checklist_ver.html", c=c, itens=itens, fotos=fotos, anterior=anterior, alerta_veic=alerta_veic)


# --------------------------------------------------------------------------- #
# Exclusão de registros (somente administrador)
# --------------------------------------------------------------------------- #
def _apagar_checklists(db, where, params):
    """Apaga check lists (itens e fotos, inclusive os arquivos) e desvincula as manutenções de origem."""
    ids = [r[0] for r in db.execute(f"SELECT id FROM checklists WHERE {where}", params)]
    for cid in ids:
        for (arq,) in db.execute("SELECT arquivo FROM checklist_fotos WHERE checklist_id = ?", (cid,)).fetchall():
            try:
                os.remove(os.path.join(UPLOAD_DIR, os.path.basename(arq)))
            except OSError:
                pass
        db.execute("UPDATE manutencoes SET checklist_id = NULL WHERE checklist_id = ?", (cid,))
        db.execute("DELETE FROM checklists WHERE id = ?", (cid,))
    return len(ids)


@app.route("/checklists/<int:cid>/excluir", methods=["POST"])
@login_required("admin")
def checklist_excluir(cid):
    db = get_db()
    if not _apagar_checklists(db, "id = ?", (cid,)):
        abort(404)
    db.commit()
    flash(f"Check list #{cid} excluído.", "ok")
    return redirect(url_for("checklists"))


@app.route("/manutencoes/<int:mid>/excluir", methods=["POST"])
@login_required("admin")
def manutencao_excluir(mid):
    db = get_db()
    if not db.execute("DELETE FROM manutencoes WHERE id = ?", (mid,)).rowcount:
        abort(404)
    db.commit()
    flash(f"Manutenção #{mid} excluída.", "ok")
    return redirect(url_for("manutencoes"))


@app.route("/veiculos/<int:vid>/excluir", methods=["POST"])
@login_required("admin")
def veiculo_excluir(vid):
    db = get_db()
    v = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone() or abort(404)
    if request.form.get("confirmar_placa", "").strip().upper().replace("-", "") != v["placa"].upper().replace("-", ""):
        flash("Para excluir, digite a placa do veículo exatamente como cadastrada.", "erro")
        return redirect(url_for("veiculo_ver", vid=vid))
    _apagar_checklists(db, "veiculo_id = ?", (vid,))
    db.execute("DELETE FROM manutencoes WHERE veiculo_id = ?", (vid,))
    db.execute("DELETE FROM abastecimentos WHERE veiculo_id = ?", (vid,))
    db.execute("DELETE FROM veiculos WHERE id = ?", (vid,))
    db.commit()
    flash(f"Veículo {v['prefixo']} · {v['placa']} e todo o seu histórico foram excluídos.", "ok")
    return redirect(url_for("veiculos"))


@app.route("/usuarios/<int:uid>/excluir", methods=["POST"])
@login_required("admin")
def usuario_excluir(uid):
    db = get_db()
    u = db.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone() or abort(404)
    if uid == g.user["id"]:
        flash("Você não pode excluir o seu próprio usuário.", "erro")
        return redirect(url_for("usuario_editar", uid=uid))
    qtd = sum(db.execute(sql, (uid,)).fetchone()[0] for sql in (
        "SELECT COUNT(*) FROM checklists WHERE usuario_id = ?",
        "SELECT COUNT(*) FROM abastecimentos WHERE usuario_id = ?",
        "SELECT COUNT(*) FROM manutencoes WHERE usuario_id = ?",
        "SELECT COUNT(*) FROM solicitacoes WHERE usuario_id = ?"))
    if qtd:
        flash(f"{u['nome']} tem {qtd} registro(s) no sistema (check lists, abastecimentos ou manutenções) e não pode "
              "ser excluído, para não perder o histórico. Desmarque \"Usuário ativo\" para bloquear o acesso.", "erro")
        return redirect(url_for("usuario_editar", uid=uid))
    for tabela in ("veiculos", "manutencoes", "abastecimentos"):
        db.execute(f"UPDATE {tabela} SET supervisor_id = NULL WHERE supervisor_id = ?", (uid,))
    db.execute("UPDATE solicitacoes SET respondido_por = NULL WHERE respondido_por = ?", (uid,))
    db.execute("DELETE FROM usuarios WHERE id = ?", (uid,))
    db.commit()
    flash(f"Usuário {u['nome']} excluído.", "ok")
    return redirect(url_for("usuarios"))


@app.route("/fotos/<path:nome>")
@login_required()
def foto(nome):
    return send_from_directory(UPLOAD_DIR, nome)


# --------------------------------------------------------------------------- #
# Manutenções
# --------------------------------------------------------------------------- #
@app.route("/manutencoes")
@login_required()
@requer("manutencoes")
def manutencoes():
    db = get_db()
    a = request.args
    sql = ("SELECT m.*, v.prefixo, v.placa FROM manutencoes m JOIN veiculos v ON v.id = m.veiculo_id WHERE 1=1")
    p = []
    status = a.get("status", "pendentes")
    if status == "pendentes":
        sql += " AND m.status IN ('Aberta','Em andamento')"
    elif status in STATUS_MANUT:
        sql += " AND m.status = ?"
        p.append(status)
    if a.get("tipo") in ("Preventiva", "Corretiva"):
        sql += " AND m.tipo = ?"
        p.append(a["tipo"])
    if a.get("veiculo"):
        sql += " AND m.veiculo_id = ?"
        p.append(a["veiculo"])
    lista = db.execute(sql + " ORDER BY m.status = 'Concluída', m.data_abertura DESC, m.id DESC LIMIT 300", p).fetchall()
    veics = db.execute("SELECT id, prefixo, placa FROM veiculos ORDER BY prefixo").fetchall()
    pend = db.execute(SQL_SOLIC + " WHERE s.status = 'Pendente' ORDER BY s.data_hora").fetchall()
    return render_template("manutencoes.html", lista=lista, veiculos=veics, a=a, status=status, solicitacoes=pend,
                           STATUS_MANUT=STATUS_MANUT, alertas=calcular_alertas())


def _salvar_manutencao(db, mid=None):
    f = request.form
    vid = to_int(f.get("veiculo_id"))
    v = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone()
    if not v:
        flash("Selecione o veículo.", "erro")
        return None
    tipo = f.get("tipo") if f.get("tipo") in ("Preventiva", "Corretiva") else "Corretiva"
    status = f.get("status") if f.get("status") in STATUS_MANUT else "Aberta"
    planos = [to_int(x) for x in f.getlist("planos") if to_int(x)] if tipo == "Preventiva" else []
    descricao = f.get("descricao", "").strip()
    tipo_servico = f.get("tipo_servico", "").strip() or None
    if tipo_servico and not db.execute("SELECT 1 FROM tipos_manutencao WHERE nome = ?", (tipo_servico,)).fetchone():
        tipo_servico = None
    if not descricao and tipo_servico:
        descricao = tipo_servico
    if not descricao and planos:
        nomes = db.execute("SELECT servico FROM planos_preventivos WHERE id IN (%s)" % ",".join("?" * len(planos)),
                           planos).fetchall()
        descricao = ", ".join(n["servico"] for n in nomes)
    if not descricao:
        flash("Descreva o serviço.", "erro")
        return None
    km = to_int(f.get("km"))
    atual = db.execute("SELECT custo, supervisor_id FROM manutencoes WHERE id = ?", (mid or 0,)).fetchone()
    if pode("valores"):
        custo = to_float(f.get("custo"))
        sup = supervisor_valido(db, f.get("supervisor_id")) or v["supervisor_id"]
    else:   # valores e responsável financeiro são definidos só pelo administrador
        custo = atual["custo"] if atual else None
        sup = (atual["supervisor_id"] if atual else None) or v["supervisor_id"]
    if custo is not None and custo < 0:
        flash("O custo não pode ser negativo.", "erro")
        return None
    data_concl = f.get("data_conclusao") or (hoje() if status == "Concluída" else None)
    dados = (vid, tipo, descricao, f.get("data_abertura") or hoje(), data_concl if status == "Concluída" else None,
             km, f.get("oficina", "").strip(), custo, status, f.get("observacoes", "").strip(), sup, tipo_servico)
    if mid:
        db.execute("UPDATE manutencoes SET veiculo_id=?, tipo=?, descricao=?, data_abertura=?, data_conclusao=?, km=?,"
                   " oficina=?, custo=?, status=?, observacoes=?, supervisor_id=?, tipo_servico=? WHERE id = ?",
                   (*dados, mid))
    else:
        mid = db.execute("INSERT INTO manutencoes (veiculo_id, tipo, descricao, data_abertura, data_conclusao, km, oficina,"
                         " custo, status, observacoes, supervisor_id, tipo_servico, usuario_id)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (*dados, g.user["id"])).lastrowid
    db.execute("DELETE FROM manutencao_planos WHERE manutencao_id = ?", (mid,))
    for pid in planos:
        db.execute("INSERT OR IGNORE INTO manutencao_planos (manutencao_id, plano_id) VALUES (?,?)", (mid, pid))
    if km:
        atualizar_km(db, vid, km)
    # Ao concluir uma preventiva, reinicia a contagem dos planos executados
    if status == "Concluída" and planos:
        km_ref = km if km is not None else v["km_atual"]
        for pid in planos:
            db.execute("UPDATE planos_preventivos SET ultima_km = ?, ultima_data = ? WHERE id = ? AND veiculo_id = ?",
                       (km_ref, data_concl, pid, vid))
    # Situação do veículo
    if f.get("veiculo_parado"):
        db.execute("UPDATE veiculos SET status = 'Em manutenção' WHERE id = ?", (vid,))
    elif status in ("Concluída", "Cancelada") and v["status"] == "Em manutenção":
        db.execute("UPDATE veiculos SET status = 'Ativo' WHERE id = ?", (vid,))
    db.commit()
    return mid


@app.route("/manutencoes/nova", methods=["GET", "POST"])
@login_required()
@requer("manutencoes")
def manutencao_nova():
    db = get_db()
    if request.method == "POST":
        mid = _salvar_manutencao(db)
        if mid:
            flash("Manutenção registrada.", "ok")
            return redirect(url_for("manutencoes"))
    m = {"tipo": request.args.get("tipo", "Preventiva"), "status": "Aberta", "data_abertura": hoje(),
         "veiculo_id": to_int(request.args.get("veiculo"))}
    sel = [to_int(request.args.get("plano"))] if request.args.get("plano") else []
    if request.method == "POST":
        m = dict(request.form)
        sel = [to_int(x) for x in request.form.getlist("planos")]
    return _form_manut(m, sel)


@app.route("/manutencoes/<int:mid>", methods=["GET", "POST"])
@login_required()
@requer("manutencoes")
def manutencao_editar(mid):
    db = get_db()
    m = db.execute("SELECT * FROM manutencoes WHERE id = ?", (mid,)).fetchone() or abort(404)
    if request.method == "POST":
        if _salvar_manutencao(db, mid):
            flash("Manutenção atualizada.", "ok")
            return redirect(url_for("manutencoes"))
    sel = [r[0] for r in db.execute("SELECT plano_id FROM manutencao_planos WHERE manutencao_id = ?", (mid,))]
    return _form_manut(dict(m), sel)


def _form_manut(m, sel):
    db = get_db()
    veics = db.execute("SELECT * FROM veiculos WHERE status != 'Inativo' OR id = ? ORDER BY prefixo",
                       (m.get("veiculo_id") or 0,)).fetchall()
    ant_km, ant_dias = cfg_int("antecedencia_km", 300), cfg_int("antecedencia_dias", 15)
    planos = {}
    kms = {v["id"]: v["km_atual"] for v in veics}
    for p in db.execute("SELECT * FROM planos_preventivos WHERE ativo = 1 ORDER BY servico"):
        if p["veiculo_id"] in kms:
            s = situacao_plano(p, kms[p["veiculo_id"]], ant_km, ant_dias)
            planos.setdefault(p["veiculo_id"], []).append(
                {"id": p["id"], "servico": p["servico"], "situacao": s["situacao"]})
    tipos_serv = db.execute("SELECT nome, categoria FROM tipos_manutencao WHERE ativo = 1 OR nome = ? ORDER BY nome",
                            (m.get("tipo_servico") or "",)).fetchall()
    oficinas = [r[0] for r in db.execute("SELECT nome FROM fornecedores WHERE ativo = 1 AND tipo != 'Posto de combustível'"
                                         " ORDER BY nome")]
    return render_template("manutencao_form.html", m=m, sel=sel, veiculos=veics, planos=planos,
                           tipos_serv=tipos_serv, oficinas=oficinas,
                           STATUS_MANUT=STATUS_MANUT, supervisores=lista_supervisores(db, to_int(m.get("supervisor_id"))))


# --------------------------------------------------------------------------- #
# Solicitações de manutenção (vigilante / supervisor pedem; quem cuida das manutenções aprova)
# --------------------------------------------------------------------------- #
SQL_SOLIC = ("SELECT s.*, v.prefixo, v.placa, v.modelo, v.km_atual, u.nome AS usuario, r.nome AS respondido_por_nome"
             " FROM solicitacoes s JOIN veiculos v ON v.id = s.veiculo_id LEFT JOIN usuarios u ON u.id = s.usuario_id"
             " LEFT JOIN usuarios r ON r.id = s.respondido_por")


@app.route("/solicitacoes/nova", methods=["GET", "POST"])
@login_required()
@requer("solicitar_manutencao")
def solicitacao_nova():
    db = get_db()
    tipos = [r[0] for r in db.execute("SELECT nome FROM tipos_manutencao WHERE ativo = 1 ORDER BY nome")]
    a = request.args   # vindo do aviso do check list: veículo, KM e serviço já preenchidos
    sol = {"veiculo_id": a.get("veiculo", ""), "km": a.get("km", "")}
    if a.get("tipo"):
        if a["tipo"] in tipos:
            sol["tipo_servico"] = a["tipo"]
        else:
            sol.update(tipo_servico="Outro", tipo_outro=a["tipo"])
    if a.get("motivo"):
        sol["motivo"] = a["motivo"]
    if request.method == "POST":
        f = request.form
        sol = dict(f)
        vid, km = to_int(f.get("veiculo_id")), to_int(f.get("km"))
        tipo = f.get("tipo_servico", "").strip()
        if tipo == "Outro":
            tipo = "Outro: " + f.get("tipo_outro", "").strip() if f.get("tipo_outro", "").strip() else ""
        motivo = f.get("motivo", "").strip()
        v = db.execute("SELECT * FROM veiculos WHERE id = ? AND status != 'Inativo'", (vid,)).fetchone()
        erro = None
        if not v:
            erro = "Selecione a placa do veículo."
        elif km is None or km < 0:
            erro = "Informe o KM atual do veículo."
        elif km < v["km_atual"]:
            erro = (f"O KM informado ({fmt_km(km)}) é menor que o último registrado para a placa {v['placa']} "
                    f"({fmt_km(v['km_atual'])}). Confira o odômetro.")
        elif km - v["km_atual"] > 5000 and not f.get("confirma_km"):
            erro = (f"O KM informado é {fmt_km(km - v['km_atual'])} km maior que o último registro da placa "
                    f"{v['placa']}. Se estiver correto, marque a confirmação e envie novamente.")
            g.pedir_confirma_km = True
        elif not tipo or (not tipo.startswith("Outro: ") and tipo not in tipos):
            erro = "Escolha o tipo de manutenção desejada (ou descreva em \"Outro\")."
        elif len(motivo) < 5:
            erro = "Explique o motivo da solicitação (o que está acontecendo com o veículo)."
        if erro:
            flash(erro, "erro")
        else:
            db.execute("INSERT INTO solicitacoes (veiculo_id, usuario_id, data_hora, km, tipo_servico, motivo)"
                       " VALUES (?,?,?,?,?,?)", (vid, g.user["id"], agora(), km, tipo, motivo))
            atualizar_km(db, vid, km)
            db.commit()
            flash(f"Solicitação enviada para a placa {v['placa']}. Acompanhe a resposta abaixo.", "ok")
            return redirect(url_for("solicitacao_nova"))
    veics = db.execute("SELECT id, prefixo, placa, km_atual FROM veiculos WHERE status != 'Inativo' ORDER BY placa").fetchall()
    minhas = db.execute(SQL_SOLIC + " WHERE s.usuario_id = ? ORDER BY s.data_hora DESC LIMIT 20", (g.user["id"],)).fetchall()
    return render_template("solicitacao_form.html", sol=sol, veiculos=veics, tipos=tipos, minhas=minhas,
                           pedir_confirma=g.get("pedir_confirma_km", False))


@app.route("/solicitacoes")
@login_required()
@requer("manutencoes")
def solicitacoes():
    st = request.args.get("status", "Pendente")
    sql, p = SQL_SOLIC, []
    if st in ("Pendente", "Aprovada", "Recusada"):
        sql += " WHERE s.status = ?"
        p.append(st)
    lista = get_db().execute(sql + " ORDER BY s.data_hora DESC LIMIT 300", p).fetchall()
    return render_template("solicitacoes.html", lista=lista, st=st)


@app.route("/solicitacoes/<int:sid>/responder", methods=["POST"])
@login_required()
@requer("manutencoes")
def solicitacao_responder(sid):
    db = get_db()
    s = db.execute(SQL_SOLIC + " WHERE s.id = ?", (sid,)).fetchone() or abort(404)
    if s["status"] != "Pendente":
        flash("Esta solicitação já foi respondida.", "aviso")
        return redirect(request.referrer or url_for("solicitacoes"))
    resposta = request.form.get("resposta", "").strip()
    if request.form.get("acao") == "recusar":
        if not resposta:
            flash("Informe o motivo da recusa (o solicitante verá esta resposta).", "erro")
            return redirect(request.referrer or url_for("solicitacoes"))
        db.execute("UPDATE solicitacoes SET status = 'Recusada', resposta = ?, respondido_por = ?, respondido_em = ?"
                   " WHERE id = ?", (resposta, g.user["id"], agora(), sid))
        db.commit()
        flash(f"Solicitação #{sid} recusada.", "ok")
        return redirect(request.referrer or url_for("solicitacoes"))
    # Aprovar: abre uma ordem de manutenção com os dados da solicitação
    tipo_serv = s["tipo_servico"]
    cat = db.execute("SELECT categoria FROM tipos_manutencao WHERE nome = ?", (tipo_serv,)).fetchone()
    tipo = "Preventiva" if cat and cat[0] == "Preventiva" else "Corretiva"
    v = db.execute("SELECT supervisor_id FROM veiculos WHERE id = ?", (s["veiculo_id"],)).fetchone()
    obs = f"Solicitada por {s['usuario'] or '-'} em {fmt_dt(s['data_hora'])} (KM {fmt_km(s['km'])}).\nMotivo: {s['motivo']}"
    mid = db.execute("INSERT INTO manutencoes (veiculo_id, tipo, descricao, data_abertura, km, status, observacoes,"
                     " supervisor_id, tipo_servico, usuario_id) VALUES (?,?,?,?,?,'Aberta',?,?,?,?)",
                     (s["veiculo_id"], tipo, tipo_serv.replace("Outro: ", "") + " — " + s["motivo"][:200], hoje(),
                      s["km"], obs, v["supervisor_id"] if v else None,
                      None if tipo_serv.startswith("Outro: ") else tipo_serv, s["usuario_id"])).lastrowid
    db.execute("UPDATE solicitacoes SET status = 'Aprovada', resposta = ?, manutencao_id = ?, respondido_por = ?,"
               " respondido_em = ? WHERE id = ?", (resposta or None, mid, g.user["id"], agora(), sid))
    db.commit()
    flash(f"Solicitação aprovada: manutenção #{mid} aberta. Complete oficina, custo e situação quando tiver.", "ok")
    return redirect(url_for("manutencao_editar", mid=mid))


# --------------------------------------------------------------------------- #
# Abastecimentos
# --------------------------------------------------------------------------- #
SQL_ABAST = ("SELECT a.*, v.prefixo, v.placa, u.nome AS usuario, s.nome AS supervisor,"
             " COALESCE(a.supervisor_id, v.supervisor_id) AS sup_id FROM abastecimentos a"
             " JOIN veiculos v ON v.id = a.veiculo_id LEFT JOIN usuarios u ON u.id = a.usuario_id"
             " LEFT JOIN usuarios s ON s.id = COALESCE(a.supervisor_id, v.supervisor_id)")


@app.route("/abastecimentos")
@login_required()
@requer("valores")
def abastecimentos():
    db = get_db()
    de, ate = _periodo()
    a = request.args
    sql, p = SQL_ABAST + " WHERE a.data BETWEEN ? AND ?", [de, ate]
    if to_int(a.get("veiculo")):
        sql += " AND a.veiculo_id = ?"
        p.append(to_int(a.get("veiculo")))
    if to_int(a.get("supervisor")):
        sql += " AND COALESCE(a.supervisor_id, v.supervisor_id) = ?"
        p.append(to_int(a.get("supervisor")))
    lista = db.execute(sql + " ORDER BY a.data DESC, a.id DESC LIMIT 500", p).fetchall()
    tot = {"valor": sum(x["valor_total"] for x in lista), "litros": sum(x["litros"] for x in lista)}
    tot["preco"] = tot["valor"] / tot["litros"] if tot["litros"] else None
    return render_template("abastecimentos.html", lista=lista, tot=tot, de=de, ate=ate, a=a,
                           veiculos=db.execute("SELECT id, prefixo, placa FROM veiculos ORDER BY prefixo").fetchall(),
                           supervisores=lista_supervisores(db))


def _salvar_abastecimento(db, aid=None):
    f = request.form
    vid = to_int(f.get("veiculo_id"))
    v = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone()
    litros, preco, km = to_float(f.get("litros")), to_float(f.get("preco_litro")), to_int(f.get("km"))
    # O valor total é calculado: litros × preço do litro (o que vier digitado no total é ignorado).
    valor = round(litros * preco, 2) if litros and preco else None
    data_ab = f.get("data") or hoje()
    erro = None
    if not v:
        erro = "Selecione o veículo."
    elif not litros or litros <= 0 or litros > 2000:
        erro = "Informe a quantidade de litros abastecida."
    elif not preco or preco <= 0:
        erro = "Informe o preço do litro."
    elif km is None or km < 0:
        erro = "Informe o KM do odômetro no momento do abastecimento."
    elif data_ab > hoje():
        erro = "A data do abastecimento não pode ser no futuro."
    elif not (0.5 <= preco <= 30):
        erro = (f"O preço do litro informado foi {fmt_moeda(preco)}. Confira o valor "
                "(use vírgula para os centavos, ex.: 5,89).")
    if not erro:
        anterior = db.execute("SELECT km, data FROM abastecimentos WHERE veiculo_id = ? AND km IS NOT NULL AND id != ?"
                              " AND data <= ? ORDER BY data DESC, km DESC LIMIT 1", (vid, aid or 0, data_ab)).fetchone()
        if anterior and km < anterior["km"]:
            erro = (f"O KM informado ({fmt_km(km)}) é menor que o do abastecimento anterior da {v['prefixo']} "
                    f"({fmt_km(anterior['km'])} em {fmt_dt(anterior['data'])}). Confira o odômetro.")
        elif km - v["km_atual"] > 5000 and not f.get("confirma_km"):
            erro = (f"O KM informado é {fmt_km(km - v['km_atual'])} km maior que o último registro da {v['prefixo']} "
                    f"({fmt_km(v['km_atual'])}). Se estiver correto, marque a confirmação e salve novamente.")
            g.pedir_confirma_km = True
    if erro:
        flash(erro, "erro")
        return None
    if pode("valores") and pode("ver_equipe") and "supervisor_id" in f:
        sup = supervisor_valido(db, f.get("supervisor_id")) or v["supervisor_id"]
    else:
        sup = v["supervisor_id"]
    dados = (vid, sup, data_ab, km, litros, valor, preco, f.get("combustivel") if f.get("combustivel") in tipos_combustivel()
             else None, f.get("posto", "").strip(), 1 if f.get("tanque_cheio") else 0, f.get("observacoes", "").strip())
    if aid:
        db.execute("UPDATE abastecimentos SET veiculo_id=?, supervisor_id=?, data=?, km=?, litros=?, valor_total=?,"
                   " preco_litro=?, combustivel=?, posto=?, tanque_cheio=?, observacoes=? WHERE id = ?", (*dados, aid))
    else:
        aid = db.execute("INSERT INTO abastecimentos (veiculo_id, supervisor_id, data, km, litros, valor_total, preco_litro,"
                         " combustivel, posto, tanque_cheio, observacoes, usuario_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (*dados, g.user["id"])).lastrowid
    atualizar_km(db, vid, km)
    db.commit()
    return aid


def _form_abast(ab):
    db = get_db()
    for k in ("litros", "valor_total", "preco_litro"):   # mantém o que foi digitado ao reexibir o formulário
        ab[k] = to_float(ab.get(k))
    if not ab.get("preco_litro") and ab.get("valor_total") and ab.get("litros"):   # registros antigos
        ab["preco_litro"] = round(ab["valor_total"] / ab["litros"], 3)
    if ab.get("preco_litro") and ab.get("litros"):
        ab["valor_total"] = round(ab["litros"] * ab["preco_litro"], 2)
    veics = db.execute("SELECT v.id, v.prefixo, v.placa, v.km_atual, v.supervisor_id FROM veiculos v"
                       " WHERE v.status != 'Inativo' OR v.id = ? ORDER BY v.prefixo", (to_int(ab.get("veiculo_id")) or 0,)).fetchall()
    postos = [r[0] for r in db.execute("SELECT nome FROM fornecedores WHERE ativo = 1 AND tipo = 'Posto de combustível'"
                                       " ORDER BY nome")]
    return render_template("abastecimento_form.html", ab=ab, veiculos=veics, TIPOS_COMBUSTIVEL=tipos_combustivel(),
                           postos=postos,
                           pedir_confirma=g.get("pedir_confirma_km", False),
                           supervisores=lista_supervisores(db, to_int(ab.get("supervisor_id"))))


@app.route("/abastecimentos/novo", methods=["GET", "POST"])
@login_required()
@requer("abastecer")
def abastecimento_novo():
    db = get_db()
    if request.method == "POST":
        if _salvar_abastecimento(db):
            flash("Abastecimento registrado.", "ok")
            return redirect(url_for("abastecimentos" if pode("valores") else "inicio"))
        return _form_abast(dict(request.form))
    return _form_abast({"data": hoje(), "tanque_cheio": 1, "veiculo_id": to_int(request.args.get("veiculo"))})


@app.route("/abastecimentos/<int:aid>", methods=["GET", "POST"])
@login_required()
@requer("valores")
def abastecimento_editar(aid):
    db = get_db()
    ab = db.execute("SELECT * FROM abastecimentos WHERE id = ?", (aid,)).fetchone() or abort(404)
    if request.method == "POST":
        if request.form.get("excluir"):
            if g.user["perfil"] != "admin":
                abort(403)
            db.execute("DELETE FROM abastecimentos WHERE id = ?", (aid,))
            db.commit()
            flash("Abastecimento excluído.", "ok")
            return redirect(url_for("abastecimentos"))
        if _salvar_abastecimento(db, aid):
            flash("Abastecimento atualizado.", "ok")
            return redirect(url_for("abastecimentos"))
        return _form_abast({**dict(request.form), "id": aid})
    return _form_abast(dict(ab))


# --------------------------------------------------------------------------- #
# Gestão de custos (gráficos)
# --------------------------------------------------------------------------- #
MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
PERIODOS_GESTAO = [("mes", "Este mês"), ("3m", "Últimos 3 meses"), ("6m", "Últimos 6 meses"),
                   ("12m", "Últimos 12 meses"), ("ano", "Este ano")]


def _inicio_meses_atras(n):
    d = date.today().replace(day=1)
    for _ in range(n - 1):
        d = (d - timedelta(days=1)).replace(day=1)
    return d.isoformat()


def _periodo_gestao():
    a = request.args
    preset = a.get("p") or ("" if a.get("de") else "6m")
    if preset == "mes":
        de = _inicio_meses_atras(1)
    elif preset in ("3m", "6m", "12m"):
        de = _inicio_meses_atras(int(preset[:-1]))
    elif preset == "ano":
        de = date.today().replace(month=1, day=1).isoformat()
    else:
        de = a.get("de") or _inicio_meses_atras(6)
    ate = hoje() if preset else (a.get("ate") or hoje())
    if ate < de:
        de, ate = ate, de
    return preset, de, ate


def dados_gestao(de, ate, veiculo_id=None, supervisor_id=None, combustivel=None, gasto=None):
    """Consolida gastos (combustível e manutenção), litros e km rodado do período, já filtrados."""
    db = get_db()
    sup_nome = {u["id"]: u["nome"] for u in db.execute("SELECT id, nome FROM usuarios")}
    veics = {v["id"]: v for v in db.execute("SELECT * FROM veiculos")}
    SEM = "Sem supervisor"
    com_comb, com_manut = gasto != "manutencao", gasto != "combustivel"

    def aceita(vid, sid):
        return (not veiculo_id or vid == veiculo_id) and (not supervisor_id or sid == supervisor_id)

    meses, d = [], date.fromisoformat(de).replace(day=1)
    fim = date.fromisoformat(ate)
    while d <= fim:
        meses.append(d.strftime("%Y-%m"))
        d = (d + timedelta(days=32)).replace(day=1)
    idx_mes = {m: i for i, m in enumerate(meses)}
    por_mes = [[0.0, 0.0, 0.0] for _ in meses]          # combustível, preventiva, corretiva
    litros_mes = [0.0 for _ in meses]
    por_veic, por_sup, abast_veic, qtd_abast, qtd_manut = {}, {}, {}, {}, {}
    por_comb = {}

    def soma(alvo, chave, pos, valor):
        alvo.setdefault(chave, [0.0, 0.0, 0.0])[pos] += valor

    if com_comb:
        for a in db.execute("SELECT a.*, COALESCE(a.supervisor_id, v.supervisor_id) AS sid FROM abastecimentos a"
                            " JOIN veiculos v ON v.id = a.veiculo_id WHERE a.data BETWEEN ? AND ?", (de, ate)):
            if not aceita(a["veiculo_id"], a["sid"]) or (combustivel and a["combustivel"] != combustivel):
                continue
            i = idx_mes.get(a["data"][:7])
            if i is not None:
                por_mes[i][0] += a["valor_total"]
                litros_mes[i] += a["litros"]
            soma(por_veic, a["veiculo_id"], 0, a["valor_total"])
            soma(por_sup, a["sid"], 0, a["valor_total"])
            c = por_comb.setdefault(a["combustivel"] or "Não informado", [0.0, 0.0])
            c[0] += a["valor_total"]
            c[1] += a["litros"]
            abast_veic.setdefault(a["veiculo_id"], []).append((a["km"], a["litros"], a["data"], a["id"]))
            qtd_abast[a["veiculo_id"]] = qtd_abast.get(a["veiculo_id"], 0) + 1

    if com_manut and not combustivel:
        for m in db.execute("SELECT m.*, COALESCE(m.supervisor_id, v.supervisor_id) AS sid FROM manutencoes m"
                            " JOIN veiculos v ON v.id = m.veiculo_id WHERE m.status = 'Concluída' AND m.custo > 0"
                            " AND m.data_conclusao BETWEEN ? AND ?", (de, ate)):
            if not aceita(m["veiculo_id"], m["sid"]):
                continue
            pos = 1 if m["tipo"] == "Preventiva" else 2
            i = idx_mes.get(m["data_conclusao"][:7])
            if i is not None:
                por_mes[i][pos] += m["custo"]
            soma(por_veic, m["veiculo_id"], pos, m["custo"])
            soma(por_sup, m["sid"], pos, m["custo"])
            qtd_manut[m["veiculo_id"]] = qtd_manut.get(m["veiculo_id"], 0) + 1

    km = {l["id"]: l for l in km_rodado_periodo(de, ate)}
    linhas_veic = []
    for vid, v in veics.items():
        rod = km.get(vid, {}).get("rodado") or 0
        val = por_veic.get(vid, [0.0, 0.0, 0.0])
        if not aceita(vid, v["supervisor_id"]) and vid not in por_veic:
            continue
        if not rod and vid not in por_veic:
            continue
        litros = sum(x[1] for x in abast_veic.get(vid, []))
        # Consumo: distância entre o 1º e o último abastecimento ÷ litros colocados depois do 1º
        regs = sorted((x for x in abast_veic.get(vid, []) if x[0] is not None), key=lambda x: (x[0], x[2], x[3]))
        consumo, dist_cons, lt_cons = None, 0, 0
        if len(regs) >= 2 and regs[-1][0] > regs[0][0]:
            lt_cons = sum(x[1] for x in regs[1:])
            dist_cons = regs[-1][0] - regs[0][0]
            consumo = dist_cons / lt_cons if lt_cons else None
        total = sum(val)
        linhas_veic.append({"id": vid, "nome": v["prefixo"], "placa": v["placa"], "modelo": v["modelo"] or "",
                            "status": v["status"], "supervisor": sup_nome.get(v["supervisor_id"], SEM),
                            "comb": val[0], "prev": val[1], "corr": val[2], "manut": val[1] + val[2], "total": total,
                            "litros": litros, "abastecimentos": qtd_abast.get(vid, 0),
                            "manutencoes": qtd_manut.get(vid, 0),
                            "km_ini": km.get(vid, {}).get("km_ini"), "km_fim": km.get(vid, {}).get("km_fim"),
                            "km": rod, "custo_km": total / rod if rod else None, "consumo": consumo,
                            "_dist": dist_cons, "_lt": lt_cons,
                            "preco_litro": val[0] / litros if litros else None})
    linhas_veic.sort(key=lambda x: (-x["total"], -x["km"]))
    linhas_sup = []
    for sid, val in por_sup.items():
        nveic = len({vid for vid, v in veics.items() if v["supervisor_id"] == sid}) if sid else None
        linhas_sup.append({"id": sid, "nome": sup_nome.get(sid, SEM) if sid else SEM, "comb": val[0], "prev": val[1],
                           "corr": val[2], "total": sum(val), "veiculos": nveic})
    linhas_sup.sort(key=lambda x: -x["total"])
    tot = {k: sum(x[k] for x in linhas_veic) for k in ("comb", "prev", "corr", "manut", "total", "litros", "km",
                                                       "abastecimentos", "manutencoes")}
    tot["custo_km"] = tot["total"] / tot["km"] if tot["km"] else None
    tot["preco_litro"] = tot["comb"] / tot["litros"] if tot["litros"] else None
    lt = sum(x["_lt"] for x in linhas_veic)
    tot["consumo"] = sum(x["_dist"] for x in linhas_veic) / lt if lt else None
    meses_rot = [f"{MESES_ABREV[int(m[5:]) - 1]}/{m[2:4]}" for m in meses]
    r2 = lambda x: round(x, 2)
    graficos = {
        "meses": meses_rot,
        "mensal": [[r2(x) for x in col] for col in por_mes],
        "litros_mes": [r2(x) for x in litros_mes],
        "preco_mes": [round(por_mes[i][0] / litros_mes[i], 3) if litros_mes[i] else None for i in range(len(meses))],
        "veiculos": [{"nome": l["placa"], "valores": [r2(l["comb"]), r2(l["prev"]), r2(l["corr"])]}
                     for l in linhas_veic if l["total"]],
        "litros": sorted(({"nome": l["placa"], "valor": r2(l["litros"])} for l in linhas_veic if l["litros"]),
                         key=lambda x: -x["valor"]),
        "km": sorted(({"nome": l["placa"], "valor": l["km"]} for l in linhas_veic if l["km"]), key=lambda x: -x["valor"]),
        "supervisores": [{"nome": l["nome"], "valores": [r2(l["comb"]), r2(l["prev"]), r2(l["corr"])]}
                         for l in linhas_sup],
        "custo_km": sorted(({"nome": l["placa"], "valor": r2(l["custo_km"])} for l in linhas_veic if l["custo_km"]),
                           key=lambda x: -x["valor"]),
        "consumo": sorted(({"nome": l["placa"], "valor": r2(l["consumo"])} for l in linhas_veic if l["consumo"]),
                          key=lambda x: x["valor"]),
        "combustiveis": sorted(({"nome": k, "valor": r2(v[0]), "litros": r2(v[1])} for k, v in por_comb.items()),
                               key=lambda x: -x["valor"]),
    }
    return {"veiculos": linhas_veic, "supervisores": linhas_sup, "tot": tot, "graficos": graficos}


def _filtros_gestao():
    a = request.args
    preset, de, ate = _periodo_gestao()
    f = {"vid": to_int(a.get("veiculo")), "sid": to_int(a.get("supervisor")),
         "comb": a.get("combustivel") if a.get("combustivel") in tipos_combustivel() else None,
         "gasto": a.get("gasto") if a.get("gasto") in ("combustivel", "manutencao") else None}
    return preset, de, ate, f


@app.route("/gestao")
@login_required()
@requer("valores")
def gestao():
    db = get_db()
    preset, de, ate, f = _filtros_gestao()
    d = dados_gestao(de, ate, f["vid"], f["sid"], f["comb"], f["gasto"])
    # Comparação com o período anterior de mesma duração
    d0, d1 = date.fromisoformat(de), date.fromisoformat(ate)
    ant_ate = d0 - timedelta(days=1)
    ant_de = ant_ate - (d1 - d0)
    ant = dados_gestao(ant_de.isoformat(), ant_ate.isoformat(), f["vid"], f["sid"], f["comb"], f["gasto"])["tot"]

    def var(k):
        atual, antes = d["tot"].get(k), ant.get(k)
        if not atual or not antes:
            return None
        return (atual - antes) / antes * 100
    variacao = {k: var(k) for k in ("total", "comb", "manut", "litros", "km", "custo_km", "consumo", "preco_litro")}
    return render_template("gestao.html", d=d, de=de, ate=ate, preset=preset, f=f, variacao=variacao,
                           ant_de=ant_de.isoformat(), ant_ate=ant_ate.isoformat(),
                           PERIODOS=PERIODOS_GESTAO, supervisores=lista_supervisores(db),
                           TIPOS_COMBUSTIVEL=tipos_combustivel(),
                           veiculos=db.execute("SELECT id, prefixo, placa FROM veiculos ORDER BY prefixo").fetchall())


# --------------------------------------------------------------------------- #
# Painel (visão geral com gráficos de todos os módulos)
# --------------------------------------------------------------------------- #
def _fim_do_mes(ym):
    d = date.fromisoformat(ym + "-01")
    return ((d + timedelta(days=32)).replace(day=1) - timedelta(days=1)).isoformat()


def _rotulo_mes(ym, longo=False):
    nomes = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
             "novembro", "dezembro"]
    return f"{nomes[int(ym[5:]) - 1]}/{ym[:4]}" if longo else f"{MESES_ABREV[int(ym[5:]) - 1]}/{ym[2:4]}"


def dados_painel(mes=None, vid=None, tipo=None):
    """Dados do Painel. mes = 'AAAA-MM' (ou None = últimos 12 meses); tipo = '', 'Preventiva', 'Corretiva'
    ou 's:<tipo de serviço>'. A evolução mensal mostra sempre os 12 meses que terminam no mês escolhido."""
    db = get_db()
    fim_ym = mes or date.today().strftime("%Y-%m")
    meses = [fim_ym]
    while len(meses) < 12:
        d = date.fromisoformat(meses[0] + "-01") - timedelta(days=1)
        meses.insert(0, d.strftime("%Y-%m"))
    tr_de, tr_ate = meses[0] + "-01", _fim_do_mes(meses[-1])
    de, ate = (mes + "-01", _fim_do_mes(mes)) if mes else (tr_de, hoje())
    ate = min(ate, hoje()) if ate > hoje() and de <= hoje() else ate
    idx = {m: i for i, m in enumerate(meses)}
    veics = [v for v in db.execute("SELECT * FROM veiculos ORDER BY prefixo") if not vid or v["id"] == vid]
    nome_v = {v["id"]: v["placa"] for v in veics}   # gráficos identificam o veículo pela placa
    ids = set(nome_v)
    servico = tipo[2:] if tipo and tipo.startswith("s:") else None
    cat = tipo if tipo in ("Preventiva", "Corretiva") else None
    com_comb = not tipo   # com filtro de tipo de manutenção, os gastos mostram só essa manutenção

    def manut_ok(m):
        return m["veiculo_id"] in ids and (not cat or m["tipo"] == cat) and (not servico or m["tipo_servico"] == servico)

    gasto_mes = [[0.0, 0.0, 0.0] for _ in meses]
    gasto_v = {i: [0.0, 0.0, 0.0] for i in ids}
    litros_v, litros_mes, qtd_abast = {i: 0.0 for i in ids}, [0.0 for _ in meses], 0
    if com_comb:
        for a in db.execute("SELECT veiculo_id, data, valor_total, litros FROM abastecimentos WHERE data BETWEEN ? AND ?",
                            (min(tr_de, de), max(tr_ate, ate))):
            if a["veiculo_id"] not in ids:
                continue
            i = idx.get(a["data"][:7])
            if i is not None and tr_de <= a["data"] <= tr_ate:
                gasto_mes[i][0] += a["valor_total"]
                litros_mes[i] += a["litros"]
            if de <= a["data"] <= ate:
                gasto_v[a["veiculo_id"]][0] += a["valor_total"]
                litros_v[a["veiculo_id"]] += a["litros"]
                qtd_abast += 1
    for m in db.execute("SELECT * FROM manutencoes WHERE status = 'Concluída' AND custo > 0 AND data_conclusao BETWEEN ? AND ?",
                        (min(tr_de, de), max(tr_ate, ate))):
        if not manut_ok(m):
            continue
        pos = 1 if m["tipo"] == "Preventiva" else 2
        i = idx.get(m["data_conclusao"][:7])
        if i is not None:
            gasto_mes[i][pos] += m["custo"]
        if de <= m["data_conclusao"] <= ate:
            gasto_v[m["veiculo_id"]][pos] += m["custo"]

    # KM rodado: por veículo no período e por mês (12 meses)
    km_v = {l["id"]: l["rodado"] for l in km_rodado_periodo(de, ate) if l["id"] in ids}
    km_mes = [sum(l["rodado"] for l in km_rodado_periodo(m + "-01", _fim_do_mes(m)) if l["id"] in ids) for m in meses]

    # Manutenções abertas no período: por tipo de serviço e por situação
    por_serv, por_status = {}, {}
    for m in db.execute("SELECT * FROM manutencoes WHERE data_abertura BETWEEN ? AND ?", (de, ate)):
        if not manut_ok(m):
            continue
        nome = m["tipo_servico"] or f"{m['tipo']} (outros)"
        x = por_serv.setdefault(nome, {"qtd": 0, "valor": 0.0, "tipo": m["tipo"]})
        x["qtd"] += 1
        x["valor"] += m["custo"] or 0
        por_status[m["status"]] = por_status.get(m["status"], 0) + 1
    abertas = sum(1 for m in db.execute("SELECT * FROM manutencoes WHERE status IN ('Aberta','Em andamento')")
                  if manut_ok(m))

    # Check lists
    chk_v = {i: [0, 0] for i in ids}
    chk_mes = [[0, 0] for _ in meses]
    for c in db.execute("SELECT veiculo_id, substr(data_hora,1,10) AS d, qtd_problemas FROM checklists"
                        " WHERE substr(data_hora,1,10) BETWEEN ? AND ?", (min(tr_de, de), max(tr_ate, ate))):
        if c["veiculo_id"] not in ids:
            continue
        k = 1 if c["qtd_problemas"] else 0
        i = idx.get(c["d"][:7])
        if i is not None:
            chk_mes[i][k] += 1
        if de <= c["d"] <= ate:
            chk_v[c["veiculo_id"]][k] += 1
    itens_prob = {}
    for r in db.execute("SELECT c.veiculo_id, i.item FROM checklist_itens i JOIN checklists c ON c.id = i.checklist_id"
                        " WHERE i.status = 'NOK' AND substr(c.data_hora,1,10) BETWEEN ? AND ?", (de, ate)):
        if r["veiculo_id"] in ids:
            itens_prob[r["item"]] = itens_prob.get(r["item"], 0) + 1

    # Preventivas: situação atual
    ant_km, ant_dias = cfg_int("antecedencia_km", 300), cfg_int("antecedencia_dias", 15)
    prev_v, prev_tot = {}, {"ok": 0, "proximo": 0, "vencido": 0}
    if cat != "Corretiva":
        km_atual = {v["id"]: v["km_atual"] for v in veics}
        for pl in db.execute("SELECT * FROM planos_preventivos WHERE ativo = 1"):
            if pl["veiculo_id"] not in ids or (servico and pl["servico"] != servico):
                continue
            st = situacao_plano(pl, km_atual[pl["veiculo_id"]], ant_km, ant_dias)["situacao"]
            prev_v.setdefault(pl["veiculo_id"], {"ok": 0, "proximo": 0, "vencido": 0})[st] += 1
            prev_tot[st] += 1

    r2 = lambda x: round(x, 2)
    ordena = lambda lst: sorted(lst, key=lambda x: -sum(x["valores"]))
    tot_comb = sum(x[0] for x in gasto_v.values())
    tot_manut = sum(x[1] + x[2] for x in gasto_v.values())
    kpis = {
        "veiculos": len(veics), "ativos": sum(1 for v in veics if v["status"] == "Ativo"),
        "em_manut": sum(1 for v in veics if v["status"] == "Em manutenção"),
        "km": sum(km_v.values()), "gasto": tot_comb + tot_manut, "comb": tot_comb, "manut": tot_manut,
        "litros": sum(litros_v.values()), "abastecimentos": qtd_abast,
        "checklists": sum(sum(x) for x in chk_v.values()), "chk_problema": sum(x[1] for x in chk_v.values()),
        "abertas": abertas, "vencidas": prev_tot["vencido"], "proximas": prev_tot["proximo"],
    }
    kpis["custo_km"] = kpis["gasto"] / kpis["km"] if kpis["km"] else None
    kpis["preco_litro"] = kpis["comb"] / kpis["litros"] if kpis["litros"] else None
    kpis["consumo"] = kpis["km"] / kpis["litros"] if kpis["litros"] and kpis["km"] else None
    kpis["prev_ok"] = prev_tot["ok"]
    kpis["pct_ok"] = (kpis["checklists"] - kpis["chk_problema"]) / kpis["checklists"] * 100 if kpis["checklists"] else None
    graficos = {
        "meses": [_rotulo_mes(m) for m in meses],
        "gasto_mes": [[r2(x) for x in col] for col in gasto_mes],
        "km_mes": [[k] for k in km_mes],
        "chk_mes": chk_mes,
        "gasto_veic": ordena([{"nome": nome_v[i], "valores": [r2(x) for x in g_]} for i, g_ in gasto_v.items() if sum(g_)]),
        "km_veic": ordena([{"nome": nome_v[i], "valores": [k]} for i, k in km_v.items() if k]),
        "litros_veic": ordena([{"nome": nome_v[i], "valores": [r2(l)]} for i, l in litros_v.items() if l]),
        "custo_km": ordena([{"nome": nome_v[i], "valores": [r2(sum(gasto_v[i]) / km_v[i])]}
                            for i in ids if km_v.get(i) and sum(gasto_v[i])]),
        "servicos_valor": ordena([{"nome": k, "valores": [r2(v["valor"])], "extra": f"{v['qtd']} manutenção(ões)"}
                                  for k, v in por_serv.items() if v["valor"]])[:12],
        "servicos_qtd": ordena([{"nome": k, "valores": [v["qtd"]]} for k, v in por_serv.items()])[:12],
        "status": [{"nome": s_, "valores": [por_status[s_]]} for s_ in STATUS_MANUT if por_status.get(s_)],
        "chk_veic": ordena([{"nome": nome_v[i], "valores": c} for i, c in chk_v.items() if sum(c)]),
        "itens": ordena([{"nome": k, "valores": [v]} for k, v in itens_prob.items()])[:10],
        "prev_veic": sorted(({"nome": nome_v[i], "valores": [x["vencido"], x["proximo"], x["ok"]]}
                             for i, x in prev_v.items()), key=lambda x: (-x["valores"][0], -x["valores"][1])),
    }
    return {"kpis": kpis, "graficos": graficos, "de": de, "ate": ate, "meses_ref": (meses[0], meses[-1]),
            "com_comb": com_comb, "mostra_prev": cat != "Corretiva"}


@app.route("/painel")
@login_required()
@requer("valores")
def painel():
    db = get_db()
    a = request.args
    mes = a.get("mes") if re.fullmatch(r"\d{4}-\d{2}", a.get("mes") or "") else None
    vid = to_int(a.get("veiculo"))
    tipo = ""
    # Meses disponíveis: do primeiro registro até hoje (no máximo 36)
    meses, d = [], date.today().replace(day=1)
    primeiro = db.execute("SELECT MIN(d) FROM (SELECT MIN(data) AS d FROM abastecimentos UNION ALL "
                          "SELECT MIN(substr(data_hora,1,10)) FROM checklists UNION ALL "
                          "SELECT MIN(data_abertura) FROM manutencoes)").fetchone()[0] or hoje()
    while len(meses) < 36 and d.isoformat()[:7] >= primeiro[:7]:
        meses.append((d.strftime("%Y-%m"), _rotulo_mes(d.strftime("%Y-%m"), True).capitalize()))
        d = (d - timedelta(days=1)).replace(day=1)
    d_ = dados_painel(mes, vid, tipo)
    alertas = calcular_alertas(vid)
    pend = db.execute(SQL_SOLIC + " WHERE s.status = 'Pendente'" + (" AND s.veiculo_id = ?" if vid else "")
                      + " ORDER BY s.data_hora", (vid,) if vid else ()).fetchall()
    return render_template("painel.html", d=d_, mes=mes, vid=vid, tipo=tipo, meses=meses, alertas=alertas, pend=pend,
                           bk=situacao_backup() if g.user["perfil"] == "admin" else None,
                           mes_txt=_rotulo_mes(mes, True) if mes else None,
                           veiculos=db.execute("SELECT id, prefixo, placa FROM veiculos ORDER BY prefixo").fetchall())


@app.route("/gestao/csv")
@login_required()
@requer("valores")
def gestao_csv():
    preset, de, ate, f = _filtros_gestao()
    d = dados_gestao(de, ate, f["vid"], f["sid"], f["comb"], f["gasto"])
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    br = lambda v, c=2: "" if v is None else f"{v:.{c}f}".replace(".", ",")
    w.writerow(["Prefixo", "Placa", "Modelo", "Supervisor", "KM inicial", "KM final", "KM rodado", "Abastecimentos",
                "Litros", "Combustível (R$)", "Preço médio litro", "Consumo km/l", "Manutenções", "Preventiva (R$)",
                "Corretiva (R$)", "Total (R$)", "Custo por km"])
    for l in d["veiculos"]:
        w.writerow([l["nome"], l["placa"], l["modelo"], l["supervisor"], l["km_ini"] or "", l["km_fim"] or "", l["km"],
                    l["abastecimentos"], br(l["litros"]), br(l["comb"]), br(l["preco_litro"], 3), br(l["consumo"]),
                    l["manutencoes"], br(l["prev"]), br(l["corr"]), br(l["total"]), br(l["custo_km"])])
    t = d["tot"]
    w.writerow(["TOTAL", "", "", "", "", "", t["km"], t["abastecimentos"], br(t["litros"]), br(t["comb"]),
                br(t["preco_litro"], 3), br(t["consumo"]), t["manutencoes"], br(t["prev"]), br(t["corr"]),
                br(t["total"]), br(t["custo_km"])])
    data = io.BytesIO(("﻿" + out.getvalue()).encode("utf-8"))
    return send_file(data, mimetype="text/csv", as_attachment=True, download_name=f"painel_frota_{de}_a_{ate}.csv")


# --------------------------------------------------------------------------- #
# Relatórios
# --------------------------------------------------------------------------- #
def km_rodado_periodo(de, ate):
    """KM rodado por veículo = maior KM lido no período - última leitura anterior ao período
    (ou a menor leitura do período, se não houver anterior)."""
    db = get_db()
    leituras = ("SELECT veiculo_id, km, substr(data_hora,1,10) AS d FROM checklists "
                "UNION ALL SELECT veiculo_id, km, data_abertura AS d FROM manutencoes WHERE km IS NOT NULL "
                "UNION ALL SELECT veiculo_id, km, data AS d FROM abastecimentos WHERE km IS NOT NULL")
    res = []
    for v in db.execute("SELECT * FROM veiculos ORDER BY prefixo"):
        r = db.execute(f"SELECT MIN(km), MAX(km), COUNT(*) FROM ({leituras}) WHERE veiculo_id = ? AND d BETWEEN ? AND ?",
                       (v["id"], de, ate)).fetchone()
        ant = db.execute(f"SELECT MAX(km) FROM ({leituras}) WHERE veiculo_id = ? AND d < ?", (v["id"], de)).fetchone()[0]
        if r[1] is None:
            ini, fim = ant, ant
        else:
            ini = ant if ant is not None else r[0]
            fim = r[1]
        nchk = db.execute("SELECT COUNT(*), COALESCE(SUM(qtd_problemas > 0),0) FROM checklists WHERE veiculo_id = ?"
                          " AND substr(data_hora,1,10) BETWEEN ? AND ?", (v["id"], de, ate)).fetchone()
        custos = db.execute(
            "SELECT COALESCE(SUM(CASE WHEN tipo='Preventiva' THEN custo END),0),"
            " COALESCE(SUM(CASE WHEN tipo='Corretiva' THEN custo END),0) FROM manutencoes"
            " WHERE veiculo_id = ? AND status = 'Concluída' AND data_conclusao BETWEEN ? AND ?",
            (v["id"], de, ate)).fetchone()
        comb = db.execute("SELECT COALESCE(SUM(valor_total),0), COALESCE(SUM(litros),0) FROM abastecimentos"
                          " WHERE veiculo_id = ? AND data BETWEEN ? AND ?", (v["id"], de, ate)).fetchone()
        rodado = max((fim or 0) - (ini or 0), 0)
        total = custos[0] + custos[1] + comb[0]
        res.append({"id": v["id"], "prefixo": v["prefixo"], "placa": v["placa"], "modelo": v["modelo"],
                    "km_ini": ini, "km_fim": fim, "rodado": rodado, "checklists": nchk[0], "com_problema": nchk[1],
                    "custo_prev": custos[0], "custo_corr": custos[1], "custo_comb": comb[0], "litros": comb[1],
                    "custo_total": total, "custo_km": total / rodado if rodado else None})
    return res


def _periodo():
    de = request.args.get("de") or date.today().replace(day=1).isoformat()
    ate = request.args.get("ate") or hoje()
    return de, ate


@app.route("/relatorios")
@login_required()
@requer("relatorios")
def relatorios():
    de, ate = _periodo()
    linhas = km_rodado_periodo(de, ate)
    tot = {k: sum((l[k] or 0) for l in linhas) for k in ("rodado", "checklists", "com_problema",
                                                         "custo_prev", "custo_corr", "custo_comb", "litros",
                                                         "custo_total")}
    return render_template("relatorios.html", linhas=linhas, tot=tot, de=de, ate=ate)


@app.route("/relatorios/csv/<tipo>")
@login_required()
@requer("relatorios")
def relatorio_csv(tipo):
    de, ate = _periodo()
    admin = pode("valores")   # valores (R$) só para quem tem a permissão (administrador sempre)
    if tipo == "abastecimentos" and not admin:
        abort(403)
    db = get_db()
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    if tipo == "km":
        cab = ["Prefixo", "Placa", "Modelo", "KM inicial", "KM final", "KM rodado", "Check lists",
                    "Check lists c/ problema", "Custo preventiva", "Custo corretiva", "Combustível", "Litros",
                    "Custo total", "Custo por km"]
        w.writerow(cab if admin else cab[:8])
        for l in km_rodado_periodo(de, ate):
            linha = ([l["prefixo"], l["placa"], l["modelo"], l["km_ini"], l["km_fim"], l["rodado"], l["checklists"],
                        l["com_problema"], f"{l['custo_prev']:.2f}".replace(".", ","),
                        f"{l['custo_corr']:.2f}".replace(".", ","), f"{l['custo_comb']:.2f}".replace(".", ","),
                        f"{l['litros']:.2f}".replace(".", ","), f"{l['custo_total']:.2f}".replace(".", ","),
                        f"{l['custo_km']:.2f}".replace(".", ",") if l["custo_km"] else ""])
            w.writerow(linha if admin else linha[:8])
    elif tipo == "checklists":
        w.writerow(["ID", "Data/hora", "Tipo", "Prefixo", "Placa", "Responsável", "KM", "Combustível",
                    "Problemas", "Itens com problema", "Observações", "Latitude", "Longitude",
                    "Precisão GPS (m)", "Mapa"])
        for c in db.execute(
                "SELECT c.*, v.prefixo, v.placa, u.nome AS usuario, (SELECT group_concat(item || COALESCE(': '||"
                "NULLIF(observacao,''),''), ' | ') FROM checklist_itens i WHERE i.checklist_id = c.id AND i.status='NOK')"
                " AS itens FROM checklists c JOIN veiculos v ON v.id=c.veiculo_id JOIN usuarios u ON u.id=c.usuario_id"
                " WHERE substr(c.data_hora,1,10) BETWEEN ? AND ? ORDER BY c.data_hora", (de, ate)):
            w.writerow([c["id"], fmt_dt(c["data_hora"]), c["tipo"], c["prefixo"], c["placa"], c["usuario"], c["km"],
                        c["combustivel"], c["qtd_problemas"], c["itens"] or "", c["observacoes"] or "",
                        c["gps_lat"] or "", c["gps_lng"] or "", c["gps_precisao"] or "",
                        link_mapa(c["gps_lat"], c["gps_lng"]) or STATUS_GPS.get(c["gps_status"], "")])
    elif tipo == "manutencoes":
        w.writerow(["ID", "Prefixo", "Placa", "Tipo", "Descrição", "Abertura", "Conclusão", "KM", "Oficina",
                    "Custo", "Status", "Supervisor responsável"])
        for m in db.execute(
                "SELECT m.*, v.prefixo, v.placa, s.nome AS supervisor FROM manutencoes m JOIN veiculos v ON v.id=m.veiculo_id"
                " LEFT JOIN usuarios s ON s.id = COALESCE(m.supervisor_id, v.supervisor_id)"
                " WHERE m.data_abertura BETWEEN ? AND ? OR m.data_conclusao BETWEEN ? AND ? ORDER BY m.data_abertura",
                (de, ate, de, ate)):
            w.writerow([m["id"], m["prefixo"], m["placa"], m["tipo"], m["descricao"].replace("\n", " "),
                        fmt_dt(m["data_abertura"]), fmt_dt(m["data_conclusao"]), m["km"] or "", m["oficina"] or "",
                        (f"{m['custo']:.2f}".replace(".", ",") if m["custo"] else "") if admin else "-", m["status"],
                        m["supervisor"] or ""])
    elif tipo == "abastecimentos":
        w.writerow(["ID", "Data", "Prefixo", "Placa", "Supervisor responsável", "Registrado por", "KM", "Combustível",
                    "Litros", "Valor total", "Preço por litro", "Posto", "Tanque cheio", "Observações"])
        for a in db.execute(SQL_ABAST + " WHERE a.data BETWEEN ? AND ? ORDER BY a.data, a.id", (de, ate)):
            w.writerow([a["id"], fmt_dt(a["data"]), a["prefixo"], a["placa"], a["supervisor"] or "", a["usuario"] or "",
                        a["km"] or "", a["combustivel"] or "", f"{a['litros']:.2f}".replace(".", ","),
                        f"{a['valor_total']:.2f}".replace(".", ","),
                        f"{a['valor_total'] / a['litros']:.3f}".replace(".", ",") if a["litros"] else "",
                        a["posto"] or "", "Sim" if a["tanque_cheio"] else "Não", a["observacoes"] or ""])
    else:
        abort(404)
    data = io.BytesIO(("\ufeff" + out.getvalue()).encode("utf-8"))  # BOM para abrir certo no Excel
    return send_file(data, mimetype="text/csv", as_attachment=True, download_name=f"{tipo}_{de}_a_{ate}.csv")


# --------------------------------------------------------------------------- #
# Usuários e configurações (admin)
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Cadastros (administrador)
# --------------------------------------------------------------------------- #
@app.route("/cadastros")
@login_required("admin")
def cadastros():
    db = get_db()
    q = lambda sql: db.execute(sql).fetchone()[0]
    n = {"usuarios": q("SELECT COUNT(*) FROM usuarios WHERE ativo = 1"),
         "veiculos": q("SELECT COUNT(*) FROM veiculos WHERE status != 'Inativo'"),
         "tipos": q("SELECT COUNT(*) FROM tipos_manutencao WHERE ativo = 1"),
         "fornecedores": q("SELECT COUNT(*) FROM fornecedores WHERE ativo = 1"),
         "combustiveis": len(tipos_combustivel()), "itens": len(itens_checklist())}
    por_perfil = {r[0]: r[1] for r in db.execute("SELECT perfil, COUNT(*) FROM usuarios WHERE ativo = 1 GROUP BY perfil")}
    n["perfis"] = q("SELECT COUNT(*) FROM perfis")
    return render_template("cadastros.html", n=n, por_perfil=por_perfil, link=link_celular()[0])


@app.route("/usuarios")
@login_required("admin")
def usuarios():
    db = get_db()
    perfil = request.args.get("perfil")
    sql, p = "SELECT * FROM usuarios WHERE 1=1", []
    if perfil in perfis_dict():
        sql += " AND perfil = ?"
        p.append(perfil)
    if request.args.get("situacao") == "inativos":
        sql += " AND ativo = 0"
    elif request.args.get("situacao") != "todos":
        sql += " AND ativo = 1"
    lista = db.execute(sql + " ORDER BY nome", p).fetchall()
    veic_sup = {r[0]: r[1] for r in db.execute(
        "SELECT supervisor_id, group_concat(prefixo, ', ') FROM veiculos WHERE supervisor_id IS NOT NULL GROUP BY supervisor_id")}
    return render_template("usuarios.html", lista=lista, veic_sup=veic_sup, a=request.args)


def _form_usuario(u, novo):
    return render_template("usuario_form.html", u=u, novo=novo, SENHA_MIN=SENHA_MIN)


@app.route("/usuarios/novo", methods=["GET", "POST"])
@login_required("admin")
def usuario_novo():
    if request.method == "POST":
        f, db = request.form, get_db()
        nome, login_, senha = f.get("nome", "").strip(), f.get("login", "").strip(), f.get("senha", "")
        perfil = f.get("perfil") if f.get("perfil") in perfis_dict() else "vigilante"
        if not nome or not login_ or len(senha) < SENHA_MIN:
            flash(f"Preencha nome, login e senha (mínimo {SENHA_MIN} caracteres).", "erro")
        elif " " in login_:
            flash("O login não pode ter espaços.", "erro")
        else:
            try:
                novo_id = db.execute(
                    "INSERT INTO usuarios (nome, login, senha_hash, perfil, trocar_senha, matricula, telefone)"
                    " VALUES (?,?,?,?,1,?,?)", (nome, login_, generate_password_hash(senha), perfil,
                                                f.get("matricula", "").strip(), f.get("telefone", "").strip())).lastrowid
                db.commit()
                flash(f"Usuário {login_} criado. Envie agora o acesso para ele.", "ok")
                if perfil == "admin":
                    return redirect(url_for("usuarios"))
                guardar_senha_temp(novo_id, senha)
                return redirect(url_for("usuario_acesso", uid=novo_id))
            except sqlite3.IntegrityError:
                flash("Esse login já existe.", "erro")
        return _form_usuario(dict(f), True)
    return _form_usuario({"perfil": request.args.get("perfil", "vigilante"), "ativo": 1}, True)


@app.route("/usuarios/<int:uid>", methods=["GET", "POST"])
@login_required("admin")
def usuario_editar(uid):
    db = get_db()
    atual = db.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone() or abort(404)
    if request.method == "POST":
        f = request.form
        perfil = f.get("perfil") if f.get("perfil") in perfis_dict() else "vigilante"
        ativo = 1 if f.get("ativo") else 0
        nome = f.get("nome", "").strip()
        if uid == g.user["id"] and (perfil != "admin" or not ativo):
            flash("Você não pode remover seu próprio acesso de administrador.", "erro")
        elif not nome:
            flash("Informe o nome.", "erro")
        elif f.get("senha") and len(f["senha"]) < SENHA_MIN:
            flash(f"A nova senha deve ter ao menos {SENHA_MIN} caracteres.", "erro")
        else:
            db.execute("UPDATE usuarios SET nome = ?, perfil = ?, ativo = ?, matricula = ?, telefone = ? WHERE id = ?",
                       (nome, perfil, ativo, f.get("matricula", "").strip(), f.get("telefone", "").strip(), uid))
            if f.get("senha"):
                db.execute("UPDATE usuarios SET senha_hash = ?, trocar_senha = 1 WHERE id = ?",
                           (generate_password_hash(f["senha"]), uid))
            db.commit()
            flash("Usuário atualizado." + (" Ele deverá trocar a senha no próximo acesso." if f.get("senha") else ""), "ok")
            if f.get("senha") and perfil != "admin":
                guardar_senha_temp(uid, f["senha"])
                return redirect(url_for("usuario_acesso", uid=uid))
            return redirect(url_for("usuarios"))
        return _form_usuario({**dict(atual), **dict(f), "id": uid, "ativo": ativo}, False)
    return _form_usuario(dict(atual), False)


def _chave_perfil(nome):
    import unicodedata
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    base = "".join(c if c.isalnum() else "_" for c in base).strip("_")[:30] or "perfil"
    chave, n = base, 2
    while get_db().execute("SELECT 1 FROM perfis WHERE chave = ?", (chave,)).fetchone():
        chave, n = f"{base}_{n}", n + 1
    return chave


@app.route("/cadastros/perfis", methods=["GET", "POST"])
@login_required("admin")
def perfis():
    db = get_db()
    lista = db.execute("SELECT p.*, (SELECT COUNT(*) FROM usuarios u WHERE u.perfil = p.chave AND u.ativo = 1) AS qtd"
                       " FROM perfis p ORDER BY p.sistema DESC, p.chave = 'vigilante', p.chave = 'supervisor', p.nome"
                       ).fetchall()
    if request.method == "POST":
        for pf in lista:
            if pf["chave"] == "admin":
                continue
            db.execute("DELETE FROM perfil_permissoes WHERE perfil = ?", (pf["chave"],))
            for perm in PERMISSOES_CHAVES:
                if request.form.get(f"{pf['chave']}__{perm}"):
                    db.execute("INSERT INTO perfil_permissoes (perfil, permissao) VALUES (?,?)", (pf["chave"], perm))
        db.commit()
        flash("Permissões salvas. Valem a partir da próxima página que cada usuário abrir.", "ok")
        return redirect(url_for("perfis"))
    atual = {pf["chave"]: permissoes_do_perfil(pf["chave"]) for pf in lista}
    grupos = {}
    for chave, nome, desc, grupo in PERMISSOES:
        grupos.setdefault(grupo, []).append((chave, nome, desc))
    return render_template("perfis.html", lista=lista, grupos=grupos, atual=atual,
                           somente_celular=cfg("somente_celular") == "1")


@app.route("/cadastros/perfis/novo", methods=["POST"])
@login_required("admin")
def perfil_novo():
    db = get_db()
    nome = request.form.get("nome", "").strip()
    if not nome:
        flash("Informe o nome do novo perfil.", "erro")
        return redirect(url_for("perfis"))
    if db.execute("SELECT 1 FROM perfis WHERE nome = ?", (nome,)).fetchone():
        flash("Já existe um perfil com esse nome.", "erro")
        return redirect(url_for("perfis"))
    chave = _chave_perfil(nome)
    db.execute("INSERT INTO perfis (chave, nome, descricao) VALUES (?,?,?)",
               (chave, nome, request.form.get("descricao", "").strip()))
    base = request.form.get("copiar_de")
    if base == "admin":
        perms = [p for p in PERMISSOES_CHAVES]
    else:
        perms = [r[0] for r in db.execute("SELECT permissao FROM perfil_permissoes WHERE perfil = ?", (base or "",))]
    for perm in perms:
        db.execute("INSERT INTO perfil_permissoes (perfil, permissao) VALUES (?,?)", (chave, perm))
    db.commit()
    flash(f"Perfil \"{nome}\" criado. Confira as permissões na coluna dele e clique em Salvar permissões.", "ok")
    return redirect(url_for("perfis", destaque=chave) + f"#p-{chave}")


@app.route("/cadastros/perfis/<chave>", methods=["GET", "POST"])
@login_required("admin")
def perfil_editar(chave):
    db = get_db()
    pf = db.execute("SELECT * FROM perfis WHERE chave = ?", (chave,)).fetchone() or abort(404)
    qtd = db.execute("SELECT COUNT(*) FROM usuarios WHERE perfil = ?", (chave,)).fetchone()[0]
    if request.method == "POST":
        if request.form.get("excluir"):
            if pf["sistema"]:
                flash("Os perfis padrão do sistema não podem ser excluídos.", "erro")
            elif qtd:
                flash(f"Este perfil tem {qtd} usuário(s). Mude o perfil deles em Usuários antes de excluir.", "erro")
            else:
                db.execute("DELETE FROM perfil_permissoes WHERE perfil = ?", (chave,))
                db.execute("DELETE FROM perfis WHERE chave = ?", (chave,))
                db.commit()
                flash(f"Perfil \"{pf['nome']}\" excluído.", "ok")
                return redirect(url_for("perfis"))
            return redirect(url_for("perfil_editar", chave=chave))
        nome = request.form.get("nome", "").strip()
        if not nome:
            flash("Informe o nome.", "erro")
        elif chave == "admin" and nome != pf["nome"]:
            flash("O perfil Administrador não pode ser renomeado.", "erro")
        else:
            try:
                db.execute("UPDATE perfis SET nome = ?, descricao = ? WHERE chave = ?",
                           (nome, request.form.get("descricao", "").strip(), chave))
                db.commit()
                flash("Perfil atualizado.", "ok")
                return redirect(url_for("perfis"))
            except sqlite3.IntegrityError:
                flash("Já existe um perfil com esse nome.", "erro")
    usuarios_pf = db.execute("SELECT id, nome, login, ativo FROM usuarios WHERE perfil = ? ORDER BY nome", (chave,)).fetchall()
    return render_template("perfil_form.html", pf=pf, qtd=qtd, usuarios_pf=usuarios_pf)


# --------------------------------------------------------------------------- #
# Link de acesso pelos celulares (para compartilhar com a equipe)
# --------------------------------------------------------------------------- #
_link_cache = {"t": 0, "v": None}
_senhas_temp = {}   # senha inicial mostrada UMA vez ao administrador; fica só na memória, por 15 minutos


def guardar_senha_temp(uid, senha):
    agora_ = time.time()
    for k in [k for k, v in _senhas_temp.items() if v[2] < agora_]:
        _senhas_temp.pop(k, None)
    token = secrets.token_urlsafe(16)
    _senhas_temp[token] = (uid, senha, agora_ + 900)
    session[f"senha_tmp_{uid}"] = token


def pegar_senha_temp(uid):
    item = _senhas_temp.pop(session.pop(f"senha_tmp_{uid}", ""), None)
    if item and item[0] == uid and item[2] >= time.time():
        return item[1]
    return None


def _detectar_link_tailscale():
    """Pergunta ao Tailscale (se instalado e com Funnel ativo) qual é o endereço público https deste computador."""
    exe = None
    for c in (os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe"),
              shutil.which("tailscale")):
        if c and os.path.exists(c):
            exe = c
            break
    if not exe:
        return None
    try:
        flags = {"creationflags": 0x08000000} if os.name == "nt" else {}  # sem janela preta no Windows
        st = json.loads(subprocess.run([exe, "status", "--json"], capture_output=True, timeout=4, **flags).stdout or b"{}")
        funil = subprocess.run([exe, "funnel", "status"], capture_output=True, timeout=4, **flags).stdout.decode(errors="replace")
        nome = (st.get("Self") or {}).get("DNSName", "").rstrip(".")
        if nome and "https://" in funil:
            return "https://" + nome + (f":{FUNNEL_PORTA}" if FUNNEL_PORTA != 443 else "")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _link_do_arquivo():
    caminho = os.path.join(BASE_DIR, "LINKS-DE-ACESSO.txt")
    try:
        with open(caminho, encoding="utf-8-sig", errors="replace") as f:
            for linha in f:
                if linha.upper().startswith("CELULARES") and "https://" in linha:
                    return "https://" + linha.split("https://", 1)[1].split()[0]
    except OSError:
        pass
    return None


def link_celular():
    """Endereço que supervisores e vigilantes usam no celular. Ordem: definido pelo administrador,
    endereço .ts.net pelo qual a página foi aberta, Tailscale Funnel ativo, arquivo LINKS-DE-ACESSO.txt."""
    manual = (cfg("link_celular") or "").strip()
    if manual:
        return manual, "definido manualmente"
    host = request.host.split(":")[0] if request else ""
    if host.endswith(".ts.net"):
        return "https://" + (request.host if CLIENTES else host), "detectado automaticamente"
    if time.time() - _link_cache["t"] > 300:
        _link_cache.update(t=time.time(), v=_detectar_link_tailscale() or _link_do_arquivo())
    return (_link_cache["v"], "detectado automaticamente") if _link_cache["v"] else (None, None)


def qr_svg(texto, escala=5):
    try:
        import segno
        return segno.make(texto, error="m").svg_inline(scale=escala, dark="#1a1a1a", light="#ffffff")
    except Exception:  # noqa: BLE001 - QR é opcional
        return ""


def _numero_whatsapp(tel):
    d = "".join(c for c in (tel or "") if c.isdigit())
    if not d:
        return ""
    if len(d) in (10, 11):  # DDD + número, sem o 55
        d = "55" + d
    return d


def mensagem_acesso(link, nome=None, login_=None, senha=None):
    linhas = [f"*{identidade()['nome'] if CLIENTES else (cfg('empresa') or 'CMSeg') + ' Frota'} – acesso pelo celular*", ""]
    if nome:
        linhas.append(f"Olá, {nome.split(' ')[0]}!")
    linhas += [f"1. Abra este link no Chrome (Android) ou Safari (iPhone): {link or '(link ainda não configurado)'}"]
    if login_:
        linhas.append(f"2. Entre com o usuário: *{login_}*" + (f" e a senha inicial: *{senha}*" if senha else
                                                                    " e a senha que o administrador passar para você")
                      + " (no 1º acesso o sistema pede para você criar a sua senha).")
    else:
        linhas.append("2. Entre com o usuário e a senha que o administrador passar para você.")
    linhas += ["3. Crie o atalho na tela inicial: Android → menu ⋮ → \"Adicionar à tela inicial\"; "
               "iPhone → Compartilhar → \"Adicionar à Tela de Início\".",
               "4. Quando o celular perguntar, permita a localização (GPS do check list).",
               "", f"Use o ícone {identidade()['nome'] if CLIENTES else 'CMSeg Frota'} para fazer o check list da VTR e registrar abastecimentos."]
    return "\n".join(linhas)


@app.route("/cadastros/acesso-celular", methods=["GET", "POST"])
@login_required("admin")
def acesso_celular():
    db = get_db()
    if request.method == "POST":
        novo = request.form.get("link_celular", "").strip().rstrip("/")
        if novo and not novo.startswith("https://"):
            flash("O link dos celulares deve começar com https:// (o acesso pela internet precisa ser seguro).", "erro")
        else:
            db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('link_celular', ?)", (novo,))
            db.commit()
            _link_cache["t"] = 0
            flash("Link salvo." if novo else "Link voltou a ser detectado automaticamente.", "ok")
        return redirect(url_for("acesso_celular"))
    link, origem = link_celular()
    equipe = db.execute("SELECT * FROM usuarios WHERE ativo = 1 AND perfil != 'admin' ORDER BY nome").fetchall()
    msgs = {u["id"]: mensagem_acesso(link, u["nome"], u["login"]) for u in equipe}
    return render_template("acesso_celular.html", link=link, origem=origem, manual=cfg("link_celular") or "",
                           qr=qr_svg(link, 6) if link else "", msg_geral=mensagem_acesso(link), equipe=equipe,
                           msgs=msgs, wa=_numero_whatsapp)


@app.route("/cadastros/acesso-celular/cartaz")
@login_required("admin")
def acesso_cartaz():
    link, _ = link_celular()
    return render_template("acesso_cartaz.html", link=link, qr=qr_svg(link, 10) if link else "")


@app.route("/usuarios/<int:uid>/acesso")
@login_required("admin")
def usuario_acesso(uid):
    u = get_db().execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone() or abort(404)
    senha = pegar_senha_temp(uid)  # mostrada uma única vez, logo após criar/redefinir
    link, _ = link_celular()
    return render_template("usuario_acesso.html", u=u, link=link, senha=senha, qr=qr_svg(link, 5) if link else "",
                           msg=mensagem_acesso(link, u["nome"], u["login"], senha), wa=_numero_whatsapp(u["telefone"]))


@app.route("/cadastros/tipos-manutencao", methods=["GET", "POST"])
@login_required("admin")
def tipos_manutencao():
    db = get_db()
    if request.method == "POST":
        f = request.form
        tid = to_int(f.get("id"))
        nome = f.get("nome", "").strip()
        cat = f.get("categoria") if f.get("categoria") in ("Preventiva", "Corretiva", "Ambas") else "Preventiva"
        ikm, idias = to_int(f.get("intervalo_km")), to_int(f.get("intervalo_dias"))
        dados = (nome, cat, ikm or None, idias or None, 1 if f.get("padrao_novos") else 0, 1 if f.get("ativo") else 0)
        if f.get("acao") == "aplicar" and tid:
            t = db.execute("SELECT * FROM tipos_manutencao WHERE id = ?", (tid,)).fetchone()
            n = 0
            if t and (t["intervalo_km"] or t["intervalo_dias"]):
                for v in db.execute("SELECT * FROM veiculos WHERE status != 'Inativo' AND id NOT IN (SELECT veiculo_id"
                                    " FROM planos_preventivos WHERE ativo = 1 AND servico = ? COLLATE NOCASE)",
                                    (t["nome"],)).fetchall():
                    db.execute("INSERT INTO planos_preventivos (veiculo_id, servico, intervalo_km, intervalo_dias,"
                               " ultima_km, ultima_data) VALUES (?,?,?,?,?,?)",
                               (v["id"], t["nome"], t["intervalo_km"], t["intervalo_dias"], v["km_atual"], hoje()))
                    n += 1
                db.commit()
            flash(f"Plano \"{t['nome'] if t else ''}\" incluído em {n} veículo(s). A contagem começa no KM atual e na data"
                  " de hoje: ajuste em Veículos → Planos preventivos, se já tiver feito o serviço antes.", "ok")
        elif not nome:
            flash("Informe o nome do tipo de manutenção.", "erro")
        else:
            try:
                if tid:
                    db.execute("UPDATE tipos_manutencao SET nome=?, categoria=?, intervalo_km=?, intervalo_dias=?,"
                               " padrao_novos=?, ativo=? WHERE id=?", (*dados, tid))
                else:
                    db.execute("INSERT INTO tipos_manutencao (nome, categoria, intervalo_km, intervalo_dias, padrao_novos,"
                               " ativo) VALUES (?,?,?,?,?,?)", dados)
                db.commit()
                flash("Tipo de manutenção salvo.", "ok")
            except sqlite3.IntegrityError:
                flash("Já existe um tipo de manutenção com esse nome.", "erro")
        return redirect(url_for("tipos_manutencao"))
    lista = db.execute("SELECT t.*, (SELECT COUNT(*) FROM planos_preventivos p WHERE p.ativo = 1 AND p.servico = t.nome"
                       " COLLATE NOCASE) AS veiculos FROM tipos_manutencao t"
                       " ORDER BY t.ativo DESC, t.categoria = 'Corretiva', t.nome").fetchall()
    return render_template("tipos_manutencao.html", lista=lista)


@app.route("/cadastros/fornecedores", methods=["GET", "POST"])
@login_required("admin")
def fornecedores():
    db = get_db()
    if request.method == "POST":
        f = request.form
        fid = to_int(f.get("id"))
        nome = f.get("nome", "").strip()
        tipo = f.get("tipo") if f.get("tipo") in TIPOS_FORNECEDOR else "Outro"
        dados = (nome, tipo, *(f.get(k, "").strip() for k in ("cnpj", "telefone", "contato", "endereco", "observacoes")),
                 1 if f.get("ativo") or not fid else 0)
        if not nome:
            flash("Informe o nome.", "erro")
        else:
            if fid:
                db.execute("UPDATE fornecedores SET nome=?, tipo=?, cnpj=?, telefone=?, contato=?, endereco=?,"
                           " observacoes=?, ativo=? WHERE id=?", (*dados, fid))
            else:
                db.execute("INSERT INTO fornecedores (nome, tipo, cnpj, telefone, contato, endereco, observacoes, ativo)"
                           " VALUES (?,?,?,?,?,?,?,?)", dados)
            db.commit()
            flash("Cadastro salvo.", "ok")
        return redirect(url_for("fornecedores"))
    lista = db.execute("SELECT * FROM fornecedores ORDER BY ativo DESC, tipo, nome").fetchall()
    editar = None
    if to_int(request.args.get("editar")):
        editar = db.execute("SELECT * FROM fornecedores WHERE id = ?", (to_int(request.args.get("editar")),)).fetchone()
    return render_template("fornecedores.html", lista=lista, editar=editar, TIPOS_FORNECEDOR=TIPOS_FORNECEDOR)


@app.route("/cadastros/listas", methods=["GET", "POST"])
@login_required("admin")
def listas():
    db = get_db()
    if request.method == "POST":
        for k in ("tipos_combustivel", "itens_checklist"):
            linhas = [x.strip() for x in request.form.get(k, "").splitlines() if x.strip()]
            if not linhas:
                flash("As listas não podem ficar vazias.", "erro")
                return redirect(url_for("listas"))
            db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)",
                       (k, "\n".join(dict.fromkeys(linhas))))
        db.commit()
        flash("Listas salvas.", "ok")
        return redirect(url_for("listas"))
    return render_template("listas.html", combustiveis="\n".join(tipos_combustivel()),
                           itens="\n".join(itens_checklist()))


@app.route("/configuracoes", methods=["GET", "POST"])
@login_required("admin")
def configuracoes():
    db = get_db()
    if request.method == "POST":
        for k in ("empresa", "antecedencia_km", "antecedencia_dias", "itens_checklist"):
            if k in request.form:
                db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)", (k, request.form[k].strip()))
        db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('gps_obrigatorio', ?)",
                   ("1" if request.form.get("gps_obrigatorio") else "0",))
        db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('mapa_externo', ?)",
                   ("1" if request.form.get("mapa_externo") else "0",))
        db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('somente_celular', ?)",
                   ("1" if request.form.get("somente_celular") else "0",))
        db.commit()
        flash("Configurações salvas.", "ok")
        return redirect(url_for("configuracoes"))
    backups = _lista_backups(BACKUP_DIR)[:15]
    return render_template("configuracoes.html", c={k: cfg(k) for k in CONFIG_PADRAO}, backups=backups,
                           db_path=DB_PATH, backup_dir=BACKUP_DIR, upload_dir=UPLOAD_DIR, bk=situacao_backup(),
                           discos=discos_disponiveis(), pasta_extra=PASTA_EXTRA, manter=MANTER_BACKUPS,
                           exportado=(cfg("backup_exportado_em"), cfg("backup_exportado_para")),
                           migracao_ok=os.path.isfile(INSTALADOR_BASE),
                           migrado=(cfg("migracao_gerado_em"), cfg("migracao_gerado_para")))


@app.route("/backup/destino", methods=["POST"])
@login_required("admin")
def backup_destino():
    pasta = request.form.get("backup_extra", "").strip().strip('"')
    if request.form.get("remover"):
        _set_cfg_raw(backup_extra="", backup_extra_erro="", backup_extra_ultimo="")
        flash("Cópia extra desativada. Os backups continuam sendo feitos no servidor.", "aviso")
        return redirect(url_for("configuracoes") + "#backup")
    if len(pasta) == 2 and pasta[1] == ":":
        pasta += "\\"
    if os.path.abspath(pasta).rstrip("\\/").lower().startswith(os.path.abspath(DATA_DIR).lower()):
        flash("Escolha um local fora da pasta de dados do sistema (de preferência outro disco).", "erro")
        return redirect(url_for("configuracoes") + "#backup")
    erro = _testar_pasta(pasta)
    if erro:
        flash(erro, "erro")
        return redirect(url_for("configuracoes") + "#backup")
    _set_cfg_raw(backup_extra=pasta, backup_extra_erro="")
    try:
        fazer_backup()
    except Exception as e:  # noqa: BLE001
        flash(f"Destino salvo, mas o backup falhou: {e}", "erro")
        return redirect(url_for("configuracoes") + "#backup")
    if cfg("backup_extra_erro"):
        flash("Destino salvo, mas a cópia falhou: " + cfg("backup_extra_erro"), "erro")
    else:
        flash(f"Pronto! Cópia extra ativada em {os.path.join(pasta, PASTA_EXTRA)} — o primeiro backup já foi copiado.", "ok")
    return redirect(url_for("configuracoes") + "#backup")


# --------------------------------------------------------------------------- #
# Backup: banco + fotos, no servidor e numa cópia extra em outro disco/HD externo/pendrive
# --------------------------------------------------------------------------- #
MANTER_BACKUPS = 60
PASTA_EXTRA = f"{PREFIXO_ARQ}-Backup"   # criada dentro do disco/pasta escolhido para a cópia extra
_backup_lock = threading.Lock()


def _db_raw():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def _cfg_raw(chave, padrao=""):
    con = _db_raw()
    try:
        r = con.execute("SELECT valor FROM config WHERE chave = ?", (chave,)).fetchone()
        return r[0] if r and r[0] is not None else padrao
    finally:
        con.close()


def _set_cfg_raw(**valores):
    con = _db_raw()
    try:
        with con:
            for k, v in valores.items():
                con.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)", (k, v))
    finally:
        con.close()


def _lista_backups(pasta):
    try:
        return sorted((n for n in os.listdir(pasta) if n.startswith("frota_") and n.endswith(".db")), reverse=True)
    except OSError:
        return []


def _limpar_antigos(pasta):
    for antigo in _lista_backups(pasta)[MANTER_BACKUPS:]:
        try:
            os.remove(os.path.join(pasta, antigo))
        except OSError:
            pass


def _espelhar_fotos(destino):
    """Copia para destino/fotos só as fotos que ainda não estão lá (rápido nos dias seguintes)."""
    alvo = os.path.join(destino, "fotos")
    os.makedirs(alvo, exist_ok=True)
    existentes = set(os.listdir(alvo))
    novas = 0
    for nome in os.listdir(UPLOAD_DIR):
        if nome not in existentes and os.path.isfile(os.path.join(UPLOAD_DIR, nome)):
            shutil.copy2(os.path.join(UPLOAD_DIR, nome), os.path.join(alvo, nome))
            novas += 1
    return novas


def _testar_pasta(pasta):
    """Confere se dá para gravar na pasta (disco conectado e com permissão). Retorna mensagem de erro ou None."""
    if not pasta:
        return "Nenhuma pasta informada."
    if not os.path.isdir(pasta):
        return f"A pasta ou disco {pasta} não foi encontrado (HD externo/pendrive desconectado?)."
    try:
        teste = os.path.join(pasta, ".teste_cmseg_frota")
        with open(teste, "w") as f:
            f.write("ok")
        os.remove(teste)
    except OSError as e:
        return f"Sem permissão para gravar em {pasta} ({e.strerror or e})."
    try:
        if shutil.disk_usage(pasta).free < 200 * 1024 * 1024:
            return f"Pouco espaço livre em {pasta} (menos de 200 MB)."
    except OSError:
        pass
    return None


def copia_extra_destino():
    base = _cfg_raw("backup_extra")
    return os.path.join(base, PASTA_EXTRA) if base else None


def fazer_backup():
    """Backup completo: cópia do banco (com data/hora) + fotos, na pasta de backup e na cópia extra."""
    with _backup_lock:
        nome = f"frota_{datetime.now():%Y%m%d_%H%M%S}.db"
        destino = os.path.join(BACKUP_DIR, nome)
        src, dst = sqlite3.connect(DB_PATH, timeout=15), sqlite3.connect(destino)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        _limpar_antigos(BACKUP_DIR)
        _espelhar_fotos(BACKUP_DIR)
        _set_cfg_raw(backup_ultimo=agora(), backup_ultimo_arquivo=nome)
        # Cópia extra (outro disco / HD externo / pendrive)
        base = _cfg_raw("backup_extra")
        if base:
            erro = _testar_pasta(base)
            if not erro:
                try:
                    extra = os.path.join(base, PASTA_EXTRA)
                    os.makedirs(extra, exist_ok=True)
                    shutil.copy2(destino, os.path.join(extra, nome))
                    _limpar_antigos(extra)
                    _espelhar_fotos(extra)
                    with open(os.path.join(extra, "LEIA-ME.txt"), "w", encoding="utf-8") as f:
                        f.write(f"Cópia de segurança do {PRODUTO}.\n"
                                "frota_AAAAMMDD_HHMMSS.db = banco de dados naquela data/hora; fotos = fotos dos check lists.\n"
                                "Para restaurar: veja Cadastros e configurações > Configurações e backup.\n")
                except OSError as e:
                    erro = f"Falha ao copiar para {base}: {e.strerror or e}"
            if erro:
                _set_cfg_raw(backup_extra_erro=erro, backup_extra_erro_em=agora())
            else:
                _set_cfg_raw(backup_extra_ultimo=agora(), backup_extra_erro="", backup_extra_erro_em="")
        return nome


@app.route("/backup", methods=["POST"])
@login_required("admin")
def backup():
    try:
        nome = fazer_backup()
    except Exception as e:  # noqa: BLE001
        flash(f"Não foi possível fazer o backup: {e}", "erro")
        return redirect(url_for("configuracoes"))
    erro = cfg("backup_extra_erro")
    if cfg("backup_extra") and erro:
        flash(f"Backup criado no servidor ({nome}), mas a cópia extra falhou: {erro}", "aviso")
    elif cfg("backup_extra"):
        flash(f"Backup criado: {nome} — no servidor e na cópia extra ({cfg('backup_extra')}).", "ok")
    else:
        flash(f"Backup criado no servidor: {nome}. Configure a cópia extra em outro disco para mais segurança.", "ok")
    return redirect(url_for("configuracoes"))


def _tamanho_pasta(pasta):
    total = 0
    for raiz, _, arquivos in os.walk(pasta):
        for n in arquivos:
            try:
                total += os.path.getsize(os.path.join(raiz, n))
            except OSError:
                pass
    return total


@app.route("/backup/exportar", methods=["POST"])
@login_required("admin")
def backup_exportar():
    """Copia a pasta de backups inteira (todas as cópias do banco + fotos) para um pendrive/HD externo."""
    volta = redirect(url_for("configuracoes") + "#exportar")
    pasta = request.form.get("destino", "").strip().strip('"')
    if len(pasta) == 2 and pasta[1] == ":":
        pasta += "\\"
    if pasta and os.path.abspath(pasta).rstrip("\\/").lower().startswith(os.path.abspath(DATA_DIR).lower()):
        flash("Escolha um local fora da pasta de dados do sistema (pendrive ou HD externo).", "erro")
        return volta
    erro = _testar_pasta(pasta)
    if erro:
        flash(erro, "erro")
        return volta
    try:
        fazer_backup()  # exporta já com os dados de agora
    except Exception as e:  # noqa: BLE001
        flash(f"Não foi possível gerar o backup antes de exportar: {e}", "erro")
        return volta
    try:
        necessario = _tamanho_pasta(BACKUP_DIR)
        if shutil.disk_usage(pasta).free < necessario + 50 * 1024 * 1024:
            mb = f"{necessario / 1024 ** 2:,.0f}".replace(",", ".")
            flash(f"Espaço insuficiente em {pasta}: são necessários cerca de {mb} MB.", "erro")
            return volta
    except OSError:
        pass
    alvo = os.path.join(pasta, f"{PREFIXO_ARQ}-Backup-Exportado-{datetime.now():%Y%m%d_%H%M}")
    try:
        with _backup_lock:
            os.makedirs(alvo, exist_ok=True)
            bancos = _lista_backups(BACKUP_DIR)
            for n in bancos:
                shutil.copy2(os.path.join(BACKUP_DIR, n), os.path.join(alvo, n))
            fotos = os.path.join(BACKUP_DIR, "fotos")
            qtd_fotos = 0
            if os.path.isdir(fotos):
                shutil.copytree(fotos, os.path.join(alvo, "fotos"), dirs_exist_ok=True)
                qtd_fotos = len(os.listdir(fotos))
            with open(os.path.join(alvo, "LEIA-ME.txt"), "w", encoding="utf-8") as f:
                f.write(f"Exportação dos backups do {PRODUTO} em {datetime.now():%d/%m/%Y %H:%M}.\n\n"
                        f"- {len(bancos)} cópias do banco de dados (frota_AAAAMMDD_HHMMSS.db = dados naquela data/hora).\n"
                        f"  A mais recente é {bancos[0] if bancos else '-'}.\n"
                        f"- Pasta fotos: {qtd_fotos} fotos dos check lists.\n\n"
                        f"Para restaurar em um servidor com o {PRODUTO} instalado:\n"
                        f"1. Menu Iniciar > {PRODUTO} > Parar o sistema.\n"
                        f"2. Copie o .db desejado para {os.path.dirname(DB_PATH)} com o nome frota.db\n"
                        "   (renomeie antes o frota.db atual para frota-antigo.db).\n"
                        f"3. Copie o conteúdo da pasta fotos para {UPLOAD_DIR}.\n"
                        f"4. Menu Iniciar > {PRODUTO} > Iniciar o sistema.\n")
    except OSError as e:
        flash(f"Falha ao exportar para {pasta}: {e.strerror or e}. Verifique se o pendrive/HD continua conectado.", "erro")
        return volta
    _set_cfg_raw(backup_exportado_em=agora(), backup_exportado_para=alvo)
    flash(f"Exportação concluída: {len(bancos)} backups e {qtd_fotos} fotos copiados para {alvo}. "
          "Agora você pode remover o pendrive/HD com segurança (use “Ejetar” no Windows).", "ok")
    return volta


INSTALADOR_BASE = os.path.join(BASE_DIR, f"{PREFIXO_ARQ}-Setup.exe")  # cópia guardada pelo próprio instalador


@app.route("/backup/instalador", methods=["POST"])
@login_required("admin")
def backup_instalador():
    """Gera um único arquivo: instalador + dados (banco, fotos, usuários) criptografados com senha."""
    import socket
    import migracao
    volta = redirect(url_for("configuracoes") + "#migrar")
    pasta = request.form.get("destino", "").strip().strip('"')
    senha, senha2 = request.form.get("senha", ""), request.form.get("senha2", "")
    if not os.path.isfile(INSTALADOR_BASE):
        flash("Para gerar o instalador com os dados, instale primeiro a versão 2.2.4 (ou mais nova) nesta máquina, "
              "por cima da atual.", "erro")
        return volta
    if len(senha) < 8:
        flash("Defina uma senha com pelo menos 8 caracteres.", "erro")
        return volta
    if senha != senha2:
        flash("A confirmação da senha não confere.", "erro")
        return volta
    if len(pasta) == 2 and pasta[1] == ":":
        pasta += "\\"
    if pasta and os.path.abspath(pasta).rstrip("\\/").lower().startswith(os.path.abspath(DATA_DIR).lower()):
        flash("Escolha um local fora da pasta de dados do sistema (pendrive ou HD externo).", "erro")
        return volta
    erro = _testar_pasta(pasta)
    if erro:
        flash(erro, "erro")
        return volta
    try:
        necessario = _tamanho_pasta(UPLOAD_DIR) + os.path.getsize(DB_PATH) + os.path.getsize(INSTALADOR_BASE)
        if shutil.disk_usage(pasta).free < necessario + 50 * 1024 * 1024:
            mb = f"{necessario / 1024 ** 2:,.0f}".replace(",", ".")
            flash(f"Espaço insuficiente em {pasta}: são necessários cerca de {mb} MB.", "erro")
            return volta
    except OSError:
        pass
    saida = os.path.join(pasta, f"{PREFIXO_ARQ}-Instalador-com-dados-{datetime.now():%Y%m%d_%H%M}.exe")
    meta = {"gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"), "origem": socket.gethostname(),
            "versao": VERSAO, "gerado_por": g.user["nome"]}
    try:
        with _backup_lock:
            meta = migracao.gerar(INSTALADOR_BASE, saida, DB_PATH, UPLOAD_DIR,
                                  [os.path.join(DATA_DIR, "secret.key")], senha, meta)
    except Exception as e:  # noqa: BLE001
        flash(f"Não foi possível gerar o instalador com os dados: {e}", "erro")
        return volta
    _set_cfg_raw(migracao_gerado_em=agora(), migracao_gerado_para=saida)
    tam = os.path.getsize(saida) / 1024 ** 2
    tam_txt = f"{tam:,.0f}".replace(",", ".")
    flash(f"Instalador com os dados gerado: {saida} ({tam_txt} MB) — {meta.get('veiculos', 0)} veículos, "
          f"{meta.get('usuarios', 0)} usuários, {meta.get('checklists', 0)} check lists e {meta.get('fotos', 0)} fotos. "
          "Leve-o para a máquina nova e execute; a senha será pedida lá.", "ok")
    return volta


@app.route("/backup/<nome>")
@login_required("admin")
def backup_baixar(nome):
    if nome not in _lista_backups(BACKUP_DIR):
        abort(404)
    return send_from_directory(BACKUP_DIR, nome, as_attachment=True)


def discos_disponiveis():
    """Discos do Windows (exceto o do sistema/dados) para sugerir como destino da cópia extra."""
    res = []
    if os.name != "nt":
        return res
    import ctypes
    import string
    k32 = ctypes.windll.kernel32
    tipos = {2: "Removível (pendrive/HD externo)", 3: "Disco local", 4: "Rede"}
    disco_dados = os.path.splitdrive(os.path.abspath(DATA_DIR))[0].upper()
    for letra in string.ascii_uppercase:
        raiz = f"{letra}:\\"
        tipo = k32.GetDriveTypeW(raiz)
        if tipo not in tipos or f"{letra}:" == disco_dados:
            continue
        try:
            uso = shutil.disk_usage(raiz)
        except OSError:
            continue
        nome = ctypes.create_unicode_buffer(261)
        k32.GetVolumeInformationW(raiz, nome, 261, None, None, None, None, 0)
        res.append({"raiz": raiz, "nome": nome.value or "Sem nome", "tipo": tipos[tipo],
                    "livre_gb": round(uso.free / 1024 ** 3, 1), "total_gb": round(uso.total / 1024 ** 3, 1)})
    return res


def situacao_backup():
    """Resumo para a tela de configurações e para o alerta do Painel."""
    ult, extra, ult_extra, erro = cfg("backup_ultimo"), cfg("backup_extra"), cfg("backup_extra_ultimo"), cfg("backup_extra_erro")
    avisos = []
    if not ult or ult[:10] < (date.today() - timedelta(days=1)).isoformat():
        avisos.append("O backup do servidor está atrasado." if ult else "Ainda não foi feito nenhum backup.")
    if not extra:
        avisos.append("A cópia extra em outro disco (HD externo/pendrive) não está configurada.")
    elif erro:
        avisos.append("A cópia extra falhou: " + erro)
    elif not ult_extra or ult_extra[:10] < (date.today() - timedelta(days=2)).isoformat():
        avisos.append("A cópia extra está desatualizada (mais de 2 dias).")
    return {"ultimo": ult, "extra": extra, "ultimo_extra": ult_extra, "erro": erro, "avisos": avisos}


def backup_diario():
    """Um backup completo por dia; se a cópia extra falhou (disco desconectado), tenta de novo."""
    try:
        hoje_ = date.today().strftime("%Y%m%d")
        feito_hoje = any(n.startswith(f"frota_{hoje_}") for n in _lista_backups(BACKUP_DIR))
        extra_pendente = bool(_cfg_raw("backup_extra")) and (
            bool(_cfg_raw("backup_extra_erro")) or _cfg_raw("backup_extra_ultimo")[:10] != date.today().isoformat())
        if not feito_hoje or extra_pendente:
            fazer_backup()
    except Exception as e:  # noqa: BLE001
        app.logger.warning("Falha no backup automático: %s", e)


def _agendador_backup():
    while True:
        backup_diario()
        time.sleep(30 * 60)   # confere a cada 30 minutos


_agendador_iniciado = False


@app.before_request
def _iniciar_agendador():
    global _agendador_iniciado
    if not _agendador_iniciado:
        _agendador_iniciado = True
        threading.Thread(target=_agendador_backup, daemon=True, name="backup").start()


@app.after_request
def apos(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if request.is_secure:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.endpoint != "static":
        # Nenhum dado (páginas, fotos, relatórios) pode ser guardado em cache por terceiros (túnel/proxy)
        resp.headers["Cache-Control"] = "private, no-store"
    return resp


# --------------------------------------------------------------------------- #
# Identidade da empresa (edição "clientes"): nome, logo e cores de cada cliente.
# Tudo fica no banco e na pasta dados/identidade deste computador.
# --------------------------------------------------------------------------- #
IDENT_DIR = os.path.join(DATA_DIR, "identidade")
IDENT_CAMPOS = [  # (chave, rótulo, obrigatório, dica)
    ("ident_razao", "Razão social", True, ""),
    ("ident_nome", "Nome que aparece no sistema", True, "No menu, na tela de login e na aba do navegador"),
    ("ident_cnpj", "CNPJ", False, ""),
    ("ident_endereco", "Endereço", False, ""),
    ("ident_telefone", "Telefone", False, ""),
    ("ident_email", "E-mail", False, ""),
]
COR_PRI_PADRAO, COR_MENU_PADRAO = "#2563eb", "#1e293b"
_RE_COR = re.compile(r"^#[0-9a-fA-F]{6}$")
_TIPOS_IMG = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpg"}


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def _misturar(h, outra, t):
    a, b = _rgb(h), _rgb(outra)
    return _hex([x + (y - x) * t for x, y in zip(a, b)])


def _luminancia(h):
    def canal(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g_, b = (canal(c) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g_ + 0.0722 * b


def _texto_sobre(h):
    """Cor de texto legível sobre o fundo h (branco ou quase preto)."""
    lum = _luminancia(h)
    return "#ffffff" if (1.05 / (lum + 0.05)) >= 3 else "#141414"  # branco sempre que for legível


def _arquivo_ident(tipo):
    for ext in ("png", "jpg"):
        p = os.path.join(IDENT_DIR, f"{tipo}.{ext}")
        if os.path.exists(p):
            return p
    return None


def identidade():
    """Dados de marca usados nas telas. Na edição CMSeg, devolve a identidade fixa da CMSeg."""
    if "ident" in g:
        return g.ident
    if not CLIENTES:
        st = lambda f: url_for("static", filename=f)  # noqa: E731
        g.ident = {"nome": "CMSeg Frota", "nome_html": Markup("CMSeg <b>Frota</b>"), "alt": "CMSeg",
                   "emblema": st("emblema-cmseg.png"), "logo": st("logo-cmseg.png"), "impressao": st("marca-cmseg.png"),
                   "favicon": st("favicon.png"), "apple": st("apple-touch-icon.png"), "rodape": "CMSeg Frota",
                   "cor_menu": "#1a1a1a", "css": None, "dados": {}}
        return g.ident
    dados = {k: cfg(k) for k, *_ in IDENT_CAMPOS}
    nome = dados["ident_nome"] or PRODUTO
    partes = nome.rsplit(" ", 1)
    nome_html = Markup("{} <b>{}</b>").format(partes[0], partes[1]) if len(partes) == 2 else Markup("<b>{}</b>").format(nome)
    logo, icone = _arquivo_ident("logo"), _arquivo_ident("icone")
    v = str(int(max([os.path.getmtime(p) for p in (logo, icone) if p] or [0])))
    url_logo = url_for("identidade_arquivo", tipo="logo", v=v) if logo else None
    url_icone = url_for("identidade_arquivo", tipo="icone", v=v) if icone else None
    neutro = url_for("static", filename="neutro-icone.png")
    cor_menu = cfg("ident_cor_menu") or COR_MENU_PADRAO
    g.ident = {"nome": nome, "nome_html": nome_html, "alt": nome, "emblema": url_icone, "logo": url_logo,
               "impressao": url_logo, "favicon": url_icone or neutro, "apple": url_icone or neutro,
               "icone_192": url_icone or neutro, "icone_512": url_icone or url_for("static", filename="neutro-512.png"),
               "rodape": PRODUTO, "cor_menu": cor_menu, "dados": dados,
               "css": url_for("identidade_css", v=(cfg("ident_cor_pri") or "") + cor_menu)}
    return g.ident


@app.route("/identidade/<tipo>")
def identidade_arquivo(tipo):
    if not CLIENTES or tipo not in ("logo", "icone"):
        abort(404)
    p = _arquivo_ident(tipo)
    if not p:
        abort(404)
    return send_from_directory(IDENT_DIR, os.path.basename(p))


@app.route("/identidade.css")
def identidade_css():
    """Cores do cliente aplicadas por cima do style.css (temas claro e escuro)."""
    if not CLIENTES:
        abort(404)
    pri = cfg("ident_cor_pri") or COR_PRI_PADRAO
    menu = cfg("ident_cor_menu") or COR_MENU_PADRAO
    txt_pri = _texto_sobre(pri)
    claro_menu = _texto_sobre(menu) == "#141414"   # menu claro: texto escuro
    nav2, nav3 = (_misturar(menu, "#000000", .08), _misturar(menu, "#000000", .14)) if claro_menu else \
        (_misturar(menu, "#ffffff", .08), _misturar(menu, "#ffffff", .13))
    txt_nav = "#1f2937" if claro_menu else "#d1d5db"
    # Cor de destaque sobre o menu: a principal, ou uma versão mais clara/escura se ficar ilegível
    destaque_nav = pri
    for t in (.2, .35, .5, .65, .8):
        lp, lm = _luminancia(destaque_nav), _luminancia(menu)
        if (max(lp, lm) + .05) / (min(lp, lm) + .05) >= 4.5:
            break
        destaque_nav = _misturar(pri, "#000000" if claro_menu else "#ffffff", t)
    lnk = _misturar(pri, "#000000", .3) if _luminancia(pri) > .2 else pri
    css = f""":root{{--pri:{pri};--pri2:{_misturar(pri, '#ffffff', .18)};--marca:{destaque_nav};--lnk:{lnk};--nav:{menu}}}
html[data-tema=escuro]{{--lnk:{_misturar(pri, '#ffffff', .35)};--nav:{_misturar(menu, '#000000', .45)}}}
.btn,.btn.grande{{color:{txt_pri}}}.btn.sec{{color:#1a1a1a}}
.lateral,.topo-cel{{color:{'#111' if claro_menu else '#fff'}}}
.lateral .marca,.topo-cel .marca,.topo-cel .menu-btn,.topo-cel .sair-cel,.lateral-usu .quem{{color:{'#111' if claro_menu else '#fff'}}}
.lateral .marca,.lateral-usu{{border-color:{nav3}}}
.lateral nav a{{color:{txt_nav}}}
.lateral nav a:hover{{background:{nav2};color:{'#000' if claro_menu else '#fff'}}}
.lateral nav a.ativo,.lateral-usu a:hover,.lateral-usu a.ativo,.tema-btn:hover{{background:{nav3}}}
.lateral-usu .avatar{{color:{_texto_sobre(destaque_nav)}}}
.marca-logo{{background:#fff;border-radius:8px;padding:4px 8px;max-height:52px;max-width:190px;object-fit:contain}}
.topo-cel .marca-logo{{max-height:38px;max-width:150px}}
.gr-kpi.destaque .n{{color:{destaque_nav}}}
html[data-tema=escuro] .gr-kpi.destaque{{background:linear-gradient(135deg,{_misturar(pri, '#ffffff', .15)} 0%,{pri} 55%,{_misturar(pri, '#000000', .12)} 100%);border-color:{pri};color:{txt_pri};box-shadow:none}}
html[data-tema=escuro] .gr-kpi.destaque .n{{color:{txt_pri}}}
html[data-tema=escuro] .gr-kpi.destaque .l,html[data-tema=escuro] .gr-kpi.destaque .mut,html[data-tema=escuro] .gr-kpi.destaque .gr-mini{{color:{txt_pri};opacity:.85}}
html[data-tema=escuro] .seg input:checked+label,html[data-tema=escuro] .tag.in,html[data-tema=escuro] .cad-ico,html[data-tema=escuro] .matriz th.destaque{{background:{_misturar(pri, '#121212', .75)};color:{_misturar(pri, '#ffffff', .45)}}}
.matriz th.destaque{{background:{_misturar(pri, '#ffffff', .9)}}}
.so-impressao.cliente{{display:none}}
@media print{{.so-impressao.cliente{{display:flex;align-items:center;gap:16px;width:100%}}.so-impressao.cliente img{{height:56px;width:auto;max-width:240px;object-fit:contain}}}}
"""
    resp = make_response(css)
    resp.headers["Content-Type"] = "text/css; charset=utf-8"
    return resp


def _salvar_imagem_ident(arquivo, tipo):
    """Valida (PNG/JPG até 2 MB) e grava o logo/ícone. Retorna mensagem de erro ou None."""
    if not arquivo or not arquivo.filename:
        return None
    conteudo = arquivo.read(2 * 1024 * 1024 + 1)
    if len(conteudo) > 2 * 1024 * 1024:
        return "A imagem deve ter no máximo 2 MB."
    ext = next((e for m, e in _TIPOS_IMG.items() if conteudo.startswith(m)), None)
    if not ext:
        return "Envie a imagem em PNG ou JPG."
    os.makedirs(IDENT_DIR, exist_ok=True)
    for e in ("png", "jpg"):
        antigo = os.path.join(IDENT_DIR, f"{tipo}.{e}")
        if os.path.exists(antigo):
            os.remove(antigo)
    with open(os.path.join(IDENT_DIR, f"{tipo}.{ext}"), "wb") as f:
        f.write(conteudo)
    return None


def _ler_form_identidade(erros):
    valores = {k: request.form.get(k, "").strip()[:200] for k, *_ in IDENT_CAMPOS}
    for k, rot, obrig, _ in IDENT_CAMPOS:
        if obrig and not valores[k]:
            erros.append(f"Preencha: {rot}.")
    for k in ("ident_cor_pri", "ident_cor_menu"):
        cor = request.form.get(k, "").strip()
        if not _RE_COR.match(cor):
            erros.append("Cor inválida.")
        valores[k] = cor.lower()
    return valores


def _requisicao_local():
    """Só aceita pedidos feitos no próprio computador do sistema (nunca pelo túnel nem pela rede)."""
    orig = request.environ.get("werkzeug.proxy_fix.orig", {})
    bruto = orig.get("REMOTE_ADDR", request.environ.get("REMOTE_ADDR"))
    host = (orig.get("HTTP_HOST") or request.environ.get("HTTP_HOST") or "").rsplit(":", 1)[0].lower()
    # O túnel dos celulares (Tailscale) chega de 127.0.0.1, mas com o endereço .ts.net: por isso o Host também é conferido
    return (bruto in ("127.0.0.1", "::1") and host in ("localhost", "127.0.0.1", "[::1]")
            and not request.headers.get("X-Forwarded-For") and not request.headers.get("X-Forwarded-Host"))


_assistente_ok = {"v": False}


def assistente_pendente():
    if not CLIENTES or _assistente_ok["v"]:
        return False
    if cfg("assistente_ok") == "1":
        _assistente_ok["v"] = True
        return False
    return True


@app.before_request
def exigir_assistente():
    if assistente_pendente() and request.endpoint not in (
            "static", "assistente", "identidade_arquivo", "identidade_css", "manifest"):
        return redirect(url_for("assistente"))


@app.route("/configuracao-inicial", methods=["GET", "POST"])
def assistente():
    if not assistente_pendente():
        return redirect(url_for("inicio"))
    if not _requisicao_local():
        return render_template("erro.html", titulo="Configuração inicial pendente",
                               msg=f"Conclua a configuração inicial no computador onde o sistema foi instalado, "
                                   f"abrindo http://localhost:{os.environ.get('FROTA_PORTA', PORTA_PADRAO)}"), 403
    db = get_db()
    erros = []
    if request.method == "POST":
        valores = _ler_form_identidade(erros)
        adm_nome = request.form.get("adm_nome", "").strip()
        adm_login = request.form.get("adm_login", "").strip().lower()
        senha, senha2 = request.form.get("adm_senha", ""), request.form.get("adm_senha2", "")
        km, dias = request.form.get("antecedencia_km", "300").strip(), request.form.get("antecedencia_dias", "15").strip()
        adm = db.execute("SELECT * FROM usuarios WHERE perfil = 'admin' ORDER BY login = 'admin' DESC, id LIMIT 1").fetchone()
        if not adm_nome:
            erros.append("Preencha o nome do administrador.")
        if not re.match(r"^[a-z0-9._-]{3,30}$", adm_login):
            erros.append("Usuário do administrador: de 3 a 30 letras minúsculas, números, ponto ou traço (sem espaços).")
        elif db.execute("SELECT 1 FROM usuarios WHERE login = ? AND id != ?", (adm_login, adm["id"] if adm else 0)).fetchone():
            erros.append("Já existe um usuário com esse login.")
        if len(senha) < 8:
            erros.append("A senha do administrador deve ter pelo menos 8 caracteres.")
        elif senha != senha2:
            erros.append("A confirmação da senha não confere.")
        elif senha.lower() in ("admin123", "12345678", "senha123", adm_login):
            erros.append("Escolha uma senha mais segura.")
        if not (km.isdigit() and 50 <= int(km) <= 5000) or not (dias.isdigit() and 1 <= int(dias) <= 90):
            erros.append("Antecedência dos alertas inválida (50 a 5.000 km e 1 a 90 dias).")
        if not request.files.get("logo") or not request.files["logo"].filename:
            if not _arquivo_ident("logo"):
                erros.append("Envie o logo da empresa.")
        if not erros:
            for campo in ("logo", "icone"):
                erro = _salvar_imagem_ident(request.files.get(campo), campo)
                if erro:
                    erros.append(f"{'Logo' if campo == 'logo' else 'Ícone'}: {erro}")
        if not erros:
            for k, v in valores.items():
                db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)", (k, v))
            for k, v in (("empresa", valores["ident_nome"]), ("antecedencia_km", km), ("antecedencia_dias", dias),
                         ("assistente_ok", "1")):
                db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)", (k, v))
            hash_ = generate_password_hash(senha)
            if adm:
                db.execute("UPDATE usuarios SET nome = ?, login = ?, senha_hash = ?, trocar_senha = 0, ativo = 1 WHERE id = ?",
                           (adm_nome, adm_login, hash_, adm["id"]))
                uid = adm["id"]
            else:
                uid = db.execute("INSERT INTO usuarios (nome, login, senha_hash, perfil) VALUES (?,?,?, 'admin')",
                                 (adm_nome, adm_login, hash_)).lastrowid
            db.commit()
            _assistente_ok["v"] = True
            session.clear()
            session["uid"] = uid
            session.permanent = True
            flash(f"Tudo pronto! Bem-vindo(a) ao sistema da {valores['ident_nome']}.", "ok")
            return redirect(url_for("inicio"))
    f = request.form if request.method == "POST" else {}
    return render_template("assistente.html", campos=IDENT_CAMPOS, f=f, erros=erros,
                           cor_pri=f.get("ident_cor_pri") or COR_PRI_PADRAO, cor_menu=f.get("ident_cor_menu") or COR_MENU_PADRAO,
                           km=f.get("antecedencia_km") or cfg("antecedencia_km") or "300",
                           dias=f.get("antecedencia_dias") or cfg("antecedencia_dias") or "15",
                           tem_logo=bool(_arquivo_ident("logo")))


@app.route("/identidade-empresa", methods=["GET", "POST"])
@login_required("admin")
def identidade_editar():
    if not CLIENTES:
        abort(404)
    erros = []
    if request.method == "POST":
        valores = _ler_form_identidade(erros)
        if not erros:
            for campo in ("logo", "icone"):
                erro = _salvar_imagem_ident(request.files.get(campo), campo)
                if erro:
                    erros.append(f"{'Logo' if campo == 'logo' else 'Ícone'}: {erro}")
        if request.form.get("remover_icone") and not erros:
            p = _arquivo_ident("icone")
            if p:
                os.remove(p)
        if not erros:
            db = get_db()
            for k, v in valores.items():
                db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)", (k, v))
            db.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('empresa', ?)", (valores["ident_nome"],))
            db.commit()
            flash("Identidade da empresa salva.", "ok")
            return redirect(url_for("identidade_editar"))
        for e in erros:
            flash(e, "erro")
    i = identidade()
    f = request.form if request.method == "POST" else {**i["dados"], "ident_cor_pri": cfg("ident_cor_pri") or COR_PRI_PADRAO,
                                                         "ident_cor_menu": i["cor_menu"]}
    return render_template("identidade.html", campos=IDENT_CAMPOS, f=f)


# --------------------------------------------------------------------------- #
# PWA (instalar no celular)
# --------------------------------------------------------------------------- #
@app.route("/manifest.webmanifest")
def manifest():
    if CLIENTES:
        i = identidade()
        return jsonify({"name": i["nome"], "short_name": i["nome"][:24], "start_url": "/", "display": "standalone",
                        "background_color": "#ffffff", "theme_color": i["cor_menu"],
                        "icons": [{"src": i["icone_192"], "sizes": "192x192", "type": "image/png"},
                                  {"src": i["icone_512"], "sizes": "512x512", "type": "image/png"}]})
    return jsonify({
        "name": "CMSeg Frota", "short_name": "CMSeg Frota", "start_url": "/", "display": "standalone",
        "background_color": "#ffffff", "theme_color": "#1a1a1a",
        "icons": [
            {"src": url_for("static", filename="icone-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": url_for("static", filename="icone-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": url_for("static", filename="icone-maskable-512.png"), "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
    })


@app.errorhandler(403)
def proibido(_e):
    return render_template("erro.html", titulo="Acesso negado",
                           msg="Seu perfil não tem permissão para acessar esta página."), 403


@app.errorhandler(404)
def nao_encontrado(_e):
    return render_template("erro.html", titulo="Não encontrado", msg="A página ou registro não existe."), 404


@app.errorhandler(400)
def requisicao_invalida(e):
    return render_template("erro.html", titulo="Requisição inválida", msg=e.description), 400


init_db()

if __name__ == "__main__":
    import socket

    porta = int(os.environ.get("FROTA_PORTA", PORTA_PADRAO))
    host = os.environ.get("FROTA_HOST", "0.0.0.0")
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        ip = "IP-DESTA-MAQUINA"
    print("=" * 60)
    print(" SISTEMA DE FROTAS em execução")
    print(f" Neste computador:  http://localhost:{porta}")
    print(f" Nos celulares (mesma rede Wi-Fi):  http://{ip}:{porta}")
    print(f" Banco de dados: {DB_PATH}")
    print(" Acesso pela internet: configure o túnel (veja ACESSO_REMOTO.md)")
    print("=" * 60)
    try:
        from waitress import serve
        serve(app, host=host, port=porta, threads=8)
    except ImportError:
        app.run(host=host, port=porta)
