"""Confere o SHA-256 de todas as evidencias.  docker compose exec receptor python verificar.py"""
import hashlib
import os
from pathlib import Path

import mysql.connector as mc

db = mc.connect(host="mysql", user="app_writer", password=os.environ["DB_WRITER_PASS"], database="seguranca")
cur = db.cursor()
cur.execute("SELECT caminho, sha256 FROM evidencias")
ok = alt = aus = 0
for caminho, h in cur.fetchall():
    p = Path("/evidencias") / caminho
    if not p.exists():
        aus += 1; print("AUSENTE ", caminho); continue
    if h and hashlib.sha256(p.read_bytes()).hexdigest() == h:
        ok += 1
    else:
        alt += 1; print("ALTERADO", caminho)
print(f"integros={ok} alterados={alt} ausentes={aus}")
