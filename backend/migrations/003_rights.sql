-- What a contract allows, as read from the document. A draft until a person confirms it.
CREATE TABLE licences (
  document_id  uuid PRIMARY KEY REFERENCES assets ON DELETE CASCADE,
  kind         text NOT NULL CHECK (kind IN ('licence', 'release')),
  licensor     text,
  starts       date,
  ends         date,
  perpetual    boolean NOT NULL DEFAULT false,
  exclusive    boolean,
  credit       text,
  channels     jsonb NOT NULL DEFAULT '{}',
  territories  text[] NOT NULL DEFAULT '{}',
  restrictions text NOT NULL DEFAULT '',
  evidence     jsonb NOT NULL DEFAULT '{}',
  engine       text NOT NULL DEFAULT 'rules',
  dismissed    boolean NOT NULL DEFAULT false, -- a person said this document grants nothing
  confirmed_by uuid REFERENCES users ON DELETE SET NULL,
  confirmed_at timestamptz,
  updated_at   timestamptz NOT NULL DEFAULT now(),
  CHECK (starts IS NULL OR ends IS NULL OR starts <= ends)
);

-- Which images a contract is about. An unlinked row is kept, so an automatic link that a person removed stays removed.
CREATE TABLE licence_assets (
  document_id uuid NOT NULL REFERENCES licences ON DELETE CASCADE,
  asset_id    uuid NOT NULL REFERENCES assets ON DELETE CASCADE,
  linked      boolean NOT NULL DEFAULT true,
  automatic   boolean NOT NULL DEFAULT true,
  PRIMARY KEY (document_id, asset_id)
);
CREATE INDEX ON licence_assets (asset_id);
