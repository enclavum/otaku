"""Schema step 16: what a version-15 database becomes.

One table arrives, `states`: the story's state at a message, as the
supervisor made it — the update the model reported about the message,
the record of the state it makes and the author's edits laid on it —
and the index its story is read by. Nothing that exists is rewritten, and no row is made: a story played
before has no state until the supervisor makes one.
"""

import sqlite3

# New in V16, as schema.py spells them: `sqlite_master` keeps a statement
# as written, and a migrated database must equal a fresh one.
_V16_STATES = """CREATE TABLE states (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    story_id   INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    message_id INTEGER NOT NULL UNIQUE,  -- the message the state stands at
    "update"   BLOB,                     -- what the model reported about the message, as JSON, sealed; NULL where no model did
    record     BLOB NOT NULL,            -- the story's state at the message, as JSON, sealed
    overrides  BLOB,                     -- the author's edits laid on the record, as JSON, sealed; NULL where none
    provider   TEXT,                     -- who made the row
    model      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (story_id, message_id) REFERENCES messages(story_id, id) ON DELETE CASCADE
)"""

_V16_STATES_INDEX = "CREATE INDEX idx_states_story      ON states (story_id)"


def to_16(conn: sqlite3.Connection) -> None:
    conn.execute(_V16_STATES)
    conn.execute(_V16_STATES_INDEX)
