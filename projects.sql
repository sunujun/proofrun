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
