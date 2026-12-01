"""
MODULO 1 - Detectar e identificar
Le videos (ou streams RTSP), detecta pessoas/animais com YOLO, rastreia com ByteTrack,
avalia zona/linha/permanencia e publica ocorrencias via MQTT.

Niveis: 0 ambiental | 1 pessoa/animal visto | 2 pessoa na zona de alerta ou permanencia
        3 pessoa cruzou a linha / zona restrita / ficou tempo demais na zona de alerta
"""
import json
import logging
import os
import subprocess
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

from comum.mqtt_util import RISCO, agora_str, conectar, criar_cliente, publicar

logging.basicConfig(level=logging.INFO, format="%(asctime)s [deteccao] %(message)s")


def num(nome, padrao):
    return float(os.environ.get(nome, padrao))


PASTA_VIDEOS = Path(os.environ.get("PASTA_VIDEOS", "/videos"))
PASTA_EVID = Path("/evidencias")
LIVE = Path("/live")                       # quadro anotado + estado, lidos pela API (video ao vivo)
HOLD_PRESENCA_S = 2.0                      # mantem a luz vermelha por 2 s apos a ultima deteccao
ARQ_CONFIG = Path(os.environ.get("ARQ_CONFIG", "/config/cameras.json"))
MODELO = os.environ.get("MODELO", "/modelos/yolo26n.pt")
CONF = num("CONFIANCA_MINIMA", 0.30)
CONFIRMA = int(num("QUADROS_PARA_CONFIRMAR", 2))
SKIP = max(1, int(num("PULAR_QUADROS", 2)))
T_ALERTA = num("PERMANENCIA_ALERTA_S", 20)     # pessoa parada/andando no campo -> nivel 2
T_AMEACA = num("PERMANENCIA_AMEACA_S", 15)     # tempo na zona de alerta -> nivel 3
PRE_S, POS_S = num("CLIPE_ANTES_S", 2), num("CLIPE_DEPOIS_S", 5)
LARGURA = int(num("LARGURA_SAIDA", 960))
REPETIR = os.environ.get("REPETIR_VIDEOS", "true").lower() == "true"
LIMITE_MOVIMENTO = num("LIMITE_MOVIMENTO", 0.02)   # fracao de pixels em movimento
COOLDOWN_AMBIENTAL = num("COOLDOWN_AMBIENTAL_S", 60)

# COCO: 0 pessoa | 14..23 passaro, gato, cachorro, cavalo, ovelha, vaca, elefante, urso, zebra, girafa
IMGSZ = int(num("TAMANHO_IMAGEM", 960))      # maior = enxerga pessoas menores/mais distantes (mais CPU)
DEPURAR = os.environ.get("DEPURAR", "false").lower() == "true"
VEICULOS = {2, 3, 5, 7}                      # carro, moto, onibus, caminhao: so evitam falso "ambiental"
CLASSES = [0] + list(range(14, 24)) + sorted(VEICULOS)

PADRAO = {
    "zona_alerta": [[0, 0.50], [1, 0.50], [1, 0.75], [0, 0.75]],
    "zona_restrita": [[0, 0.75], [1, 0.75], [1, 1], [0, 1]],
    "linha_perimetro": [[0, 0.75], [1, 0.75]],
}


# ----------------------------------------------------------------- geometria
def no_poligono(pt, poly):
    return cv2.pointPolygonTest(np.array(poly, np.float32), (float(pt[0]), float(pt[1])), False) >= 0


def lado(p, a, b):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def cruzou(p0, p1, a, b):
    """True se o segmento p0->p1 atravessa o segmento a-b."""
    if lado(p0, a, b) * lado(p1, a, b) >= 0:
        return False
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = ((p1[0] - a[0]) * dx + (p1[1] - a[1]) * dy) / (dx * dx + dy * dy)
    return 0 <= t <= 1


class Track:
    def __init__(self, tipo, t, pt):
        self.tipo, self.frames, self.t_ini = tipo, 0, t
        self.pos, self.nivel_pub, self.t_alerta, self.ultimo_t = pt, -1, None, t
        self.ultimo_log = -99.0


class Clipe:
    def __init__(self, uid, rel, frames, faltam):
        self.uid, self.rel, self.frames, self.faltam = uid, rel, frames, faltam


