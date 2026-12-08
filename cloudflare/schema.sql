CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  demande TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'attente',
  bail TEXT NOT NULL DEFAULT '',
  resultat TEXT NOT NULL DEFAULT '',
  cree INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_attente ON jobs(statut, cree);
