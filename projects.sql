CREATE TABLE IF NOT EXISTS proof_projects(
    key text PRIMARY KEY,
    label text NOT NULL,
    folder text UNIQUE NOT NULL,
    engine text NOT NULL,
    device bigint NOT NULL,
    inode bigint NOT NULL,
    baseline bigint,
    created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS proof_runs(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project text REFERENCES proof_projects(key) ON DELETE CASCADE NOT NULL,
    started timestamptz NOT NULL DEFAULT now(),
    report jsonb NOT NULL
);
-- Keep the seven navigation fields available without decompressing each full
-- test report on every visit. PostgreSQL derives them from the original JSON,
-- including for existing rows. One ALTER performs the initial rewrite once.
ALTER TABLE proof_runs
    ADD COLUMN IF NOT EXISTS run_verdict text GENERATED ALWAYS AS (report->>'verdict') STORED,
    ADD COLUMN IF NOT EXISTS run_ref text GENERATED ALWAYS AS (report->>'ref') STORED,
    ADD COLUMN IF NOT EXISTS run_counts jsonb GENERATED ALWAYS AS (report->'counts') STORED,
    ADD COLUMN IF NOT EXISTS run_engine text GENERATED ALWAYS AS (report->>'engine') STORED,
    ADD COLUMN IF NOT EXISTS run_duration jsonb GENERATED ALWAYS AS (report->'durationMs') STORED,
    ADD COLUMN IF NOT EXISTS run_trigger text GENERATED ALWAYS AS (report->>'trigger') STORED,
    ADD COLUMN IF NOT EXISTS run_repeat jsonb GENERATED ALWAYS AS (report->'repeat') STORED;
CREATE INDEX IF NOT EXISTS runs_by_project ON proof_runs(project,id DESC);
CREATE TABLE IF NOT EXISTS proof_benchmarks(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project text NOT NULL REFERENCES proof_projects(key) ON DELETE CASCADE,
    created timestamptz NOT NULL DEFAULT now(),
    label text NOT NULL,
    unit text NOT NULL,
    outcome jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS benchmarks_by_project ON proof_benchmarks(project,id DESC);
