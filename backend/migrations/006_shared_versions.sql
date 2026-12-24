-- A link shows the version that was chosen, so an earlier version needs its measurements too.
ALTER TABLE asset_versions
  ADD COLUMN width int,
  ADD COLUMN height int,
  ADD COLUMN pages int,
  ADD COLUMN duration real;
ALTER TABLE share_assets ADD COLUMN version int;
UPDATE share_assets sa SET version = a.version FROM assets a WHERE a.id = sa.asset_id;
ALTER TABLE share_assets ALTER COLUMN version SET NOT NULL;

-- Which version the card was written for. An edited card stays when the file changes, and may no longer fit.
ALTER TABLE assets ADD COLUMN card_version int NOT NULL DEFAULT 1;
UPDATE assets SET card_version = version;
