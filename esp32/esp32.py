"""ESP32 virtual: recebe comandos MQTT (luz, sirene, alto-falante) e informa o estado."""
import json
import logging
import os
import threading

from comum.mqtt_util import agora_str, conectar, criar_cliente, publicar

logging.basicConfig(level=logging.INFO, format="%(asctime)s [esp32] %(message)s")
estado = {"luz_externa": "off", "sirene": "off", "alto_falante": "ocioso", "ultima_mensagem": ""}
c = criar_cliente("esp32", "esp32", os.environ["MQTT_PASS_ESP32"], persistente=True)


def informar():
    publicar(c, "seguranca/atuadores/estado", {**estado, "ts": agora_str()}, retain=True)


def on_connect(cli, u, flags, rc, props):
    logging.info("conectado ao broker (%s)", rc)
    cli.subscribe("seguranca/atuadores/cmd", qos=1)
    informar()


def ocioso():
    estado["alto_falante"] = "ocioso"
    informar()


def on_message(cli, u, msg):
    try:
        cmd = json.loads(msg.payload)
        disp, acao = cmd["dispositivo"], cmd["comando"]
        if disp in ("luz_externa", "sirene"):
            estado[disp] = acao
            logging.info("%s -> %s", disp.upper(), acao.upper())
        elif disp == "alto_falante" and acao == "tocar":
            estado["alto_falante"], estado["ultima_mensagem"] = "tocando", cmd.get("texto", "")
            logging.info("ALTO-FALANTE (TTS): %s", estado["ultima_mensagem"])
            threading.Timer(8, ocioso).start()
        informar()
    except Exception:
        logging.exception("comando invalido")


c.on_connect, c.on_message = on_connect, on_message
conectar(c)
c.loop_forever(retry_first_connection=True)
