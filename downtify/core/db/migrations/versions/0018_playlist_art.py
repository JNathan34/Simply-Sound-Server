"""Custom playlist photos shared across Simply Sound devices."""

from downtify.core.db.core import Connection


def up(conn: Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_playlist_art (
            name_key TEXT PRIMARY KEY,
            version TEXT NOT NULL,
            image BYTEA NOT NULL
        )
    """)
