-- What a conversation is about: everything, a client, a project, or chosen files.
ALTER TABLE conversations
  ADD COLUMN project_id uuid REFERENCES projects ON DELETE CASCADE,
  ADD COLUMN about_files boolean NOT NULL DEFAULT false; -- stays true when the files are deleted, so it never widens
CREATE TABLE conversation_assets (
  conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
  asset_id        uuid NOT NULL REFERENCES assets ON DELETE CASCADE,
  ord             int NOT NULL,
  version         int NOT NULL, -- of the file, when the last question was asked
  PRIMARY KEY (conversation_id, asset_id)
);
CREATE INDEX ON conversation_assets (asset_id);
