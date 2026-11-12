"""Schema step 16: what a version-15 database becomes.

One table arrives, `tracks`: what the story supervisor tracked at a
message — the model's answer about it and the story's state there — and
the index its story is read by. Nothing that exists is rewritten, and no
row is made: a story played before has no track until it is tracked.
"""

import sqlite3

# New in V16, as schema.py spells them: `sqlite_master` keeps a statement
# as written, and a migrated database must equal a fresh one.
_V16_TRACKS = """CREATE TABLE tracks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    story_id   INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    message_id INTEGER NOT NULL UNIQUE,  -- the message the state stands at
    answer     BLOB,                     -- what the model answered about the message, as JSON, sealed; NULL where no model did
    state      BLOB NOT NULL,            -- the story's state at the message, as JSON, sealed
    provider   TEXT,                     -- who made the row
    model      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (story_id, message_id) REFERENCES messages(story_id, id) ON DELETE CASCADE
)"""

_V16_TRACKS_INDEX = "CREATE INDEX idx_tracks_story      ON tracks (story_id)"


def to_16(conn: sqlite3.Connection) -> None:
    conn.execute(_V16_TRACKS)
    conn.execute(_V16_TRACKS_INDEX)
