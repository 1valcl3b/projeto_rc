"""Emula o modulo 1 sem video: publica eventos sinteticos para testar modulos 2 e 3.
   docker compose --profile teste run --rm emulador [invasao|animal|vegetacao|alerta]"""
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

from comum.mqtt_util import RISCO, agora_str, conectar, criar_cliente, publicar

CENARIOS = {
    "vegetacao": [(0, "ambiental", "movimento da vegetacao")],
    "animal":    [(1, "animal", "animal detectado")],
    "alerta":    [(1, "pessoa", "pessoa detectada"), (2, "pessoa", "pessoa na zona de alerta")],
    "invasao":   [(0, "ambiental", "movimento da vegetacao"), (1, "animal", "animal detectado"),
                  (1, "pessoa", "pessoa detectada"), (2, "pessoa", "pessoa na zona de alerta"),
                  (3, "pessoa", "cruzou a linha do perimetro")],
}
cenario = sys.argv[1] if len(sys.argv) > 1 else "invasao"
c = criar_cliente("emulador", "emulador", os.environ["MQTT_PASS_EMULADOR"])
conectar(c)
c.loop_start()
for nivel, tipo, motivo in CENARIOS[cenario]:
    uid, agora = str(uuid.uuid4()), datetime.now()
    rel = f"{agora:%Y-%m-%d}/emu_{agora:%H%M%S}_{uid[:8]}.jpg"
    (Path("/evidencias") / rel).parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (640, 360), (30, 40, 30))
    ImageDraw.Draw(img).text((20, 20), f"EMULADOR nivel {nivel} | {tipo} | {motivo}\n{agora}", fill=(255, 255, 255))
    img.save(Path("/evidencias") / rel)
    publicar(c, "seguranca/deteccao", {"uid": uid, "ts": agora_str(), "dispositivo": "emulador",
             "local": "Portao frontal", "tipo": tipo, "risco": RISCO[nivel], "nivel": nivel,
             "motivo": motivo, "imagem": rel, "pub_ts": time.time()}).wait_for_publish()
    print(f"publicado: nivel {nivel} {tipo} - {motivo}")
    time.sleep(4)
c.loop_stop()
