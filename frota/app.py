"""
Sistema de Gestão de Frotas
- Check list de viaturas (VTR) pelo celular
- Controle de KM rodado
- Manutenções preventivas e corretivas com alertas (pop-up)

Banco de dados: SQLite (arquivo local em ./dados/frota.db)
"""
import csv
import io
import os
import secrets
import shutil
import sqlite3
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, send_file, send_from_directory, session, url_for)
from flask.sessions import SecureCookieSessionInterface
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

VERSAO = "1.0.0"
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

PERFIS = {"admin": "Administrador", "supervisor": "Supervisor", "vigilante": "Vigilante"}
STATUS_VEICULO = ["Ativo", "Em manutenção", "Inativo"]
STATUS_MANUT = ["Aberta", "Em andamento", "Concluída", "Cancelada"]
COMBUSTIVEL = ["Reserva", "1/4", "1/2", "3/4", "Cheio"]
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
    "empresa": "CMSeg",
    "antecedencia_km": "1000",
    "antecedencia_dias": "15",
    "itens_checklist": ITENS_CHECKLIST_PADRAO,
    "gps_obrigatorio": "0",
    "somente_celular": "1",
    "mapa_externo": "0",  # 0 = nenhuma coordenada é enviada a serviços de mapa externos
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
    for k, v in CONFIG_PADRAO.items():
        db.execute("INSERT OR IGNORE INTO config (chave, valor) VALUES (?, ?)", (k, v))
    db.execute("UPDATE config SET valor = 'CMSeg' WHERE chave = 'empresa' AND valor = 'Minha Empresa'")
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


def atualizar_km(db, veiculo_id, km):
    db.execute("UPDATE veiculos SET km_atual = ? WHERE id = ? AND km_atual < ?", (km, veiculo_id, km))


def criar_planos_padrao(db, veiculo_id, km, data_ref):
    for servico, ikm, idias in PLANOS_PADRAO:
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
    ant_km, ant_dias = cfg_int("antecedencia_km", 1000), cfg_int("antecedencia_dias", 15)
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
MSG_SOMENTE_CELULAR = ("Supervisores e vigilantes acessam o sistema somente pelo celular. "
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
    if user["perfil"] == "admin" or cfg("somente_celular") != "1":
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
        "csrf": session["csrf"], "user": g.get("user"), "PERFIS": PERFIS,
        "VERSAO": VERSAO, "empresa": cfg("empresa"), "mapa_externo": cfg("mapa_externo") == "1", "agora_ano": date.today().year, "agora_txt": datetime.now().strftime("%d/%m/%Y %H:%M"), "STATUS_GPS": STATUS_GPS, "link_mapa": link_mapa,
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


GESTAO = ("admin", "supervisor")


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
    db = get_db()
    if g.user["perfil"] == "vigilante":
        meus = db.execute(
            "SELECT c.*, v.prefixo, v.placa FROM checklists c JOIN veiculos v ON v.id = c.veiculo_id "
            "WHERE c.usuario_id = ? ORDER BY c.data_hora DESC LIMIT 15", (g.user["id"],)).fetchall()
        return render_template("inicio_vigilante.html", checklists=meus)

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
    recentes = db.execute(
        "SELECT c.*, v.prefixo, v.placa, u.nome AS usuario FROM checklists c "
        "JOIN veiculos v ON v.id = c.veiculo_id JOIN usuarios u ON u.id = c.usuario_id "
        "ORDER BY c.data_hora DESC LIMIT 10").fetchall()
    return render_template("inicio.html", alertas=alertas, totais=totais, recentes=recentes)


@app.route("/api/alertas")
@login_required()
def api_alertas():
    vid = to_int(request.args.get("veiculo"))
    return jsonify(calcular_alertas(vid))


# --------------------------------------------------------------------------- #
# Veículos
# --------------------------------------------------------------------------- #
@app.route("/veiculos")
@login_required(*GESTAO)
def veiculos():
    db = get_db()
    lista = db.execute("SELECT * FROM veiculos ORDER BY status = 'Inativo', prefixo").fetchall()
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
    }


@app.route("/veiculos/novo", methods=["GET", "POST"])
@login_required("admin")
def veiculo_novo():
    v = _form_veiculo() if request.method == "POST" else {"status": "Ativo", "km_atual": 0}
    if request.method == "POST":
        if not v["prefixo"] or not v["placa"]:
            flash("Informe prefixo e placa.", "erro")
        else:
            db = get_db()
            try:
                cur = db.execute(
                    "INSERT INTO veiculos (prefixo, placa, marca, modelo, ano, cor, km_atual, status, observacoes)"
                    " VALUES (:prefixo,:placa,:marca,:modelo,:ano,:cor,:km_atual,:status,:observacoes)", v)
                if request.form.get("planos_padrao"):
                    criar_planos_padrao(db, cur.lastrowid, v["km_atual"], hoje())
                db.commit()
                flash("Veículo cadastrado. Confira os planos de manutenção preventiva.", "ok")
                return redirect(url_for("veiculo_planos", vid=cur.lastrowid))
            except sqlite3.IntegrityError:
                flash("Já existe um veículo com essa placa.", "erro")
    return render_template("veiculo_form.html", v=v, novo=True, STATUS_VEICULO=STATUS_VEICULO)


