"""One-time migration from local users.db to Neon PostgreSQL."""

import os
import sqlite3

import psycopg2

from app import init_db


SOURCE = os.path.join(os.path.dirname(__file__), "users.db")
TARGET = os.environ.get("DATABASE_URL", "").strip()


if not TARGET:
    raise SystemExit("Set DATABASE_URL to your Neon PostgreSQL connection string.")

init_db()
target = psycopg2.connect(
    TARGET.replace("postgres://", "postgresql://", 1),
    sslmode="require",
)
source = sqlite3.connect(SOURCE)
source.row_factory = sqlite3.Row

uploads = os.path.join(os.path.dirname(__file__), "uploads")
for attachment in source.execute(
    "SELECT id,stored_name FROM attachments WHERE file_data IS NULL"
).fetchall():
    path = os.path.join(uploads, attachment["stored_name"])
    if os.path.exists(path):
        with open(path, "rb") as uploaded:
            source.execute(
                "UPDATE attachments SET file_data=? WHERE id=?",
                (uploaded.read(), attachment["id"]),
            )
source.commit()


def rows(table):
    return source.execute(f"SELECT * FROM {table}").fetchall()


with target:
    with target.cursor() as cursor:
        user_ids = {}
        for row in rows("users"):
            cursor.execute(
                """
                INSERT INTO users(username,password) VALUES(%s,%s)
                ON CONFLICT (username) DO UPDATE SET username=EXCLUDED.username
                RETURNING id
                """,
                (row["username"], row["password"]),
            )
            user_ids[row["id"]] = cursor.fetchone()[0]

        task_ids = {}
        for row in rows("tasks"):
            cursor.execute(
                """
                INSERT INTO tasks(
                    user_id,title,completed,created_at,status,description,priority,
                    category,tags,due_date,recurrence,progress,kanban_status,
                    deleted_at,parent_id
                ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """,
                (
                    user_ids[row["user_id"]], row["title"], row["completed"],
                    row["created_at"], row["status"], row["description"],
                    row["priority"], row["category"], row["tags"], row["due_date"],
                    row["recurrence"], row["progress"], row["kanban_status"],
                    row["deleted_at"], row["parent_id"],
                ),
            )
            task_ids[row["id"]] = cursor.fetchone()[0]

        for table, columns in (
            ("subtasks", ("task_id", "title", "completed")),
            ("attachments", ("task_id", "filename", "stored_name", "file_data")),
            ("focus_sessions", ("user_id", "task_id", "minutes", "completed_at")),
            ("reminders", ("user_id", "task_id", "message", "remind_at", "read")),
            ("activity", ("user_id", "message", "created_at")),
        ):
            for row in rows(table):
                values = list(row[column] for column in columns)
                if "task_id" in columns:
                    values[columns.index("task_id")] = task_ids.get(row["task_id"])
                if "user_id" in columns:
                    values[columns.index("user_id")] = user_ids.get(row["user_id"])
                placeholders = ",".join("%s" for _ in columns)
                cursor.execute(
                    f"INSERT INTO {table}({','.join(columns)}) VALUES({placeholders})",
                    values,
                )

source.close()
target.close()
print("Migration complete.")
