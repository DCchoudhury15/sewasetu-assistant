-- An OTP can be guessed only a few times and works once.
ALTER TABLE otps ADD COLUMN IF NOT EXISTS attempts INTEGER DEFAULT 0;
ALTER TABLE otps ADD COLUMN IF NOT EXISTS used_at TIMESTAMP;
CREATE INDEX IF NOT EXISTS idx_otps_mobile ON otps (mobile, id);
