-- One row per sign-in (consent). Access tokens carry its id (sid), so ending a
-- sign-in stops its access tokens at once, not when they expire.
CREATE TABLE IF NOT EXISTS oauth_sessions (
    sid        VARCHAR(32) PRIMARY KEY,
    subject    VARCHAR(80),
    client_id  VARCHAR(300),
    created_at TIMESTAMP,
    ends_at    TIMESTAMP,
    ended_at   TIMESTAMP
);
ALTER TABLE oauth_refresh_tokens ADD COLUMN IF NOT EXISTS sid VARCHAR(32);
CREATE INDEX IF NOT EXISTS idx_refresh_subject ON oauth_refresh_tokens (subject);
