-- Apply manually in the isolated target database before enabling the feature.
BEGIN;
CREATE TABLE IF NOT EXISTS fiscal_worker_events (
 event_id VARCHAR(64) PRIMARY KEY, obligation VARCHAR(64) NOT NULL,
 observed VARCHAR(32) NOT NULL, operation VARCHAR(16) NOT NULL,
 state VARCHAR(32) NOT NULL, evidence VARCHAR(64) NOT NULL,
 source VARCHAR(24) NOT NULL
);
CREATE INDEX IF NOT EXISTS fiscal_worker_events_lookup
 ON fiscal_worker_events (source, obligation, operation, observed);
COMMIT;
