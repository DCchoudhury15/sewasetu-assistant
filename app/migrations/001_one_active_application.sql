-- Which channel an application came through: the web form or an AI assistant.
ALTER TABLE applications ADD COLUMN IF NOT EXISTS channel VARCHAR(20) DEFAULT 'portal';

-- An application number identifies one application.
CREATE UNIQUE INDEX IF NOT EXISTS uq_application_no ON applications (application_no);

-- One live application per mobile, enforced by the database as well as the code,
-- so two submissions arriving together (a double tap, an assistant retrying)
-- cannot both get in.
CREATE UNIQUE INDEX IF NOT EXISTS uq_one_active_per_mobile ON applications (mobile)
    WHERE status IN ('PENDING', 'APPROVED', 'DEEMED_APPROVED');
