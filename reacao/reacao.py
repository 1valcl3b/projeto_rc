"""
MODULO 2 - Reagir e proteger
Assina seguranca/deteccao, decide as acoes pelo nivel de ameaca e comanda o ESP32 (simulado).
Publica: seguranca/atuadores/cmd, seguranca/acao, seguranca/notificacao, seguranca/estado.
"""
import json
import logging
import os
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from comum.mqtt_util import NIVEIS, NIVEL_DO_RISCO, agora_str, conectar, criar_cliente, publicar

logging.basicConfig(level=logging.INFO, format="%(asctime)s [reacao] %(message)s")

SIRENE_S = float(os.environ.get("SIRENE_DURACAO_S", 30))
NORMALIZAR_S = float(os.environ.get("TEMPO_NORMALIZAR_S", 60))
DESTINO_NOTIF = os.environ.get("DESTINO_NOTIFICACAO", "proprietario")
DESTINO_CHAMADA = os.environ.get("DESTINO_CHAMADA", "1001")
NOTIFY_URL = os.environ.get("NOTIFY_URL", "")
SPOOL = Path("/spool/asterisk")
MSG_ADVERTENCIA = ("Atencao. Esta propriedade esta sendo monitorada e as autoridades foram acionadas. "
                   "Saia imediatamente do local.")


