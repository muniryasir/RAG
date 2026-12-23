ALTER TABLE licences ADD COLUMN excluded text[] NOT NULL DEFAULT '{}'; -- places the contract leaves out

-- A link found by the program is a proposal. It counts once a person has approved it.
ALTER TABLE licence_assets ADD COLUMN approved boolean NOT NULL DEFAULT false;
UPDATE licence_assets SET approved = true WHERE NOT automatic;

-- Readings made by the first version could miss refusals and exceptions, so they need a new look.
UPDATE licences SET confirmed_at = NULL, confirmed_by = NULL;
