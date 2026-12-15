CREATE UNIQUE INDEX IF NOT EXISTS screening_review_once
    ON audit ((inputs->>'source_event_id')) WHERE action='screening.reviewed.v1';
CREATE INDEX IF NOT EXISTS screening_pending_sources ON audit(event_id)
    WHERE (action='kyc.reviewed.v1' AND inputs->>'requires_review'='true')
       OR (action='payment.screened.v1' AND
           (inputs->>'unscreenable'='true' OR inputs->'hits' <> '[]'::jsonb));
