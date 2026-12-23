ALTER TABLE assets DROP CONSTRAINT assets_kind_check;
ALTER TABLE assets
  ADD CONSTRAINT assets_kind_check CHECK (kind IN ('image', 'document', 'video', 'audio')),
  ADD COLUMN duration real,                     -- seconds, for video and audio
  ADD COLUMN looks bit(64),                     -- a fingerprint that survives resizing and re-saving
  ADD COLUMN version int NOT NULL DEFAULT 1;
CREATE INDEX ON assets (sha256);

ALTER TABLE chunks ADD COLUMN at_seconds real;  -- where in a recording this was said

-- A video has one vector for each of its frames.
ALTER TABLE image_vectors DROP CONSTRAINT image_vectors_pkey;
ALTER TABLE image_vectors ADD COLUMN at_seconds real;
CREATE INDEX ON image_vectors (asset_id);

-- Earlier files of an asset. The current one is in assets.
CREATE TABLE asset_versions (
  asset_id    uuid NOT NULL REFERENCES assets ON DELETE CASCADE,
  version     int NOT NULL,
  filename    text NOT NULL,
  mime        text NOT NULL,
  size        bigint NOT NULL,
  sha256      text NOT NULL,
  storage_key text NOT NULL UNIQUE,
  uploaded_by uuid REFERENCES users ON DELETE SET NULL,
  replaced_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (asset_id, version)
);

-- A link that shows chosen files to someone without an account. Only a hash of the link's secret is stored.
CREATE TABLE shares (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  token_hash bytea NOT NULL UNIQUE,
  title      text NOT NULL,
  download   boolean NOT NULL DEFAULT false,
  created_by uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  views      int NOT NULL DEFAULT 0,
  viewed_at  timestamptz
);
CREATE INDEX ON shares (created_by);

CREATE TABLE share_assets (
  share_id uuid NOT NULL REFERENCES shares ON DELETE CASCADE,
  asset_id uuid NOT NULL REFERENCES assets ON DELETE CASCADE,
  ord      int NOT NULL,
  PRIMARY KEY (share_id, asset_id)
);
CREATE INDEX ON share_assets (asset_id);
