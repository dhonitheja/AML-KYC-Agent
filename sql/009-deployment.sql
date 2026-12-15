-- Run before credential changes and before any workers start.
\getenv deployment_id AML_DEPLOYMENT
BEGIN;
CREATE TABLE IF NOT EXISTS deployment_binding (
    singleton boolean PRIMARY KEY CHECK (singleton),
    deployment_id text NOT NULL CHECK (deployment_id ~ '^(demo|bank-[a-z0-9-]{1,48})$')
);
LOCK TABLE deployment_binding IN EXCLUSIVE MODE;
SELECT set_config('aml.deployment_id', :'deployment_id', true);
DO $$
DECLARE target text := current_setting('aml.deployment_id');
BEGIN
    IF NOT EXISTS (SELECT 1 FROM deployment_binding) THEN
        IF target <> 'demo' AND (EXISTS (SELECT 1 FROM transactions)
            OR EXISTS (SELECT 1 FROM audit WHERE action <> 'case.opened')) THEN
            RAISE EXCEPTION 'Private mode requires a fresh database';
        END IF;
        INSERT INTO deployment_binding VALUES (true, target);
    ELSIF NOT EXISTS (SELECT 1 FROM deployment_binding WHERE deployment_id=target) THEN
        RAISE EXCEPTION 'Deployment does not match database binding';
    END IF;
END $$;
COMMIT;