# ----------------------------------------------------------------- camera
class Camera(threading.Thread):
    def __init__(self, cfg, mqtt_cli):
        super().__init__(daemon=True, name=cfg["id"])
        self.id, self.local = cfg["id"], cfg.get("local", cfg["id"])
        self.fonte = cfg["fonte"]
        self.arquivo = not self.fonte.startswith(("rtsp://", "http://", "https://"))
        self.alerta = cfg.get("zona_alerta", PADRAO["zona_alerta"])
        self.restrita = cfg.get("zona_restrita", PADRAO["zona_restrita"])
        self.linha = cfg.get("linha_perimetro", PADRAO["linha_perimetro"])
        self.mqtt = mqtt_cli
        self.fps_saida = 10.0
        self.ultima_pessoa = self.ultimo_animal = -99.0
        self.ult_live = 0.0

    # ---- laco principal
    def run(self):
        origem = str(PASTA_VIDEOS / self.fonte) if self.arquivo else self.fonte
        while True:
            cap = cv2.VideoCapture(origem)
            if not cap.isOpened():
                logging.warning("%s: nao abriu %s; nova tentativa em 5s", self.id, origem)
                time.sleep(5)
                continue
            logging.info("%s: processando %s", self.id, origem)
            self.processar(cap)
            cap.release()
            if self.arquivo and not REPETIR:
                logging.info("%s: video terminou", self.id)
                return
            time.sleep(1)

    def processar(self, cap):
        fps = cap.get(cv2.CAP_PROP_FPS)
        fps = fps if 0 < fps <= 120 else 25.0
        self.fps_saida = fps / SKIP
        self.modelo = YOLO(MODELO)                      # 1 modelo por camera (estado do tracker)
        self.tracks, self.clipes = {}, []
        self.ultima_pessoa = self.ultimo_animal = -99.0
        self.buffer = deque(maxlen=max(1, int(PRE_S * self.fps_saida)))
        self.bg = cv2.createBackgroundSubtractorMOG2(history=200, varThreshold=32, detectShadows=True)
        self.n_proc, self.cont_mov, self.ultimo_amb = 0, 0, 0.0
        idx, t0 = 0, time.time()
        while True:
            if idx % SKIP == 0:
                ok, frame = cap.read()
            else:
                ok, frame = cap.grab(), None
            if not ok:
                break
            if frame is not None:
                try:
                    self.quadro(frame, idx / fps)
                except Exception:
                    logging.exception("%s: erro no quadro %d", self.id, idx)
            idx += 1
            if self.arquivo:                            # simula tempo real
                atraso = t0 + idx / fps - time.time()
                if atraso > 0:
                    time.sleep(atraso)

    # ---- processamento de um quadro
    def quadro(self, frame, t):
        h, w = frame.shape[:2]
        r = self.modelo.track(frame, persist=True, tracker="bytetrack.yaml",
                              conf=CONF, classes=CLASSES, imgsz=IMGSZ, verbose=False)[0]
        anot = r.plot()
        novos = []                                      # (tipo, nivel, track_id, motivo)
        nivel_frame, houve_deteccao = 0, r.boxes is not None and len(r.boxes) > 0
        pessoa_agora = animal_agora = False

        if houve_deteccao and r.boxes.id is not None:
            xyxy = r.boxes.xyxy.cpu().numpy()
            cls = r.boxes.cls.int().cpu().tolist()
            ids = r.boxes.id.int().cpu().tolist()
            confs = r.boxes.conf.cpu().tolist()
            for (x1, y1, x2, y2), c, i, cf in zip(xyxy, cls, ids, confs):
                if c in VEICULOS:
                    continue
                pt = (float((x1 + x2) / 2 / w), float(y2 / h))       # "pes" do objeto
                tr = self.tracks.get(i)
                if tr is None:
                    tr = self.tracks[i] = Track("pessoa" if c == 0 else "animal", t, pt)
                tr.frames += 1
                tr.ultimo_t = t
                if tr.frames >= CONFIRMA:
                    nivel, motivo = self.avaliar(tr, pt, t)
                    nivel_frame = max(nivel_frame, nivel)
                    if tr.tipo == "pessoa":
                        pessoa_agora = True
                    else:
                        animal_agora = True
                    if DEPURAR and t - tr.ultimo_log >= 1.0:
                        tr.ultimo_log = t
                        logging.info("%s t=%.1fs id=%d %s pes=(%.2f,%.2f) conf=%.2f -> nivel %d (%s)",
                                     self.id, t, i, tr.tipo, pt[0], pt[1], cf, nivel, motivo)
                    if nivel > tr.nivel_pub:
                        tr.nivel_pub = nivel
                        novos.append((tr.tipo, nivel, i, motivo))
                tr.pos = pt
        for i in [k for k, v in self.tracks.items() if t - v.ultimo_t > 5]:
            del self.tracks[i]

        # movimento ambiental: movimento sem nenhum objeto reconhecido
        frac = self.movimento(frame)
        self.n_proc += 1
        if not houve_deteccao and self.n_proc > 30 and frac > LIMITE_MOVIMENTO:
            self.cont_mov += 1
        else:
            self.cont_mov = 0
        if self.cont_mov >= 5 and time.time() - self.ultimo_amb >= COOLDOWN_AMBIENTAL:
            self.ultimo_amb, self.cont_mov = time.time(), 0
            novos.append(("ambiental", 0, 0, f"movimento sem objeto ({frac:.1%} da imagem)"))

        if pessoa_agora:
            self.ultima_pessoa = t
        if animal_agora:
            self.ultimo_animal = t
        pessoa = t - self.ultima_pessoa < HOLD_PRESENCA_S
        animal = t - self.ultimo_animal < HOLD_PRESENCA_S
        img = self.desenhar(anot, w, h, nivel_frame, pessoa)
        self.publicar_live(img, pessoa, animal, nivel_frame)
        for c in list(self.clipes):
            c.frames.append(img)
            c.faltam -= 1
            if c.faltam <= 0:
                self.clipes.remove(c)
                threading.Thread(target=self.finalizar, args=(c,), daemon=True).start()
        self.buffer.append(img)
        for tipo, nivel, tid, motivo in novos:
            self.emitir(tipo, nivel, tid, motivo, img)

    def avaliar(self, tr, pt, t):
        if tr.tipo == "animal":
            return 1, "animal detectado"
        if cruzou(tr.pos, pt, *self.linha):
            return 3, "cruzou a linha do perimetro"
        if no_poligono(pt, self.restrita):
            return 3, "dentro da zona restrita"
        if no_poligono(pt, self.alerta):
            if tr.t_alerta is None:
                tr.t_alerta = t
            if t - tr.t_alerta >= T_AMEACA:
                return 3, f"permaneceu {T_AMEACA:.0f}s na zona de alerta"
            return 2, "pessoa na zona de alerta (muro/portao)"
        tr.t_alerta = None
        if t - tr.t_ini >= T_ALERTA:
            return 2, f"permanencia superior a {T_ALERTA:.0f}s"
        return 1, "pessoa detectada"

    def movimento(self, frame):
        g = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        mascara = cv2.threshold(self.bg.apply(g), 200, 255, cv2.THRESH_BINARY)[1]   # ignora sombras
        return cv2.countNonZero(mascara) / mascara.size

    def desenhar(self, img, w, h, nivel, pessoa=False):
        if pessoa:
            cv2.rectangle(img, (0, 0), (w - 1, h - 1), (0, 0, 255), 10)
        for poly, cor in ((self.alerta, (0, 165, 255)), (self.restrita, (0, 0, 255))):
            cv2.polylines(img, [(np.array(poly) * [w, h]).astype(np.int32)], True, cor, 2)
        a, b = ((np.array(p) * [w, h]).astype(int).tolist() for p in self.linha)
        cv2.line(img, tuple(a), tuple(b), (255, 0, 255), 2)
        cores = {0: (0, 200, 0), 1: (0, 220, 220), 2: (0, 165, 255), 3: (0, 0, 255)}
        txt = f"{self.id} | nivel {nivel} | {datetime.now():%d/%m/%Y %H:%M:%S}"
        cv2.putText(img, txt, (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 4)
        cv2.putText(img, txt, (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.9, cores[nivel], 2)
        if w > LARGURA:
            img = cv2.resize(img, (LARGURA, int(h * LARGURA / w)))
        return img

    def publicar_live(self, img, pessoa, animal, nivel):
        """Grava o ultimo quadro (JPEG) e o estado da camera de forma atomica para a API."""
        agora = time.time()
        if agora - self.ult_live < 0.08:                 # no maximo ~12 quadros/s
            return
        self.ult_live = agora
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if not ok:
            return
        tmp = LIVE / f".{self.id}.jpg.tmp"
        tmp.write_bytes(jpg.tobytes())
        os.replace(tmp, LIVE / f"{self.id}.jpg")
        tmp = LIVE / f".{self.id}.json.tmp"
        tmp.write_text(json.dumps({"id": self.id, "local": self.local, "pessoa": bool(pessoa),
                                   "animal": bool(animal), "nivel": nivel, "ts_epoch": agora}))
        os.replace(tmp, LIVE / f"{self.id}.json")

    # ---- eventos e evidencias
    def emitir(self, tipo, nivel, track_id, motivo, img):
        uid, agora = str(uuid.uuid4()), datetime.now()
        pasta = agora.strftime("%Y-%m-%d")
        (PASTA_EVID / pasta).mkdir(parents=True, exist_ok=True)
        base = f"{pasta}/{self.id}_{agora:%H%M%S}_{uid[:8]}"
        cv2.imwrite(str(PASTA_EVID / f"{base}.jpg"), img)
        ev = {"uid": uid, "ts": agora_str(), "dispositivo": self.id, "local": self.local,
              "tipo": tipo, "risco": RISCO[nivel], "nivel": nivel, "track_id": track_id,
              "motivo": motivo, "imagem": f"{base}.jpg", "pub_ts": time.time()}
        publicar(self.mqtt, "seguranca/deteccao", ev)
        logging.info("%s: EVENTO nivel=%d tipo=%s (%s)", self.id, nivel, tipo, motivo)
        self.clipes.append(Clipe(uid, f"{base}.mp4", list(self.buffer), max(1, int(POS_S * self.fps_saida))))

    def finalizar(self, c):
        destino = PASTA_EVID / c.rel
        tmp = destino.with_suffix(".tmp.mp4")
        h, w = c.frames[0].shape[:2]
        out = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), self.fps_saida, (w, h))
        for f in c.frames:
            out.write(f)
        out.release()
        try:   # reencoda em H.264 para tocar no navegador
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-c:v", "libx264",
                            "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                            str(destino)], check=True, timeout=180)
            tmp.unlink(missing_ok=True)
        except Exception as e:
            logging.warning("ffmpeg falhou (%s); mantendo mp4v", e)
            tmp.replace(destino)
        publicar(self.mqtt, "seguranca/evidencia",
                 {"uid": c.uid, "tipo": "video", "caminho": c.rel, "ts": agora_str()})
        logging.info("%s: clipe salvo %s", self.id, c.rel)


