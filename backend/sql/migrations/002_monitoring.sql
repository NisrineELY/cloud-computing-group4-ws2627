BEGIN;

ALTER TABLE detections
    ADD COLUMN IF NOT EXISTS received_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS queued_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS worker_received_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS persisted_at TIMESTAMPTZ;

ALTER TABLE cameras
    ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS reported_status TEXT,
    ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_detections_persisted_at
    ON detections (persisted_at DESC);

CREATE INDEX IF NOT EXISTS idx_detections_detected_at
    ON detections (detected_at DESC);

COMMIT;
