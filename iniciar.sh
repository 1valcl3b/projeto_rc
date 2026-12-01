#!/usr/bin/env bash
# Prepara pastas, gera .env com senhas aleatorias e sobe tudo.
set -e
cd "$(dirname "$0")"
mkdir -p videos dados/db dados/evidencias dados/buffer dados/modelos dados/backup dados/asterisk dados/live
chmod +x mysql/init/02_usuarios.sh scripts/*.sh 2>/dev/null || true
if [ ! -f .env ]; then
  g() { openssl rand -hex 12; }
  cat > .env <<EOT
TZ=America/Fortaleza
DB_ROOT_PASS=$(g)
DB_WRITER_PASS=$(g)
DB_READER_PASS=$(g)
DB_API_PASS=$(g)
MQTT_PASS_DETECCAO=$(g)
MQTT_PASS_REACAO=$(g)
MQTT_PASS_ESP32=$(g)
MQTT_PASS_RECEPTOR=$(g)
MQTT_PASS_API=$(g)
MQTT_PASS_EMULADOR=$(g)
MQTT_PASS_HA=$(g)
API_TOKEN=$(g)
EOT
  chmod 600 .env
  echo ">> .env criado."
fi
docker compose up -d --build
echo
echo "Dashboard: http://localhost:8000   (token: $(grep API_TOKEN .env | cut -d= -f2))"
