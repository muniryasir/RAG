-- Wrong passwords are counted per email and per known browser, not per address.
DROP TABLE login_failures;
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

ALTER TABLE messages
  -- "stopped" and "failed" answers hold what was written up to then.
  ADD COLUMN state text NOT NULL DEFAULT 'done' CHECK (state IN ('done', 'stopped', 'failed')),
  ADD COLUMN unsupported boolean NOT NULL DEFAULT false; -- it points to no source
