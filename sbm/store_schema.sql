-- Store schema. Idempotent: safe to apply on every open.
CREATE TABLE IF NOT EXISTS flags (
    rule VARCHAR NOT NULL,
    window_s INTEGER NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    key VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    severity VARCHAR NOT NULL,
    route VARCHAR,
    function VARCHAR,
    code_loc VARCHAR,
    release VARCHAR,
    n BIGINT,
    sample_ids VARCHAR[],
    created_at TIMESTAMPTZ DEFAULT current_timestamp,
    PRIMARY KEY (rule, window_s, window_start, key)
);

CREATE TABLE IF NOT EXISTS windows_agg (
    window_start TIMESTAMPTZ NOT NULL,
    window_s INTEGER NOT NULL,
    release VARCHAR NOT NULL,
    route VARCHAR NOT NULL,
    function VARCHAR NOT NULL,
    segment VARCHAR NOT NULL,
    metric VARCHAR NOT NULL,
    value DOUBLE,
    n BIGINT,
    PRIMARY KEY (window_start, window_s, release, route, function, segment, metric)
);

CREATE TABLE IF NOT EXISTS incidents (
    id VARCHAR PRIMARY KEY,
    rule VARCHAR NOT NULL,
    route VARCHAR,
    function VARCHAR,
    code_loc VARCHAR,
    release VARCHAR,
    start_ts TIMESTAMPTZ NOT NULL,
    end_ts TIMESTAMPTZ,
    n_flags INTEGER NOT NULL,
    status VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS late_events (
    ts TIMESTAMPTZ NOT NULL,
    window_s INTEGER NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    raw VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS bad_lines (
    "offset" BIGINT NOT NULL,
    reason VARCHAR NOT NULL,
    raw VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoint (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    "offset" BIGINT NOT NULL,
    windower_state VARCHAR NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS run_meta (
    key VARCHAR PRIMARY KEY,
    value VARCHAR
);
