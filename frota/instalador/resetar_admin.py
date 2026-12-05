"""Redefine o acesso do administrador para admin / admin123 (troca obrigatória no próximo login)."""
import os
import sqlite3
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import app as A  # noqa: E402  (lê configuracao.txt e localiza o banco de dados)
from werkzeug.security import generate_password_hash  # noqa: E402

db = sqlite3.connect(A.DB_PATH)
hash_ = generate_password_hash("admin123")
if db.execute("SELECT 1 FROM usuarios WHERE login = 'admin'").fetchone():
    db.execute("UPDATE usuarios SET senha_hash = ?, ativo = 1, perfil = 'admin', trocar_senha = 1 WHERE login = 'admin'",
               (hash_,))
else:
    db.execute("INSERT INTO usuarios (nome, login, senha_hash, perfil, trocar_senha) VALUES (?,?,?,?,1)",
               ("Administrador", "admin", hash_, "admin"))
db.commit()
db.close()
print("OK: usuario 'admin' com senha 'admin123' (sera pedida uma nova senha no login).")
print("Banco de dados:", A.DB_PATH)