@app.route("/veiculos/<int:vid>/editar", methods=["GET", "POST"])
@login_required("admin")
def veiculo_editar(vid):
    db = get_db()
    atual = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone() or abort(404)
    v = dict(atual)
    if request.method == "POST":
        v = _form_veiculo()
        v["id"] = vid
        try:
            db.execute("UPDATE veiculos SET prefixo=:prefixo, placa=:placa, marca=:marca, modelo=:modelo, ano=:ano,"
                       " cor=:cor, km_atual=:km_atual, status=:status, observacoes=:observacoes WHERE id=:id", v)
            db.commit()
            flash("Veículo atualizado.", "ok")
            return redirect(url_for("veiculo_ver", vid=vid))
        except sqlite3.IntegrityError:
            flash("Já existe um veículo com essa placa.", "erro")
    return render_template("veiculo_form.html", v=v, novo=False, STATUS_VEICULO=STATUS_VEICULO)


@app.route("/veiculos/<int:vid>")
@login_required(*GESTAO)
def veiculo_ver(vid):
    db = get_db()
    v = db.execute("SELECT * FROM veiculos WHERE id = ?", (vid,)).fetchone() or abort(404)
    ant_km, ant_dias = cfg_int("antecedencia_km", 1000), cfg_int("antecedencia_dias", 15)
    planos = [{**dict(p), **situacao_plano(p, v["km_atual"], ant_km, ant_dias)} for p in db.execute(
        "SELECT * FROM planos_preventivos WHERE veiculo_id = ? AND ativo = 1 ORDER BY servico", (vid,))]
    checklists = db.execute(
        "SELECT c.*, u.nome AS usuario FROM checklists c JOIN usuarios u ON u.id = c.usuario_id "
        "WHERE c.veiculo_id = ? ORDER BY c.data_hora DESC LIMIT 20", (vid,)).fetchall()
    manuts = db.execute("SELECT * FROM manutencoes WHERE veiculo_id = ? ORDER BY data_abertura DESC, id DESC LIMIT 30",
                        (vid,)).fetchall()
    return render_template("veiculo_ver.html", v=v, planos=planos, checklists=checklists, manuts=manuts)


@app.route("/veiculos/<int:vid>/planos", methods=["GET", "POST"])
@login_required("admin")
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
    return render_template("veiculo_planos.html", v=v, planos=planos, hoje=hoje())


# --------------------------------------------------------------------------- #
# Check list
# --------------------------------------------------------------------------- #
def itens_checklist():
    return [i.strip() for i in cfg("itens_checklist").splitlines() if i.strip()]


@app.route("/checklist/novo", methods=["GET", "POST"])
@login_required()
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
    if g.user["perfil"] == "vigilante":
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
    if g.user["perfil"] == "vigilante" and c["usuario_id"] != g.user["id"]:
        abort(403)
    itens = db.execute("SELECT * FROM checklist_itens WHERE checklist_id = ? ORDER BY id", (cid,)).fetchall()
    fotos = db.execute("SELECT * FROM checklist_fotos WHERE checklist_id = ?", (cid,)).fetchall()
    anterior = db.execute("SELECT km, data_hora FROM checklists WHERE veiculo_id = ? AND data_hora < ? "
                          "ORDER BY data_hora DESC LIMIT 1", (c["veiculo_id"], c["data_hora"])).fetchone()
    return render_template("checklist_ver.html", c=c, itens=itens, fotos=fotos, anterior=anterior)


@app.route("/fotos/<path:nome>")
@login_required()
def foto(nome):
    return send_from_directory(UPLOAD_DIR, nome)


