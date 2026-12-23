CREATE OR REPLACE VIEW token_usage AS
SELECT j.user_id, j.kind, a.provider_config_id, u.provider, u.endpoint_id,
       u.requested_model, u.model, u.stage, u.operation, u.currency,
       (u.created_at AT TIME ZONE 'UTC')::date AS day,
       count(*) AS requests, count(*) FILTER (WHERE u.outcome = 'failed') AS failures,
       sum(u.input_tokens) AS input_tokens, sum(u.output_tokens) AS output_tokens,
       sum(u.cached_tokens) AS cached_tokens, sum(u.cost) AS cost,
       count(*) FILTER (WHERE u.input_tokens IS NULL OR u.output_tokens IS NULL OR u.cached_tokens IS NULL) AS unknown_requests,
       sum(u.model_steps) AS model_steps, sum(u.tool_calls) AS tool_calls, sum(u.image_tool_calls) AS image_tool_calls
FROM usage_calls u JOIN job_attempts a ON (a.job_id, a.number) = (u.job_id, u.attempt)
JOIN jobs j ON j.id = u.job_id
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11;
