CREATE UNIQUE INDEX owned_items_account_id ON owned_items (account_id, id);

CREATE TABLE scan_sessions (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL,
    servant_id TEXT NOT NULL,
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    FOREIGN KEY (account_id, servant_id) REFERENCES owned_items (account_id, id)
);

CREATE INDEX scan_sessions_account ON scan_sessions (account_id, servant_id);
