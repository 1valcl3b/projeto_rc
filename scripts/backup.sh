#!/usr/bin/env bash
# ./scripts/backup.sh backup            -> dados/backup/AAAAmmdd-HHMMSS/{banco.sql.gz,evidencias.tar.gz,SHA256SUMS}
# ./scripts/backup.sh restaurar <pasta> -> restaura banco e evidencias a partir do backup
set -e
cd "$(dirname "$0")/.."
case "$1" in
  backup)
    d="dados/backup/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$d"
    docker exec mysql sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction seguranca' | gzip > "$d/banco.sql.gz"
    tar -czf "$d/evidencias.tar.gz" -C dados evidencias
    (cd "$d" && sha256sum * > SHA256SUMS)
    echo "Backup em $d" ;;
  restaurar)
    d="$2"; [ -d "$d" ] || { echo "informe a pasta do backup"; exit 1; }
    (cd "$d" && sha256sum -c SHA256SUMS)
    tar -xzf "$d/evidencias.tar.gz" -C dados
    gunzip -c "$d/banco.sql.gz" | docker exec -i mysql sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" seguranca'
    echo "Restaurado." ;;
  *) echo "uso: $0 backup | restaurar <pasta>"; exit 1 ;;
esac
