import json
import logging
import os
import time
from datetime import datetime

import paho.mqtt.client as mqtt

NIVEIS = {0: ("Normal", "verde"), 1: ("Atencao", "amarelo"),
          2: ("Alerta", "laranja"), 3: ("Ameaca", "vermelho")}
RISCO = {0: "baixo", 1: "baixo", 2: "medio", 3: "alto"}
NIVEL_DO_RISCO = {"baixo": 1, "medio": 2, "alto": 3}


def agora_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def criar_cliente(client_id, usuario, senha, persistente=False):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                    clean_session=not persistente)
    c.username_pw_set(usuario, senha)
    c.reconnect_delay_set(min_delay=1, max_delay=15)
    return c


def conectar(c):
    host = os.environ.get("MQTT_HOST", "mosquitto")
    porta = int(os.environ.get("MQTT_PORT", "1883"))
    while True:
        try:
            c.connect(host, porta, keepalive=30)
            return
        except Exception as e:
            logging.warning("MQTT indisponivel (%s); tentando de novo...", e)
            time.sleep(3)


def publicar(c, topico, dados, qos=1, retain=False):
    return c.publish(topico, json.dumps(dados, ensure_ascii=False), qos=qos, retain=retain)
