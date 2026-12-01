"""Calibra zonas clicando no video.  Rode NO SEU COMPUTADOR (precisa de janela):
     pip install opencv-python
     python scripts/calibrar_zonas.py videos/video01.mp4 [numero_do_quadro]
Clique nos pontos de: 1) zona_alerta  2) zona_restrita  3) linha_perimetro (2 cliques).
ENTER conclui poligono | BACKSPACE desfaz | ESC sai. No fim, copie o JSON para config/cameras.json."""
import json
import sys

import cv2

cap = cv2.VideoCapture(sys.argv[1])
cap.set(cv2.CAP_PROP_POS_FRAMES, int(sys.argv[2]) if len(sys.argv) > 2 else 0)
ok, img = cap.read()
if not ok:
    sys.exit("nao consegui ler o video")
h, w = img.shape[:2]
ETAPAS = [("zona_alerta", False, (0, 165, 255)), ("zona_restrita", False, (0, 0, 255)),
          ("linha_perimetro", True, (255, 0, 255))]
pts, pronto, e = [], {}, 0


def clique(ev, x, y, flags, p):
    if ev == cv2.EVENT_LBUTTONDOWN and e < 3:
        pts.append((x, y))


cv2.namedWindow("calibrar")
cv2.setMouseCallback("calibrar", clique)
while e < 3:
    nome, linha, cor = ETAPAS[e]
    vis = img.copy()
    for n, p in pronto.items():
        c = next(x[2] for x in ETAPAS if x[0] == n)
        cv2.polylines(vis, [__import__("numpy").array([(int(a * w), int(b * h)) for a, b in p])], not n.startswith("linha"), c, 2)
    for q in pts:
        cv2.circle(vis, q, 4, cor, -1)
    if len(pts) > 1:
        cv2.polylines(vis, [__import__("numpy").array(pts)], not linha, cor, 2)
    cv2.putText(vis, f"{nome}: clique ({'2 pontos' if linha else 'ENTER conclui'})", (15, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, cor, 2)
    cv2.imshow("calibrar", vis)
    k = cv2.waitKey(30) & 0xFF
    if k == 27:
        sys.exit()
    if k == 8 and pts:
        pts.pop()
    if (k == 13 and len(pts) >= 3 and not linha) or (linha and len(pts) == 2):
        pronto[nome] = [[round(x / w, 3), round(y / h, 3)] for x, y in pts]
        pts, e = [], e + 1
cv2.destroyAllWindows()
print(json.dumps(pronto, indent=2))
