CREATE TABLE ocorrencias (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  evento_uid CHAR(36) NOT NULL UNIQUE,
  data_hora DATETIME(3) NOT NULL,
  dispositivo VARCHAR(60) NOT NULL,
  localizacao VARCHAR(60),
  tipo ENUM('pessoa','animal','ambiental') NOT NULL,
  risco ENUM('baixo','medio','alto') NOT NULL,
  nivel TINYINT NOT NULL DEFAULT 0,
  motivo VARCHAR(120) NULL,
  latencia_ms INT NULL,
  INDEX idx_data (data_hora),
  INDEX idx_tipo_risco (tipo, risco)
) ENGINE=InnoDB;

CREATE TABLE acoes (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  ocorrencia_id BIGINT NOT NULL,
  data_hora DATETIME(3) NOT NULL,
  acao ENUM('iluminacao','sirene','advertencia','chamada_preparada','chamada_sip','outra') NOT NULL,
  status ENUM('executada','falhou') NOT NULL,
  UNIQUE KEY uq_acao (ocorrencia_id, acao, data_hora),
  FOREIGN KEY (ocorrencia_id) REFERENCES ocorrencias(id)
) ENGINE=InnoDB;

CREATE TABLE notificacoes (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  ocorrencia_id BIGINT NOT NULL,
  data_hora DATETIME(3) NOT NULL,
  canal VARCHAR(30), destino VARCHAR(60), status VARCHAR(20),
  UNIQUE KEY uq_notif (ocorrencia_id, canal, data_hora),
  FOREIGN KEY (ocorrencia_id) REFERENCES ocorrencias(id)
) ENGINE=InnoDB;

CREATE TABLE evidencias (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  ocorrencia_id BIGINT NOT NULL,
  tipo ENUM('imagem','video') NOT NULL,
  caminho VARCHAR(255) NOT NULL,
  tamanho_mb DECIMAL(10,3),
  sha256 CHAR(64),
  retencao_ate DATE,
  UNIQUE KEY uq_evid (ocorrencia_id, caminho),
  FOREIGN KEY (ocorrencia_id) REFERENCES ocorrencias(id)
) ENGINE=InnoDB;

CREATE TABLE log_acesso (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  data_hora DATETIME NOT NULL,
  usuario VARCHAR(40), recurso VARCHAR(120), ip VARCHAR(45)
) ENGINE=InnoDB;
