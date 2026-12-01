# Simulação – Segurança Residencial Inteligente

Os três módulos do projeto rodando integrados via MQTT, em Docker Compose.

```
videos/*.mp4 ─► [deteccao] ──seguranca/deteccao──►  [reacao] ──seguranca/atuadores/cmd──► [esp32 virtual]
 (ou RTSP)       YOLO+ByteTrack  seguranca/evidencia     │  ├─ seguranca/acao, /notificacao
                 zonas/linha        │                    │  └─ seguranca/estado (retido) ─► dashboard / Home Assistant
                                    ▼                    ▼
                               [receptor] ◄──────────────┘      grava no MySQL + SHA-256 das evidências
                                    │                           (fila SQLite se o banco cair)
                                    ▼
                          MySQL ◄── [api + dashboard :8000]  (token, trilha de auditoria, verificação de hash)
```

## Como rodar
```bash
# 1. coloque 1 ou mais vídeos .mp4 em ./videos  (cada vídeo = uma "câmera")
./iniciar.sh                 # cria .env com senhas aleatórias, builda e sobe tudo
docker compose logs -f deteccao reacao esp32 receptor
```
Dashboard: **http://localhost:8000** (video ao vivo com luz verde/vermelha, ocorrencias, logs e botao "Salvar log (.log)") (token = `API_TOKEN` do `.env`, impresso ao final do `iniciar.sh`).
Na 1ª subida a `deteccao` baixa o modelo (`yolo26n.pt`, guardado em `dados/modelos`). Se essa versão não existir
na sua instalação, defina `MODELO=/modelos/yolo11n.pt` no `.env`.

## Teste sem vídeo (emulador)
```bash
docker compose --profile teste run --rm emulador invasao    # ou: animal | vegetacao | alerta
```

## Regras de classificação (módulo 1)
| Nível | Risco | Condição |
|---|---|---|
| 0 Normal | baixo | movimento sem objeto reconhecido (vegetação), com *cooldown* |
| 1 Atenção | baixo | pessoa confirmada (3 quadros) ou **animal** (animais nunca passam de 1) |
| 2 Alerta | medio | pessoa na `zona_alerta` (muro/portão) ou presente > 20 s |
| 3 Ameaça | alto | pessoa **cruzou a linha**, entrou na `zona_restrita` ou ficou > 15 s na zona de alerta |

Zonas e linha se ajustam por câmera em `config/cameras.json` (coordenadas normalizadas 0–1). Os valores padrão
(faixa em y 0.50–0.75, restrita abaixo de 0.75) quase certamente precisam ser adaptados ao enquadramento dos seus vídeos;
o vídeo de evidência já sai com as zonas desenhadas, o que ajuda a calibrar. Limiares e FPS: variáveis no `.env`
(ex.: `PULAR_QUADROS`, `CONFIANCA_MINIMA`).

## Ações (módulo 2)
- **N2:** luz externa, notificação, chamada Asterisk *preparada* (`dados/asterisk/preparadas/*.call`).
- **N3:** tudo do N2 + sirene (desliga após `SIRENE_DURACAO_S`), mensagem de advertência por TTS no alto-falante, chamada *disparada* (`dados/asterisk/outgoing/*.call`).
- Sem novos eventos por `TEMPO_NORMALIZAR_S` (60 s) o sistema volta ao nível 0.
- Notificação real opcional: `NOTIFY_URL=https://ntfy.sh/seu-topico` no `.env`.

## Contrato MQTT
| Tópico | Quem publica | Campos principais |
|---|---|---|
| `seguranca/deteccao` | deteccao | uid, ts, dispositivo, local, tipo, risco, nivel, motivo, imagem, pub_ts |
| `seguranca/evidencia` | deteccao | uid, tipo=video, caminho (publicado quando o clipe termina) |
| `seguranca/acao` | reacao | uid, ts, acao, status |
| `seguranca/notificacao` | reacao | uid, ts, canal, destino, status |
| `seguranca/estado` (retido) | reacao | nivel, nome, cor, local, luz_externa, sirene |
| `seguranca/atuadores/cmd` / `estado` | reacao / esp32 | dispositivo, comando, texto |

Cada usuário MQTT só publica/assina o que é seu (`mosquitto/acl`).

## Testes de falha e integridade
```bash
docker compose stop mysql                    # banco fora: o receptor guarda na fila SQLite
docker compose start mysql                   # ...e reenvia sozinho; evento_uid evita duplicatas
docker compose exec receptor python verificar.py          # confere SHA-256 (ou botão no dashboard)
echo x >> dados/evidencias/<arquivo>.jpg     # adultera -> verificação acusa "ALTERADO", a API devolve 409
./scripts/backup.sh backup                   # backup (SQL + evidências + SHA256SUMS)
./scripts/backup.sh restaurar dados/backup/<pasta>
docker compose exec mosquitto sh -c 'mosquitto_sub -u receptor -P "$MQTT_PASS_RECEPTOR" -t "seguranca/#" -v'
```
Opcionais: `--profile admin` (Adminer :8080) e `--profile ha` (Home Assistant :8123; adicione a integração MQTT
apontando para `mosquitto:1883`, usuário `ha`; as entidades aparecem por *discovery*).

## Para ir ao projeto real
- **Câmeras RTSP:** em `config/cameras.json` troque `"fonte"` por `rtsp://usuario:senha@192.168.10.11/stream`. A lógica não muda.
- **ESP32 real:** o serviço `esp32` vira firmware que assina `seguranca/atuadores/cmd` e publica em `.../estado`.
- **Asterisk real:** monte `dados/asterisk` em `/var/spool/asterisk` (pasta `outgoing`) e crie o contexto `alerta-seguranca`.
- Em Raspberry Pi, aumente `PULAR_QUADROS` (3–5) e use `yolo26n`.

## O que é simulado / decisões
- Sem TLS no MQTT nem WireGuard (o tutorial do Felipe cobre isso); a rede `cameras` é `internal`, sem saída para a internet.
- A mensagem de voz do nível 3 foi implementada como **advertência legal** ("área monitorada, autoridades acionadas, saia do local"). Não incluí ameaça de violência: além de ilegal, dá responsabilidade criminal ao proprietário.
- Mudanças no esquema do banco em relação ao tutorial: `nivel`, `motivo`, usuário `app_api` (SELECT + INSERT só em `log_acesso`), ações `iluminacao`/`chamada_preparada`, UNIQUE em evidências.
# projeto_rc
