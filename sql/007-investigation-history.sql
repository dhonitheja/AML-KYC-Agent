CREATE INDEX IF NOT EXISTS counterparty_event_history
    ON transactions(counterparty, occurred_at DESC, id DESC);
