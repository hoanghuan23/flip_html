ALTER TABLE usage_calls
    ADD COLUMN requested_effort text,
    ADD COLUMN reasoning_effort text,
    ADD COLUMN model_steps bigint CHECK (model_steps >= 0),
    ADD COLUMN tool_calls bigint CHECK (tool_calls >= 0),
    ADD COLUMN image_tool_calls bigint CHECK (image_tool_calls >= 0);
