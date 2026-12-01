"""MODULO 3 - Disponibilizar: API de consulta (token) + dashboard + video ao vivo + logs."""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import mysql.connector as mc
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse,
                               StreamingResponse)

from comum.mqtt_util import conectar, criar_cliente

TOKEN = os.environ["API_TOKEN"]
EVID = Path("/evidencias").resolve()
LIVE = Path("/live")
ID_OK = re.compile(r"^[\w-]{1,60}$")
estado = {"nivel": 0, "nome": "Normal", "cor": "verde"}
atuadores = {}

SQL_LOGS = """SELECT * FROM (
  SELECT data_hora, 'OCORRENCIA' AS origem, nivel,
         CONCAT('nivel ', nivel, ' | ', tipo, ' | ', IFNULL(localizacao, '-'), ' | ', IFNULL(motivo, '')) AS msg
    FROM ocorrencias
  UNION ALL
  SELECT data_hora, 'ACAO', NULL, CONCAT(acao, ' [', status, '] ocorrencia #', ocorrencia_id) FROM acoes
  UNION ALL
  SELECT data_hora, 'NOTIFICACAO', NULL,
         CONCAT(canal, ' -> ', destino, ' [', status, '] ocorrencia #', ocorrencia_id) FROM notificacoes
) t ORDER BY data_hora DESC LIMIT %s"""


def iniciar_mqtt():
    c = criar_cliente("api", "api", os.environ["MQTT_PASS_API"])

    def on_connect(cli, u, flags, rc, props):
        cli.subscribe([("seguranca/estado", 1), ("seguranca/atuadores/estado", 1)])

    def on_message(cli, u, msg):
        try:
            (estado if msg.topic == "seguranca/estado" else atuadores).update(json.loads(msg.payload))
        except ValueError:
            pass

    c.on_connect, c.on_message = on_connect, on_message
    conectar(c)
    c.loop_forever(retry_first_connection=True)


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=iniciar_mqtt, daemon=True).start()
    yield


app = FastAPI(title="Seguranca - consulta de ocorrencias", lifespan=lifespan)


def db():
    return mc.connect(host="mysql", user="app_api", password=os.environ["DB_API_PASS"],
                      database="seguranca", connection_timeout=5)


def consultar(sql, params=()):
    conn = db()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        conn.close()


def auth(request: Request, authorization: str = Header(None), token: str = Query(None)):
    t = authorization[7:] if authorization and authorization.lower().startswith("bearer ") else token
    if not t or not secrets.compare_digest(t, TOKEN):
        raise HTTPException(401, "token invalido")


def auth_audit(request: Request, authorization: str = Header(None), token: str = Query(None)):
    """Autentica e grava na trilha de auditoria (acessos sensiveis: evidencias, stream, log, verificacao)."""
    auth(request, authorization, token)
    try:
        conn = db()
        conn.cursor().execute("INSERT INTO log_acesso (data_hora, usuario, recurso, ip) VALUES (%s,%s,%s,%s)",
                              (datetime.now(), "api", request.url.path[:120],
                               request.client.host if request.client else None))
        conn.commit()
        conn.close()
    except Exception:
        pass


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")


@app.get("/saude")
def saude():
    return {"ok": True}


@app.get("/api/estado", dependencies=[Depends(auth)])
def get_estado():
    return {"estado": estado, "atuadores": atuadores}


# ---------------------------------------------------------------- video ao vivo
@app.get("/api/cameras", dependencies=[Depends(auth)])
def cameras():
    saida = []
    for f in sorted(LIVE.glob("*.json")):
        try:
            d = json.loads(f.read_text())
            d["idade_s"] = round(time.time() - d.get("ts_epoch", 0), 1)
            saida.append(d)
        except (ValueError, OSError):
            pass
    return saida


