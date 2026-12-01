#!/bin/bash
mysql -uroot -p"$MYSQL_ROOT_PASSWORD" seguranca <<SQL
CREATE USER 'app_writer'@'%' IDENTIFIED WITH mysql_native_password BY '$DB_WRITER_PASS';
GRANT SELECT, INSERT, UPDATE ON seguranca.* TO 'app_writer'@'%';
CREATE USER 'app_reader'@'%' IDENTIFIED WITH mysql_native_password BY '$DB_READER_PASS';
GRANT SELECT ON seguranca.* TO 'app_reader'@'%';
CREATE USER 'app_api'@'%' IDENTIFIED WITH mysql_native_password BY '$DB_API_PASS';
GRANT SELECT ON seguranca.* TO 'app_api'@'%';
GRANT INSERT ON seguranca.log_acesso TO 'app_api'@'%';
SQL
