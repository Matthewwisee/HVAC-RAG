-- Seed data for local dev / testing.
-- Real facility/asset data is loaded by the worker's scoped_loader.

-- Known Limble priority IDs that appear in real data.
-- priorityID=51253 is the default "no priority" value — label it accordingly.
INSERT INTO priorities (name) VALUES
    ('none'),
    ('low'),
    ('medium'),
    ('high'),
    ('critical')
ON CONFLICT (name) DO NOTHING;

-- Common work order statuses encountered in Limble data.
INSERT INTO statuses (name) VALUES
    ('open'),
    ('in_progress'),
    ('on_hold'),
    ('completed'),
    ('cancelled')
ON CONFLICT (name) DO NOTHING;

-- Placeholder categories — real categories are upserted by the worker.
INSERT INTO categories (name) VALUES
    ('preventive_maintenance'),
    ('corrective_maintenance'),
    ('inspection'),
    ('project'),
    ('other')
ON CONFLICT (name) DO NOTHING;