# --------------------------------------------------------------------------- #
# Manutenções
# --------------------------------------------------------------------------- #
@app.route("/manutencoes")
@login_required(*GESTAO)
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
    return render_template("manutencoes.html", lista=lista, veiculos=veics, a=a, status=status,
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
    if not descricao and planos:
        nomes = db.execute("SELECT servico FROM planos_preventivos WHERE id IN (%s)" % ",".join("?" * len(planos)),
                           planos).fetchall()
        descricao = ", ".join(n["servico"] for n in nomes)
    if not descricao:
        flash("Descreva o serviço.", "erro")
        return None
    km = to_int(f.get("km"))
    data_concl = f.get("data_conclusao") or (hoje() if status == "Concluída" else None)
    dados = (vid, tipo, descricao, f.get("data_abertura") or hoje(), data_concl if status == "Concluída" else None,
             km, f.get("oficina", "").strip(), to_float(f.get("custo")), status, f.get("observacoes", "").strip())
    if mid:
        db.execute("UPDATE manutencoes SET veiculo_id=?, tipo=?, descricao=?, data_abertura=?, data_conclusao=?, km=?,"
                   " oficina=?, custo=?, status=?, observacoes=? WHERE id = ?", (*dados, mid))
    else:
        mid = db.execute("INSERT INTO manutencoes (veiculo_id, tipo, descricao, data_abertura, data_conclusao, km, oficina,"
                         " custo, status, observacoes, usuario_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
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
@login_required(*GESTAO)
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
@login_required(*GESTAO)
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
    ant_km, ant_dias = cfg_int("antecedencia_km", 1000), cfg_int("antecedencia_dias", 15)
    planos = {}
    kms = {v["id"]: v["km_atual"] for v in veics}
    for p in db.execute("SELECT * FROM planos_preventivos WHERE ativo = 1 ORDER BY servico"):
        if p["veiculo_id"] in kms:
            s = situacao_plano(p, kms[p["veiculo_id"]], ant_km, ant_dias)
            planos.setdefault(p["veiculo_id"], []).append(
                {"id": p["id"], "servico": p["servico"], "situacao": s["situacao"]})
    return render_template("manutencao_form.html", m=m, sel=sel, veiculos=veics, planos=planos,
                           STATUS_MANUT=STATUS_MANUT)


# --------------------------------------------------------------------------- #
# Relatórios
# --------------------------------------------------------------------------- #
def km_rodado_periodo(de, ate):
    """KM rodado por veículo = maior KM lido no período - última leitura anterior ao período
    (ou a menor leitura do período, se não houver anterior)."""
    db = get_db()
    leituras = ("SELECT veiculo_id, km, substr(data_hora,1,10) AS d FROM checklists "
                "UNION ALL SELECT veiculo_id, km, data_abertura AS d FROM manutencoes WHERE km IS NOT NULL")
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
        rodado = max((fim or 0) - (ini or 0), 0)
        res.append({"id": v["id"], "prefixo": v["prefixo"], "placa": v["placa"], "modelo": v["modelo"],
                    "km_ini": ini, "km_fim": fim, "rodado": rodado, "checklists": nchk[0], "com_problema": nchk[1],
                    "custo_prev": custos[0], "custo_corr": custos[1], "custo_total": custos[0] + custos[1],
                    "custo_km": (custos[0] + custos[1]) / rodado if rodado else None})
    return res


def _periodo():
    de = request.args.get("de") or date.today().replace(day=1).isoformat()
    ate = request.args.get("ate") or hoje()
    return de, ate


@app.route("/relatorios")
@login_required(*GESTAO)
def relatorios():
    de, ate = _periodo()
    linhas = km_rodado_periodo(de, ate)
    tot = {k: sum((l[k] or 0) for l in linhas) for k in ("rodado", "checklists", "com_problema",
                                                         "custo_prev", "custo_corr", "custo_total")}
    return render_template("relatorios.html", linhas=linhas, tot=tot, de=de, ate=ate)


@app.route("/relatorios/csv/<tipo>")
@login_required(*GESTAO)
def relatorio_csv(tipo):
    de, ate = _periodo()
    db = get_db()
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    if tipo == "km":
        w.writerow(["Prefixo", "Placa", "Modelo", "KM inicial", "KM final", "KM rodado", "Check lists",
                    "Check lists c/ problema", "Custo preventiva", "Custo corretiva", "Custo total", "Custo por km"])
        for l in km_rodado_periodo(de, ate):
            w.writerow([l["prefixo"], l["placa"], l["modelo"], l["km_ini"], l["km_fim"], l["rodado"], l["checklists"],
                        l["com_problema"], f"{l['custo_prev']:.2f}".replace(".", ","),
                        f"{l['custo_corr']:.2f}".replace(".", ","), f"{l['custo_total']:.2f}".replace(".", ","),
                        f"{l['custo_km']:.2f}".replace(".", ",") if l["custo_km"] else ""])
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
                    "Custo", "Status"])
        for m in db.execute(
                "SELECT m.*, v.prefixo, v.placa FROM manutencoes m JOIN veiculos v ON v.id=m.veiculo_id"
                " WHERE m.data_abertura BETWEEN ? AND ? OR m.data_conclusao BETWEEN ? AND ? ORDER BY m.data_abertura",
                (de, ate, de, ate)):
            w.writerow([m["id"], m["prefixo"], m["placa"], m["tipo"], m["descricao"].replace("\n", " "),
                        fmt_dt(m["data_abertura"]), fmt_dt(m["data_conclusao"]), m["km"] or "", m["oficina"] or "",
                        f"{m['custo']:.2f}".replace(".", ",") if m["custo"] else "", m["status"]])
    else:
        abort(404)
    data = io.BytesIO(("\ufeff" + out.getvalue()).encode("utf-8"))  # BOM para abrir certo no Excel
    return send_file(data, mimetype="text/csv", as_attachment=True, download_name=f"{tipo}_{de}_a_{ate}.csv")


