"""
MODULO 3 - Registrar e disponibilizar (receptor)
Grava ocorrencias, acoes, notificacoes e evidencias (com SHA-256) no MySQL.
Se o banco cair, ou uma acao chegar antes da deteccao, a mensagem vai para uma fila SQLite
local e e reenviada. O evento_uid unico evita duplicidade.
"""
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

import mysql.connector as mc

from comum.mqtt_util import conectar, criar_cliente

logging.basicConfig(level=logging.INFO, format="%(asctime)s [receptor] %(message)s")
EVID = Path("/evidencias").resolve()
DIAS = {"alto": 180, "medio": 60, "baixo": 30}
TOPICOS = ["seguranca/deteccao", "seguranca/evidencia", "seguranca/acao", "seguranca/notificacao"]

buf = sqlite3.connect("/data/buffer.db", check_same_thread=False)
buf.execute("CREATE TABLE IF NOT EXISTS fila (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "topico TEXT, payload TEXT, tentativas INTEGER DEFAULT 0)")
lock = threading.Lock()


def conectar_db():
    return mc.connect(host="mysql", user="app_writer", password=os.environ["DB_WRITER_PASS"],
                      database="seguranca", connection_timeout=5)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def inserir_evidencia(cur, oid, tipo, rel, risco, tent):
    p = (EVID / rel).resolve()
    if EVID not in p.parents:
        raise ValueError(f"caminho fora da pasta de evidencias: {rel}")
    if p.exists():
        mb, h = round(p.stat().st_size / 1048576, 3), sha256(p)
    elif tent >= 3:
        logging.error("evidencia ausente, registrando sem hash: %s", rel)
        mb = h = None
    else:
        raise FileNotFoundError(rel)
    cur.execute("INSERT INTO evidencias (ocorrencia_id, tipo, caminho, tamanho_mb, sha256, retencao_ate) "
                "VALUES (%s,%s,%s,%s,%s,CURDATE() + INTERVAL %s DAY)",
                (oid, tipo, rel, mb, h, DIAS.get(risco, 30)))


def processar(topico, ev, tent):
    db = conectar_db()
    cur = db.cursor()
    try:
        if topico == "seguranca/deteccao":
            cur.execute("INSERT INTO ocorrencias (evento_uid, data_hora, dispositivo, localizacao, tipo, "
                        "risco, nivel, motivo) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (ev["uid"], ev["ts"], ev["dispositivo"], ev["local"], ev["tipo"], ev["risco"],
                         ev.get("nivel", 0), (ev.get("motivo") or "")[:120]))
            oid = cur.lastrowid
            if ev.get("imagem"):
                inserir_evidencia(cur, oid, "imagem", ev["imagem"], ev["risco"], tent)
            if ev.get("pub_ts"):
                cur.execute("UPDATE ocorrencias SET latencia_ms=%s WHERE id=%s",
                            (int((time.time() - ev["pub_ts"]) * 1000), oid))
        else:
            cur.execute("SELECT id, risco FROM ocorrencias WHERE evento_uid=%s", (ev["uid"],))
            r = cur.fetchone()
            if not r:
                raise LookupError("ocorrencia ainda nao registrada")
            oid, risco = r
            if topico == "seguranca/evidencia":
                inserir_evidencia(cur, oid, ev["tipo"], ev["caminho"], risco, tent)
            elif topico == "seguranca/acao":
                cur.execute("INSERT INTO acoes (ocorrencia_id, data_hora, acao, status) VALUES (%s,%s,%s,%s)",
                            (oid, ev["ts"], ev["acao"], ev["status"]))
            else:
                cur.execute("INSERT INTO notificacoes (ocorrencia_id, data_hora, canal, destino, status) "
                            "VALUES (%s,%s,%s,%s,%s)",
                            (oid, ev["ts"], ev["canal"], ev["destino"], ev["status"]))
        db.commit()
    finally:
        cur.close()
        db.close()


def tentar(topico, ev, tent=0):
    try:
        processar(topico, ev, tent)
        logging.info("gravado %s %s", topico.split("/")[-1], str(ev.get("uid"))[:8])
        return True
    except mc.IntegrityError:
        logging.info("duplicada ignorada %s", str(ev.get("uid"))[:8])
        return True
    except ValueError as e:
        logging.error("descartada: %s", e)
        return True
    except Exception as e:
        logging.warning("falha, mantida na fila local: %s", e)
        return False


def on_message(cli, u, msg):
    try:
        ev = json.loads(msg.payload)
    except ValueError:
        logging.error("payload invalido em %s", msg.topic)
        return
    if not tentar(msg.topic, ev):
        with lock:
            buf.execute("INSERT INTO fila (topico, payload) VALUES (?,?)", (msg.topic, msg.payload.decode()))
            buf.commit()


def reenviar():
    while True:
        time.sleep(3)
        with lock:
            for id_, topico, payload, tent in buf.execute(
                    "SELECT id, topico, payload, tentativas FROM fila ORDER BY id").fetchall():
                if tentar(topico, json.loads(payload), tent) or tent >= 200:
                    buf.execute("DELETE FROM fila WHERE id=?", (id_,))
                else:
                    buf.execute("UPDATE fila SET tentativas=tentativas+1 WHERE id=?", (id_,))
            buf.commit()


def on_connect(cli, u, flags, rc, props):
    logging.info("MQTT conectado: %s", rc)
    cli.subscribe([(t, 1) for t in TOPICOS])


c = criar_cliente("receptor", "receptor", os.environ["MQTT_PASS_RECEPTOR"], persistente=True)
c.on_connect, c.on_message = on_connect, on_message
threading.Thread(target=reenviar, daemon=True).start()
conectar(c)
c.loop_forever(retry_first_connection=True)