# ----------------------------------------------------------------- main
def carregar_cameras():
    cams = []
    if ARQ_CONFIG.exists():
        cams = json.loads(ARQ_CONFIG.read_text(encoding="utf-8")).get("cameras", [])
    usados = {c["fonte"] for c in cams}
    for v in sorted(PASTA_VIDEOS.glob("*.mp4")):
        if v.name not in usados:
            cams.append({"id": f"cam-{v.stem}", "fonte": v.name, "local": v.stem})
    validas = []
    for c in cams:
        if c["fonte"].startswith(("rtsp://", "http")) or (PASTA_VIDEOS / c["fonte"]).exists():
            validas.append(c)
        else:
            logging.warning("fonte ausente, ignorando %s (%s)", c["id"], c["fonte"])
    return validas


def main():
    while True:
        cams = carregar_cameras()
        if cams:
            break
        logging.warning("Nenhum video em ./videos. Coloque arquivos .mp4 ali (aguardando...)")
        time.sleep(10)
    Path(MODELO).parent.mkdir(parents=True, exist_ok=True)
    LIVE.mkdir(parents=True, exist_ok=True)
    YOLO(MODELO)                                         # baixa o modelo uma vez, antes das threads
    cli = criar_cliente("deteccao", "deteccao", os.environ["MQTT_PASS_DETECCAO"])
    conectar(cli)
    cli.loop_start()
    threads = [Camera(c, cli) for c in cams]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