# --------------------------------------------------------------------------- #
# Usuários e configurações (admin)
# --------------------------------------------------------------------------- #
@app.route("/usuarios", methods=["GET", "POST"])
@login_required("admin")
def usuarios():
    db = get_db()
    if request.method == "POST":
        f = request.form
        acao = f.get("acao")
        uid = to_int(f.get("id"))
        if acao == "criar":
            nome, login_, senha = f.get("nome", "").strip(), f.get("login", "").strip(), f.get("senha", "")
            perfil = f.get("perfil") if f.get("perfil") in PERFIS else "vigilante"
            if not nome or not login_ or len(senha) < SENHA_MIN:
                flash(f"Preencha nome, login e senha (mínimo {SENHA_MIN} caracteres).", "erro")
            else:
                try:
                    db.execute("INSERT INTO usuarios (nome, login, senha_hash, perfil, trocar_senha) VALUES (?,?,?,?,1)",
                               (nome, login_, generate_password_hash(senha), perfil))
                    db.commit()
                    flash(f"Usuário {login_} criado. Ele deverá trocar a senha no primeiro acesso.", "ok")
                except sqlite3.IntegrityError:
                    flash("Esse login já existe.", "erro")
        elif acao == "editar" and uid:
            perfil = f.get("perfil") if f.get("perfil") in PERFIS else "vigilante"
            ativo = 1 if f.get("ativo") else 0
            if uid == g.user["id"] and (perfil != "admin" or not ativo):
                flash("Você não pode remover seu próprio acesso de administrador.", "erro")
            else:
                db.execute("UPDATE usuarios SET nome = ?, perfil = ?, ativo = ? WHERE id = ?",
                           (f.get("nome", "").strip(), perfil, ativo, uid))
                if f.get("senha"):
                    if len(f["senha"]) < SENHA_MIN:
                        flash(f"Senha deve ter ao menos {SENHA_MIN} caracteres.", "erro")
                    else:
                        db.execute("UPDATE usuarios SET senha_hash = ?, trocar_senha = 1 WHERE id = ?",
                                   (generate_password_hash(f["senha"]), uid))
                db.commit()
                flash("Usuário atualizado.", "ok")
        return redirect(url_for("usuarios"))
    lista = db.execute("SELECT * FROM usuarios ORDER BY ativo DESC, nome").fetchall()
    return render_template("usuarios.html", lista=lista)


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
    backups = sorted(os.listdir(BACKUP_DIR), reverse=True)[:15]
    return render_template("configuracoes.html", c={k: cfg(k) for k in CONFIG_PADRAO}, backups=backups,
                           db_path=DB_PATH, backup_dir=BACKUP_DIR, upload_dir=UPLOAD_DIR)


def fazer_backup():
    nome = f"frota_{datetime.now():%Y%m%d_%H%M%S}.db"
    destino = os.path.join(BACKUP_DIR, nome)
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(destino)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    # mantém os 60 backups mais recentes
    for antigo in sorted(os.listdir(BACKUP_DIR), reverse=True)[60:]:
        os.remove(os.path.join(BACKUP_DIR, antigo))
    return nome


@app.route("/backup", methods=["POST"])
@login_required("admin")
def backup():
    nome = fazer_backup()
    flash(f"Backup criado: {nome}", "ok")
    return redirect(url_for("configuracoes"))


@app.route("/backup/<nome>")
@login_required("admin")
def backup_baixar(nome):
    return send_from_directory(BACKUP_DIR, nome, as_attachment=True)


def backup_diario():
    """Cria um backup automático por dia (chamado ao iniciar e a cada requisição de gestor)."""
    prefixo = f"frota_{datetime.now():%Y%m%d}"
    if not any(n.startswith(prefixo) for n in os.listdir(BACKUP_DIR)):
        try:
            fazer_backup()
        except Exception as e:  # noqa: BLE001
            app.logger.warning("Falha no backup automático: %s", e)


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
    if g.get("user") is not None and request.endpoint == "inicio":
        backup_diario()
    return resp


# --------------------------------------------------------------------------- #
# PWA (instalar no celular)
# --------------------------------------------------------------------------- #
@app.route("/manifest.webmanifest")
def manifest():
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

    porta = int(os.environ.get("FROTA_PORTA", "5000"))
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
