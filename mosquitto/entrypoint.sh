#!/bin/sh
# Gera o arquivo de senhas a partir das variaveis de ambiente e inicia o broker.
set -e
PW=/mosquitto/passwd
rm -f "$PW"
primeiro=1
for par in \
  "deteccao:$MQTT_PASS_DETECCAO" "reacao:$MQTT_PASS_REACAO" "esp32:$MQTT_PASS_ESP32" \
  "receptor:$MQTT_PASS_RECEPTOR" "api:$MQTT_PASS_API" "emulador:$MQTT_PASS_EMULADOR" \
  "ha:$MQTT_PASS_HA"; do
  u="${par%%:*}"; s="${par#*:}"
  if [ "$primeiro" = 1 ]; then mosquitto_passwd -c -b "$PW" "$u" "$s"; primeiro=0
  else mosquitto_passwd -b "$PW" "$u" "$s"; fi
done
chown mosquitto:mosquitto "$PW" /mosquitto/data 2>/dev/null || true
chmod 600 "$PW"
exec mosquitto -c /etc/mosquitto-sim/mosquitto.conf
