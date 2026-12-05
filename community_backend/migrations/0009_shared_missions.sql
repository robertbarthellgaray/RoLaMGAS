CREATE TABLE IF NOT EXISTS shared_missions (
 id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, kind TEXT NOT NULL,
 added_at TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS shared_mission_candidate ON shared_missions(candidate_id,added_at DESC);
