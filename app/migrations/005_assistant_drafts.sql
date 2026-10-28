-- Age-proof documents uploaded through an assistant, before the application is made.
CREATE TABLE IF NOT EXISTS assistant_documents (
    id         VARCHAR(32) PRIMARY KEY,
    mobile     VARCHAR(15) NOT NULL,
    path       VARCHAR(200) NOT NULL,
    file_name  VARCHAR(200),
    created_at TIMESTAMP
);

-- A checked application waiting for the applicant's yes. submit_application reads
-- the values from here, so what is submitted is exactly what was shown.
CREATE TABLE IF NOT EXISTS assistant_drafts (
    id             VARCHAR(32) PRIMARY KEY,
    mobile         VARCHAR(15) NOT NULL,
    data           JSONB NOT NULL,
    doc_path       VARCHAR(200) NOT NULL,
    created_at     TIMESTAMP,
    application_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_assistant_drafts_mobile ON assistant_drafts (mobile);
