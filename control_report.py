"""Aggregate control checks. Do not emit case identifiers, evidence or analyst notes."""
REPORT_SQL = """
WITH reviews AS (
    SELECT a.event_id, a.recorded_at, a.action,
           bool_or(t.inputs->>'action'='return') AS returned,
           bool_or(t.inputs->>'action'='approve') AS approved,
           bool_or(t.inputs->>'action'='approve' AND (
               t.inputs->>'actor' IS NOT DISTINCT FROM a.inputs->>'analyst'
               OR t.inputs->>'actor' IS NOT DISTINCT FROM t.inputs->>'owner'
               OR coalesce(t.inputs->'contributors','[]'::jsonb) ? (t.inputs->>'actor')
               OR t.inputs->>'actor' IS NULL
               OR t.inputs->>'independent_review' IS DISTINCT FROM 'true'
               OR t.inputs->>'reviewed_version' IS DISTINCT FROM t.inputs->>'previous'
               OR t.inputs->>'previous' IS NULL
               OR coalesce(t.inputs->>'evidence_sha256','') !~ '^[a-f0-9]{64}$'
           )) AS exception
    FROM audit a LEFT JOIN audit t ON t.action='case.transition.v1' AND t.inputs->>'origin'=a.event_id::text
    WHERE a.action IN ('analyst.decided.v1','screening.reviewed.v1')
          AND a.recorded_at >= now() - interval '30 days' AND a.recorded_at <= now()
    GROUP BY a.event_id, a.recorded_at, a.action
)
SELECT now() AS generated_at, now() - interval '30 days' AS period_start,
       count(*) AS submitted, count(*) FILTER (WHERE action='analyst.decided.v1') AS aml,
       count(*) FILTER (WHERE action='screening.reviewed.v1') AS screening,
       count(*) FILTER (WHERE returned) AS returned,
       count(*) FILTER (WHERE approved) AS signed_off,
       count(*) FILTER (WHERE exception) AS signoff_exceptions,
       count(*) FILTER (WHERE approved IS NOT TRUE AND recorded_at < now() - interval '24 hours') AS pending_over_24h
FROM reviews
"""
