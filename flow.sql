CREATE TABLE IF NOT EXISTS proof_flow_tasks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project text NOT NULL REFERENCES proof_projects(key) ON DELETE CASCADE,
    label text NOT NULL,
    role text NOT NULL,
    notes text NOT NULL,
    status text NOT NULL CHECK (status IN ('todo','working','checking','review','failed','approved')),
    files text[] NOT NULL,
    branch text,
    scope text NOT NULL,
    tokens bigint,
    cost_usd double precision,
    attempts int NOT NULL DEFAULT 0,
    job text,
    fingerprint text,
    run bigint REFERENCES proof_runs(id) ON DELETE SET NULL,
    error text,
    created timestamptz NOT NULL DEFAULT now(),
    updated timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS flow_project ON proof_flow_tasks(project);
ALTER TABLE proof_flow_tasks ADD COLUMN IF NOT EXISTS auto_files boolean NOT NULL DEFAULT false;

-- Do not detoast every project test report on every polling request.
ALTER TABLE proof_flow_tasks ADD COLUMN IF NOT EXISTS verdict text;
UPDATE proof_flow_tasks AS t SET verdict=r.report->>'verdict'
FROM proof_runs r WHERE t.run=r.id AND t.project=r.project AND t.verdict IS NULL;
