-- CaseLens schema. Applied idempotently by app.db.init_db().

CREATE TABLE IF NOT EXISTS counters (
  name  TEXT PRIMARY KEY,
  value INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY,
  username      TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('reviewer', 'analyst'))
);

CREATE TABLE IF NOT EXISTS cases (
  id          TEXT PRIMARY KEY,               -- C<n>
  title       TEXT NOT NULL,
  owner_id    INTEGER NOT NULL REFERENCES users(id),
  reviewer_id INTEGER NOT NULL REFERENCES users(id),
  created_at  TEXT NOT NULL
);

-- Case evidence (E<n>, case_id set) and reference sources (VR / CA / POL, case_id NULL).
CREATE TABLE IF NOT EXISTS evidence (
  rowid_pk      INTEGER PRIMARY KEY,
  id            TEXT NOT NULL,
  case_id       TEXT REFERENCES cases(id),
  kind          TEXT NOT NULL,                -- eml | pdf | csv | reference
  filename      TEXT NOT NULL,
  sha256        TEXT NOT NULL,
  size          INTEGER NOT NULL,
  original_path TEXT,
  parsed_json   TEXT NOT NULL,                -- {fields:[{name,value,locator}], records:[...]}
  flags_json    TEXT NOT NULL DEFAULT '[]',
  created_at    TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS evidence_case_id ON evidence(IFNULL(case_id, ''), id);

CREATE TABLE IF NOT EXISTS chunks (
  id          INTEGER PRIMARY KEY,
  case_id     TEXT,                           -- NULL when scope = 'reference'
  scope       TEXT NOT NULL CHECK (scope IN ('case', 'reference')),
  evidence_id TEXT NOT NULL,
  source      TEXT NOT NULL,                  -- case_evidence | transactions | vendor_registry | change_approvals | policies
  locator     TEXT NOT NULL,
  text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_lookup ON chunks(scope, case_id, evidence_id, locator);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id');

CREATE TABLE IF NOT EXISTS runs (
  id            TEXT PRIMARY KEY,             -- R<n>
  case_id       TEXT NOT NULL REFERENCES cases(id),
  status        TEXT NOT NULL,                -- queued | running | awaiting_review | completed | failed
  mode          TEXT NOT NULL DEFAULT 'agent',
  snapshot_json TEXT NOT NULL,                -- [{evidence_id, sha256}]
  created_by    INTEGER NOT NULL REFERENCES users(id),
  created_at    TEXT NOT NULL,
  started_at    TEXT,
  finished_at   TEXT,
  result_json   TEXT NOT NULL DEFAULT '{}',   -- plan, check results, report (materialized for the UI)
  llm_calls     INTEGER NOT NULL DEFAULT 0,
  input_tokens  INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd      REAL NOT NULL DEFAULT 0,
  error         TEXT
);
CREATE INDEX IF NOT EXISTS runs_status ON runs(status, created_at);

CREATE TABLE IF NOT EXISTS run_events (
  run_id       TEXT NOT NULL REFERENCES runs(id),
  seq          INTEGER NOT NULL,
  ts           TEXT NOT NULL,
  node         TEXT NOT NULL,
  type         TEXT NOT NULL,
  summary      TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  PRIMARY KEY (run_id, seq)
);

CREATE TABLE IF NOT EXISTS tool_access_log (    -- evidence for case-isolation claims (G2)
  id          INTEGER PRIMARY KEY,
  run_id      TEXT,
  case_id     TEXT NOT NULL,                  -- the scope the tool was bound to
  tool        TEXT NOT NULL,
  query       TEXT,
  returned    TEXT NOT NULL,                  -- JSON list of {case_id, evidence_id, locator}
  ts          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_drafts (
  run_id         TEXT NOT NULL REFERENCES runs(id),
  version        INTEGER NOT NULL,
  status         TEXT NOT NULL,               -- pending | superseded | approved | rejected
  created_by     TEXT NOT NULL,
  created_at     TEXT NOT NULL,
  payload_json   TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  PRIMARY KEY (run_id, version)
);

CREATE TABLE IF NOT EXISTS reviews (
  id              TEXT PRIMARY KEY,
  case_id         TEXT NOT NULL,
  run_id          TEXT NOT NULL,
  draft_version   INTEGER NOT NULL,
  decision        TEXT NOT NULL,
  reviewer_id     INTEGER NOT NULL,
  idempotency_key TEXT UNIQUE NOT NULL,
  request_hash    TEXT NOT NULL,
  response_json   TEXT NOT NULL,
  created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
  id              INTEGER PRIMARY KEY,
  review_id       TEXT NOT NULL REFERENCES reviews(id),
  run_id          TEXT NOT NULL,
  draft_version   INTEGER NOT NULL,
  payload_json    TEXT NOT NULL,
  payload_sha256  TEXT NOT NULL,
  idempotency_key TEXT UNIQUE NOT NULL,
  status          TEXT NOT NULL DEFAULT 'queued', -- queued | delivered | failed
  attempts        INTEGER NOT NULL DEFAULT 0,
  next_attempt_at TEXT,
  receipt_json    TEXT,
  last_error      TEXT,
  updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
  id          INTEGER PRIMARY KEY,
  ts          TEXT NOT NULL,
  actor       TEXT NOT NULL,
  action      TEXT NOT NULL,
  case_id     TEXT,
  detail_json TEXT NOT NULL DEFAULT '{}'
);
