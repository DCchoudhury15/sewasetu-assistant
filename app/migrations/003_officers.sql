-- Named officer accounts. Each officer works only in her blocks; decisions are
-- recorded against her username. The department administrator (ADMIN_USERNAME)
-- stays outside this table and sees all blocks.
CREATE TABLE IF NOT EXISTS officers (
    username      VARCHAR(50) PRIMARY KEY,
    full_name     VARCHAR(100) NOT NULL,
    password_hash VARCHAR(200) NOT NULL,
    blocks        TEXT[] NOT NULL,
    active        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMP
);

-- Why an application was rejected, as a code reports can count.
ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS reason_code VARCHAR(30);
