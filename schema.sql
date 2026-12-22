CREATE TABLE IF NOT EXISTS fold_samples (
  dataset text NOT NULL,
  scenario text NOT NULL,
  stage text NOT NULL CHECK(stage IN ('before','after')),
  n smallint NOT NULL,
  metric text NOT NULL,
  value double precision NOT NULL CHECK(value >= 0 AND value < 'Infinity'::float8),
  PRIMARY KEY (dataset, scenario, stage, metric, n)
);
CREATE TABLE IF NOT EXISTS fold_reports (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  created timestamptz NOT NULL DEFAULT current_timestamp,
  scenario text NOT NULL,
  mode text NOT NULL CHECK(mode IN ('standard','negative')),
  dataset text NOT NULL,
  verdict text NOT NULL CHECK(verdict IN ('pass','review','block')),
  report jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_by_case ON fold_reports(scenario, mode, id DESC);
