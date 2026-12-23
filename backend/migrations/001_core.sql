CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE users (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         text NOT NULL UNIQUE CHECK (email = lower(email)),
  name          text NOT NULL,
  password_hash text NOT NULL,
  is_admin      boolean NOT NULL DEFAULT false,
  disabled      boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Only a hash of each session token is stored, so a leaked table can't be used to sign in.
CREATE TABLE sessions (
  token_hash bytea PRIMARY KEY,
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL
);
CREATE INDEX ON sessions (user_id);

CREATE TABLE login_failures (
  email  text NOT NULL,
  source text NOT NULL, -- a known device, or empty for everyone else
  at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON login_failures (email, source);

CREATE TABLE known_devices (
  token_hash bytea NOT NULL,
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  PRIMARY KEY (token_hash, user_id)
);

CREATE TABLE clients (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE projects (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id  uuid NOT NULL REFERENCES clients ON DELETE CASCADE,
  name       text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (client_id, name),
  UNIQUE (id, client_id)
);

-- A grant without a project covers the whole client. With a project, it covers only that project.
CREATE TABLE grants (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  client_id  uuid NOT NULL REFERENCES clients ON DELETE CASCADE,
  project_id uuid,
  role       text NOT NULL CHECK (role IN ('viewer', 'editor')),
  FOREIGN KEY (project_id, client_id) REFERENCES projects (id, client_id) ON DELETE CASCADE,
  UNIQUE NULLS NOT DISTINCT (user_id, client_id, project_id)
);

CREATE TABLE assets (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id   uuid NOT NULL REFERENCES clients,
  project_id  uuid,
  kind        text NOT NULL CHECK (kind IN ('image', 'document')),
  title       text NOT NULL,
  filename    text NOT NULL,
  mime        text NOT NULL,
  size        bigint NOT NULL,
  sha256      text NOT NULL,
  storage_key text NOT NULL UNIQUE,
  width       int,
  height      int,
  pages       int,
  ocr_pages   int NOT NULL DEFAULT 0,
  tags        text[] NOT NULL DEFAULT '{}',
  card_md     text NOT NULL DEFAULT '',
  card_edited boolean NOT NULL DEFAULT false,
  status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
  error       text,
  attempts    int NOT NULL DEFAULT 0,
  claimed_at  timestamptz,
  uploaded_by uuid REFERENCES users ON DELETE SET NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (project_id, client_id) REFERENCES projects (id, client_id)
);
CREATE INDEX ON assets (client_id, project_id);
CREATE INDEX ON assets (created_at DESC);
CREATE INDEX ON assets (status) WHERE status IN ('queued', 'processing');

CREATE TABLE chunks (
  id        bigserial PRIMARY KEY,
  asset_id  uuid NOT NULL REFERENCES assets ON DELETE CASCADE,
  source    text NOT NULL CHECK (source IN ('card', 'document')),
  ord       int NOT NULL,
  page      int,
  heading   text,
  body      text NOT NULL,
  tsv       tsvector GENERATED ALWAYS AS (
              setweight(to_tsvector('english', coalesce(heading, '')), 'A') || to_tsvector('english', body)
            ) STORED,
  embedding vector(384) NOT NULL
);
CREATE INDEX ON chunks (asset_id);
CREATE INDEX ON chunks USING gin (tsv);
-- No approximate (HNSW) index on purpose: it picks its candidates before the access rule is applied, so someone
-- who sees few files could get no results. An exact scan is always right, and fast at this size.

CREATE TABLE image_vectors (
  asset_id  uuid PRIMARY KEY REFERENCES assets ON DELETE CASCADE,
  embedding vector(512) NOT NULL
);

CREATE TABLE conversations (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  client_id  uuid REFERENCES clients ON DELETE CASCADE,
  title      text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON conversations (user_id, updated_at DESC);

CREATE TABLE messages (
  id              bigserial PRIMARY KEY,
  conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
  role            text NOT NULL CHECK (role IN ('user', 'assistant')),
  content         text NOT NULL,
  sources         jsonb NOT NULL DEFAULT '[]',
  trace           jsonb,
  engine          text,
  -- "stopped" and "failed" answers hold what was written up to then.
  state           text NOT NULL DEFAULT 'done' CHECK (state IN ('done', 'stopped', 'failed')),
  unsupported     boolean NOT NULL DEFAULT false, -- it points to no source
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON messages (conversation_id, id);
