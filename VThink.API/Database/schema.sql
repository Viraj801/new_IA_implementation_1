-- VThink.SI: login and access data only.
-- Documents, questions, answers and recordings must never be stored here.

CREATE TABLE IF NOT EXISTS users (
    id              INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    email           VARCHAR(254) NOT NULL UNIQUE,
    display_name    VARCHAR(100) NOT NULL,
    password_hash   VARCHAR(200) NOT NULL,
    role            ENUM('admin', 'user') NOT NULL DEFAULT 'user',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    failed_logins   INT NOT NULL DEFAULT 0,
    locked_until    DATETIME NULL,
    created_utc     DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Which knowledge spaces a user may ask. Administrators may use all of them.
CREATE TABLE IF NOT EXISTS user_spaces (
    user_id         INT UNSIGNED NOT NULL,
    space_id        VARCHAR(41) NOT NULL,
    PRIMARY KEY (user_id, space_id),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Only a hash of each session key is stored, so this table cannot be used to sign in.
CREATE TABLE IF NOT EXISTS sessions (
    key_hash        BINARY(32) PRIMARY KEY,
    user_id         INT UNSIGNED NOT NULL,
    expires_utc     DATETIME NOT NULL,
    INDEX (expires_utc),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS login_history (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id         INT UNSIGNED NULL,
    event           VARCHAR(30) NOT NULL,
    address         VARCHAR(45) NULL,
    time_utc        DATETIME NOT NULL,
    INDEX (time_utc)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
