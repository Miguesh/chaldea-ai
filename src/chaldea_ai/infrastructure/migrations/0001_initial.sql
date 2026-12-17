CREATE TABLE accounts (
    id TEXT PRIMARY KEY NOT NULL,
    region TEXT NOT NULL CHECK (region IN ('NA', 'JP')),
    profile TEXT NOT NULL CHECK (json_valid(profile)),
    UNIQUE (id, region)
);

CREATE TABLE catalog_snapshots (
    region TEXT NOT NULL CHECK (region IN ('NA', 'JP')),
    snapshot_id TEXT NOT NULL CHECK (length(trim(snapshot_id)) > 0),
    metadata TEXT NOT NULL CHECK (json_valid(metadata)),
    PRIMARY KEY (region, snapshot_id)
);

CREATE TABLE catalog_entries (
    region TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('servant', 'craft_essence')),
    catalog_id TEXT NOT NULL CHECK (length(trim(catalog_id)) > 0),
    definition TEXT NOT NULL CHECK (json_valid(definition)),
    PRIMARY KEY (region, snapshot_id, kind, catalog_id),
    FOREIGN KEY (region, snapshot_id) REFERENCES catalog_snapshots (region, snapshot_id)
);

CREATE TABLE owned_items (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL,
    region TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    catalog_id TEXT NOT NULL,
    progress TEXT NOT NULL CHECK (json_valid(progress)),
    FOREIGN KEY (account_id, region) REFERENCES accounts (id, region),
    FOREIGN KEY (region, snapshot_id, kind, catalog_id)
        REFERENCES catalog_entries (region, snapshot_id, kind, catalog_id)
);

CREATE INDEX owned_items_account ON owned_items (account_id);
CREATE INDEX owned_items_catalog ON owned_items (region, snapshot_id, kind, catalog_id);

CREATE TABLE class_scores (
    account_id TEXT NOT NULL REFERENCES accounts (id),
    class_id TEXT NOT NULL CHECK (length(trim(class_id)) > 0),
    effects TEXT NOT NULL CHECK (json_valid(effects)),
    PRIMARY KEY (account_id, class_id)
);