@app.get("/api/cameras/{cid}/stream", dependencies=[Depends(auth_audit)])
def stream(cid: str):
    if not ID_OK.match(cid):
        raise HTTPException(400, "id invalido")
    arq = LIVE / f"{cid}.jpg"

    def gerar():
        ultimo = 0.0
        while True:
            try:
                m = arq.stat().st_mtime
                if m != ultimo:
                    ultimo, dados = m, arq.read_bytes()
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                           + str(len(dados)).encode() + b"\r\n\r\n" + dados + b"\r\n")
            except FileNotFoundError:
                pass
            time.sleep(0.08)

    return StreamingResponse(gerar(), media_type="multipart/x-mixed-replace; boundary=frame")


# ---------------------------------------------------------------- logs
@app.get("/api/logs", dependencies=[Depends(auth)])
def logs(limite: int = Query(150, le=2000)):
    return consultar(SQL_LOGS, (limite,))


@app.get("/api/logs/arquivo", dependencies=[Depends(auth_audit)])
def logs_arquivo():
    regs = consultar(SQL_LOGS, (20000,))[::-1]
    agora = datetime.now()
    linhas = ["# Log de eventos - Seguranca Residencial",
              f"# gerado em {agora:%Y-%m-%d %H:%M:%S}", f"# registros: {len(regs)}", ""]
    for r in regs:
        ts = r["data_hora"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        linhas.append(f"[{ts}] {r['origem']:<11} {r['msg']}")
    return PlainTextResponse(
        "\n".join(linhas) + "\n",
        headers={"Content-Disposition": f'attachment; filename="seguranca-{agora:%Y%m%d-%H%M%S}.log"'})


# ---------------------------------------------------------------- ocorrencias
@app.get("/api/ocorrencias", dependencies=[Depends(auth)])
def ocorrencias(limite: int = Query(50, le=500), tipo: str = None, risco: str = None):
    sql, p = "SELECT * FROM ocorrencias WHERE 1=1", []
    if tipo:
        sql += " AND tipo=%s"; p.append(tipo)
    if risco:
        sql += " AND risco=%s"; p.append(risco)
    return consultar(sql + " ORDER BY id DESC LIMIT %s", (*p, limite))


@app.get("/api/ocorrencias/{oid}", dependencies=[Depends(auth)])
def ocorrencia(oid: int):
    o = consultar("SELECT * FROM ocorrencias WHERE id=%s", (oid,))
    if not o:
        raise HTTPException(404, "nao encontrada")
    return {**o[0],
            "acoes": consultar("SELECT * FROM acoes WHERE ocorrencia_id=%s ORDER BY data_hora", (oid,)),
            "notificacoes": consultar("SELECT * FROM notificacoes WHERE ocorrencia_id=%s", (oid,)),
            "evidencias": consultar("SELECT * FROM evidencias WHERE ocorrencia_id=%s", (oid,))}


@app.get("/api/evidencias/{eid}/arquivo", dependencies=[Depends(auth_audit)])
def arquivo(eid: int):
    r = consultar("SELECT caminho, sha256 FROM evidencias WHERE id=%s", (eid,))
    if not r:
        raise HTTPException(404, "nao encontrada")
    p = (EVID / r[0]["caminho"]).resolve()
    if EVID not in p.parents or not p.exists():
        raise HTTPException(404, "arquivo ausente")
    if r[0]["sha256"] and sha(p) != r[0]["sha256"]:
        return JSONResponse({"erro": "integridade violada: hash diferente do registrado"}, status_code=409)
    return FileResponse(p)


@app.get("/api/verificar", dependencies=[Depends(auth_audit)])
def verificar():
    res = {"integros": 0, "alterados": [], "ausentes": []}
    for e in consultar("SELECT caminho, sha256 FROM evidencias"):
        p = EVID / e["caminho"]
        if not p.exists():
            res["ausentes"].append(e["caminho"])
        elif sha(p) == e["sha256"]:
            res["integros"] += 1
        else:
            res["alterados"].append(e["caminho"])
    return res
