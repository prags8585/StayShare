-- StayShare MySQL schema (main.md Section 7.1). PROTECTED: never edit after Phase 1.
-- New columns/tables go in db/mysql/migrations/<YYYYMMDDHHMM>_<area>_<what>.sql
-- All ids are UUID CHAR(36); times are UTC DATETIME(3); end_date / check_out are EXCLUSIVE.

CREATE DATABASE IF NOT EXISTS stayshare CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE stayshare;

-- --------------------------------------------------------------- owner B (user-service)
CREATE TABLE guests (
  guest_id                  CHAR(36) PRIMARY KEY,
  first_name                VARCHAR(80)  NOT NULL,
  last_name                 VARCHAR(80)  NOT NULL,
  email                     VARCHAR(255) NOT NULL UNIQUE,
  password_hash             VARCHAR(255) NOT NULL,
  phone                     VARCHAR(32),
  location                  VARCHAR(255),
  profile_photo_url         VARCHAR(512),
  preferences               JSON,
  saved_properties_count    INT NOT NULL DEFAULT 0,
  booking_count             INT NOT NULL DEFAULT 0,
  profile_created_datetime  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_datetime          DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  deleted_at                DATETIME(3) NULL
);

CREATE TABLE hosts (
  host_id                CHAR(36) PRIMARY KEY,
  name                   VARCHAR(160) NOT NULL,
  email                  VARCHAR(255) NOT NULL UNIQUE,
  password_hash          VARCHAR(255) NOT NULL,
  phone                  VARCHAR(32),
  profile_photo_url      VARCHAR(512),
  verification_status    ENUM('UNVERIFIED','PENDING','VERIFIED') NOT NULL DEFAULT 'UNVERIFIED',
  response_rate          DECIMAL(5,2) NOT NULL DEFAULT 100.00,
  response_time_minutes  INT NOT NULL DEFAULT 60,
  host_since             DATE NOT NULL,
  access_level           ENUM('STANDARD','SUPERHOST','ADMIN') NOT NULL DEFAULT 'STANDARD',
  updated_datetime       DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)
);

-- --------------------------------------------------------------- owner B (property-service)
CREATE TABLE properties (
  property_id      CHAR(36) PRIMARY KEY,
  host_id          CHAR(36) NOT NULL,
  title            VARCHAR(200) NOT NULL,
  description      TEXT,
  property_type    ENUM('APARTMENT','HOUSE','CONDO','CABIN','VILLA','PRIVATE_ROOM') NOT NULL,
  address_line     VARCHAR(255),
  neighborhood     VARCHAR(120),
  city             VARCHAR(100) NOT NULL,
  state            VARCHAR(64),
  country          VARCHAR(64) NOT NULL DEFAULT 'USA',
  latitude         DECIMAL(9,6),
  longitude        DECIMAL(9,6),
  capacity         TINYINT UNSIGNED NOT NULL,
  bedrooms         TINYINT UNSIGNED NOT NULL DEFAULT 1,
  bathrooms        DECIMAL(3,1) NOT NULL DEFAULT 1.0,
  nightly_price    DECIMAL(10,2) NOT NULL,
  cleaning_fee     DECIMAL(10,2) NOT NULL DEFAULT 0,
  status           ENUM('ACTIVE','INACTIVE','DELETED') NOT NULL DEFAULT 'ACTIVE',
  rating           DECIMAL(3,2) NULL,
  review_count     INT NOT NULL DEFAULT 0,
  version          INT NOT NULL DEFAULT 1,
  created_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CONSTRAINT fk_prop_host FOREIGN KEY (host_id) REFERENCES hosts(host_id),
  CONSTRAINT chk_price CHECK (nightly_price > 0),
  CONSTRAINT chk_capacity CHECK (capacity > 0),
  INDEX idx_prop_search (status, city, nightly_price),
  INDEX idx_prop_type (property_type),
  INDEX idx_prop_capacity (capacity),
  INDEX idx_prop_rating (rating),
  INDEX idx_prop_host (host_id),
  FULLTEXT INDEX ft_prop_text (title, description)
);

-- amenity vocabulary: wifi, kitchen, parking, washer, dryer, air_conditioning, heating, pool,
-- hot_tub, gym, pet_friendly, workspace, tv, ev_charger, self_check_in
CREATE TABLE property_amenities (
  property_id CHAR(36) NOT NULL,
  amenity     VARCHAR(50) NOT NULL,
  PRIMARY KEY (property_id, amenity),
  INDEX idx_amenity (amenity, property_id),
  CONSTRAINT fk_amen_prop FOREIGN KEY (property_id) REFERENCES properties(property_id)
);

