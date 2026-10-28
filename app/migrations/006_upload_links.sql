-- A one-time link an assistant gives the person to upload the age proof from the
-- phone (or that an agent can POST the file to), so the file never has to pass
-- through the model.
ALTER TABLE assistant_documents ALTER COLUMN path DROP NOT NULL;
ALTER TABLE assistant_documents ADD COLUMN IF NOT EXISTS upload_token VARCHAR(64) UNIQUE;
ALTER TABLE assistant_documents ADD COLUMN IF NOT EXISTS link_expires_at TIMESTAMP;