class Reacao:
    def __init__(self):
        self.lock = threading.RLock()
        self.nivel, self.local, self.desde = 0, "-", agora_str()
        self.ultimo_evento, self.luz, self.sirene, self.sirene_ate = 0.0, False, False, 0.0
        self.cooldown = {}
        self.c = criar_cliente("reacao", "reacao", os.environ["MQTT_PASS_REACAO"], persistente=True)
        self.c.on_connect, self.c.on_message = self.on_connect, self.on_message

    # ---------------- MQTT
    def on_connect(self, c, u, flags, rc, props):
        logging.info("MQTT conectado: %s", rc)
        c.subscribe([("seguranca/deteccao", 1), ("seguranca/atuadores/estado", 1)])
        self.discovery()
        self.publicar_estado()

    def on_message(self, c, u, msg):
        try:
            dados = json.loads(msg.payload)
            if msg.topic == "seguranca/deteccao":
                self.tratar(dados)
            else:
                logging.info("ESP32 confirmou estado: %s", dados)
        except Exception:
            logging.exception("erro tratando %s", msg.topic)

    def comando(self, dispositivo, comando, texto=None):
        publicar(self.c, "seguranca/atuadores/cmd",
                 {"dispositivo": dispositivo, "comando": comando, "texto": texto, "ts": agora_str()})

    def registrar(self, uid, acao, status="executada"):
        publicar(self.c, "seguranca/acao", {"uid": uid, "ts": agora_str(), "acao": acao, "status": status})
        logging.info("ACAO %-17s %s (ocorrencia %s)", acao, status, uid[:8])

    def pode(self, chave, segundos):
        agora = time.time()
        if agora - self.cooldown.get(chave, 0) < segundos:
            return False
        self.cooldown[chave] = agora
        return True

    # ---------------- decisao
    def tratar(self, ev):
        nivel = int(ev.get("nivel", NIVEL_DO_RISCO.get(ev.get("risco"), 1)))
        uid = ev["uid"]
        with self.lock:
            agora = time.time()
            if nivel > 0:
                self.ultimo_evento = agora
            if nivel > self.nivel:
                self.nivel, self.desde = nivel, agora_str()
            if nivel >= self.nivel:
                self.local = ev.get("local", "-")
            logging.info("EVENTO nivel %d (%s) %s em %s", nivel, NIVEIS[nivel][0], ev["tipo"], ev.get("local"))

            if nivel >= 2:                                           # Alerta e Ameaca
                if not self.luz:
                    self.comando("luz_externa", "on")
                    self.luz = True
                    self.registrar(uid, "iluminacao")
                if self.pode(f"notif{nivel}", 30):
                    self.notificar(uid, ev, nivel)
                if nivel == 2 and self.pode("chamada_prep", 300):
                    self.chamada(uid, ev, enviar=False)
                    self.registrar(uid, "chamada_preparada")
            if nivel >= 3:                                           # Ameaca
                self.sirene_ate = agora + SIRENE_S
                if not self.sirene:
                    self.comando("sirene", "on")
                    self.sirene = True
                    self.registrar(uid, "sirene")
                if self.pode("advertencia", 20):
                    self.comando("alto_falante", "tocar", MSG_ADVERTENCIA)
                    self.registrar(uid, "advertencia")
                if self.pode("chamada", 300):
                    self.chamada(uid, ev, enviar=True)
                    self.registrar(uid, "chamada_sip")
            self.publicar_estado()

    def notificar(self, uid, ev, nivel):
        texto = (f"[{NIVEIS[nivel][0].upper()}] {ev['tipo']} em {ev.get('local')} "
                 f"as {ev['ts']} - {ev.get('motivo', '')}")
        status = "simulada"
        if NOTIFY_URL:
            try:
                req = urllib.request.Request(NOTIFY_URL, data=texto.encode("utf-8"),
                                             headers={"Title": "Seguranca residencial",
                                                      "Priority": "urgent" if nivel >= 3 else "high"})
                urllib.request.urlopen(req, timeout=5)
                status = "enviada"
            except Exception as e:
                logging.warning("notificacao falhou: %s", e)
                status = "falhou"
        logging.info("NOTIFICACAO (%s) -> %s: %s", status, DESTINO_NOTIF, texto)
        publicar(self.c, "seguranca/notificacao",
                 {"uid": uid, "ts": agora_str(), "canal": "push", "destino": DESTINO_NOTIF, "status": status})

    def chamada(self, uid, ev, enviar):
        """Gera um call file do Asterisk. 'preparadas/' = pronta; 'outgoing/' = o Asterisk dispara."""
        pasta = SPOOL / ("outgoing" if enviar else "preparadas")
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / f"alerta_{uid[:8]}.call").write_text(
            f"Channel: PJSIP/{DESTINO_CHAMADA}\nCallerID: Seguranca <1000>\nMaxRetries: 2\n"
            f"RetryTime: 30\nWaitTime: 30\nContext: alerta-seguranca\nExtension: s\nPriority: 1\n"
            f"Setvar: MENSAGEM=Alerta de seguranca em {ev.get('local')}. Tipo {ev['tipo']}.\n")
        logging.info("CHAMADA %s para %s", "DISPARADA" if enviar else "preparada", DESTINO_CHAMADA)

    # ---------------- estado / normalizacao
    def publicar_estado(self):
        nome, cor = NIVEIS[self.nivel]
        publicar(self.c, "seguranca/estado",
                 {"nivel": self.nivel, "nome": nome, "cor": cor, "local": self.local, "desde": self.desde,
                  "luz_externa": self.luz, "sirene": self.sirene, "atualizado": agora_str()}, retain=True)

    def vigiar(self):
        while True:
            time.sleep(1)
            with self.lock:
                agora, mudou = time.time(), False
                if self.sirene and agora >= self.sirene_ate:
                    self.comando("sirene", "off")
                    self.sirene, mudou = False, True
                if self.nivel > 0 and agora - self.ultimo_evento >= NORMALIZAR_S:
                    logging.info("Sem novos eventos ha %.0fs: voltando ao nivel 0", NORMALIZAR_S)
                    if self.luz:
                        self.comando("luz_externa", "off")
                    if self.sirene:
                        self.comando("sirene", "off")
                    self.nivel, self.luz, self.sirene, self.desde, mudou = 0, False, False, agora_str(), True
                if mudou:
                    self.publicar_estado()

    def discovery(self):
        """Entidades auto-descobertas pelo Home Assistant (opcional)."""
        disp = {"identifiers": ["seguranca_sim"], "name": "Seguranca Residencial"}
        base = {"state_topic": "seguranca/estado", "device": disp}
        cfgs = {
            "homeassistant/sensor/seguranca_nivel/config": {
                **base, "name": "Nivel de ameaca", "unique_id": "seg_nivel",
                "value_template": "{{ value_json.nome }}", "json_attributes_topic": "seguranca/estado"},
            "homeassistant/binary_sensor/seguranca_luz/config": {
                **base, "name": "Luz externa", "unique_id": "seg_luz",
                "value_template": "{{ 'ON' if value_json.luz_externa else 'OFF' }}"},
            "homeassistant/binary_sensor/seguranca_sirene/config": {
                **base, "name": "Sirene", "unique_id": "seg_sirene",
                "value_template": "{{ 'ON' if value_json.sirene else 'OFF' }}"},
        }
        for t, cfg in cfgs.items():
            publicar(self.c, t, cfg, retain=True)

    def rodar(self):
        threading.Thread(target=self.vigiar, daemon=True).start()
        conectar(self.c)
        self.c.loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    Reacao().rodar()