CREATE TABLE saved_properties (
  guest_id       CHAR(36) NOT NULL,
  property_id    CHAR(36) NOT NULL,
  saved_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (guest_id, property_id),
  INDEX idx_saved_prop (property_id),
  CONSTRAINT fk_saved_guest FOREIGN KEY (guest_id) REFERENCES guests(guest_id),
  CONSTRAINT fk_saved_prop  FOREIGN KEY (property_id) REFERENCES properties(property_id)
);

CREATE TABLE availability_blocks (
  availability_id  CHAR(36) PRIMARY KEY,
  property_id      CHAR(36) NOT NULL,
  start_date       DATE NOT NULL,
  end_date         DATE NOT NULL,
  status           ENUM('AVAILABLE','BLOCKED') NOT NULL,
  source           ENUM('HOST','SYSTEM','IMPORT') NOT NULL DEFAULT 'HOST',
  note             VARCHAR(255),
  version          INT NOT NULL DEFAULT 1,
  updated_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CONSTRAINT chk_block_dates CHECK (end_date > start_date),
  CONSTRAINT fk_block_prop FOREIGN KEY (property_id) REFERENCES properties(property_id),
  INDEX idx_block_range (property_id, start_date, end_date)
);

-- --------------------------------------------------------------- owner C (booking-service / worker)
CREATE TABLE reservations (
  reservation_id      CHAR(36) PRIMARY KEY,
  property_id         CHAR(36) NOT NULL,
  guest_id            CHAR(36) NOT NULL,
  host_id             CHAR(36) NOT NULL,
  check_in            DATE NOT NULL,
  check_out           DATE NOT NULL,
  guest_count         TINYINT UNSIGNED NOT NULL,
  nightly_price       DECIMAL(10,2) NOT NULL,
  cleaning_fee        DECIMAL(10,2) NOT NULL,
  total_price         DECIMAL(10,2) NOT NULL,
  price_breakdown     JSON NOT NULL,
  booking_datetime    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  status              ENUM('PENDING','CONFIRMED','DECLINED','CANCELLED','REJECTED','EXPIRED','COMPLETED') NOT NULL,
  hold_expires_at     DATETIME(3) NULL,
  cancellation_reason VARCHAR(255),
  guest_message       VARCHAR(1000),
  idempotency_key     VARCHAR(128) NOT NULL UNIQUE,
  trace_id            CHAR(36) NOT NULL,
  version             INT NOT NULL DEFAULT 1,
  updated_datetime    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  CONSTRAINT chk_res_dates CHECK (check_out > check_in),
  CONSTRAINT fk_res_prop  FOREIGN KEY (property_id) REFERENCES properties(property_id),
  CONSTRAINT fk_res_guest FOREIGN KEY (guest_id) REFERENCES guests(guest_id),
  CONSTRAINT fk_res_host  FOREIGN KEY (host_id) REFERENCES hosts(host_id),
  INDEX idx_res_overlap (property_id, status, check_in, check_out),
  INDEX idx_res_guest (guest_id, check_in),
  INDEX idx_res_host (host_id, status)
);

CREATE TABLE reservation_status_history (
  id               BIGINT AUTO_INCREMENT PRIMARY KEY,
  reservation_id   CHAR(36) NOT NULL,
  from_status      VARCHAR(16) NULL,
  to_status        VARCHAR(16) NOT NULL,
  actor_id         VARCHAR(64) NOT NULL,
  reason           VARCHAR(255),
  trace_id         CHAR(36) NOT NULL,
  changed_datetime DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  INDEX idx_hist_res (reservation_id, changed_datetime)
);

-- --------------------------------------------------------------- shared (each writer only its own rows)
CREATE TABLE processed_events (
  consumer_group     VARCHAR(64)  NOT NULL,
  idempotency_key    VARCHAR(128) NOT NULL,
  event_id           CHAR(36)     NOT NULL,
  result             VARCHAR(32)  NOT NULL,
  processed_datetime DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (consumer_group, idempotency_key)
);

CREATE TABLE http_idempotency (
  endpoint          VARCHAR(64)  NOT NULL,
  idempotency_key   VARCHAR(128) NOT NULL,
  actor_id          VARCHAR(64)  NOT NULL,
  request_hash      CHAR(64)     NOT NULL,
  response_status   INT          NOT NULL,
  response_body     JSON         NOT NULL,
  created_datetime  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (endpoint, idempotency_key)
);

-- migration bookkeeping for `make migrate`
CREATE TABLE schema_migrations (
  filename    VARCHAR(255) PRIMARY KEY,
  applied_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
);
