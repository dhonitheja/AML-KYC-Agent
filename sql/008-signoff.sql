CREATE INDEX IF NOT EXISTS review_origins ON audit(event_id)
    WHERE action IN ('analyst.decided.v1','screening.reviewed.v1');
CREATE INDEX IF NOT EXISTS review_history ON audit((inputs->>'origin'),event_id DESC)
    WHERE action='case.transition.v1';
CREATE UNIQUE INDEX IF NOT EXISTS review_once_per_version ON audit((inputs->>'previous'))
    WHERE action='case.transition.v1';
