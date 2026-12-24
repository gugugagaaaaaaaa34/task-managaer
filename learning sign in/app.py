import io
import os
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (
    Flask, flash, redirect, render_template, request, send_file,
    send_from_directory, session, url_for,
)
from psycopg2 import IntegrityError as PostgresIntegrityError
from psycopg2 import connect as postgres_connect
from psycopg2.extras import RealDictCursor
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


app = Flask(__name__)
IS_VERCEL = os.environ.get("VERCEL") == "1"
UPLOAD_FOLDER = (
    "/tmp/uploads"
    if IS_VERCEL
    else os.path.join(app.root_path, "uploads")
)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or "development-secret-key",
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
)
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
IS_POSTGRES = bool(DATABASE_URL)
DATABASE = os.path.join(app.root_path, "users.db")


class DatabaseConnection:
    """Use SQLite locally or PostgreSQL when DATABASE_URL is set."""

    def __init__(self):
        if IS_POSTGRES:
            url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
            self.connection = postgres_connect(url, sslmode="require")
            self.cursor_factory = RealDictCursor
        else:
            self.connection = sqlite3.connect(DATABASE)
            self.connection.row_factory = sqlite3.Row
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.cursor_factory = None

    def execute(self, sql, params=()):
        if IS_POSTGRES:
            cursor = self.connection.cursor(cursor_factory=self.cursor_factory)
            cursor.execute(sql.replace("?", "%s"), params)
        else:
            cursor = self.connection.execute(sql, params)
        return cursor

    def __enter__(self):
        return self

    def __exit__(self, error_type, error, traceback):
        if error_type:
            self.connection.rollback()
        else:
            self.connection.commit()
        self.connection.close()


def db():
    return DatabaseConnection()


def add_column(connection, table, name, definition):
    if IS_POSTGRES:
        columns = [
            row["column_name"]
            for row in connection.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name=?",
                (table,),
            ).fetchall()
        ]
    else:
        columns = [
            row[1]
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        ]
    if name not in columns:
        if IS_POSTGRES:
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {definition}"
            )
        else:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def init_db():
    """Create tables and safely add fields to existing installations."""
    id_column = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if not IS_POSTGRES
        else "SERIAL PRIMARY KEY"
    )
    timestamp_type = "TIMESTAMP" if IS_POSTGRES else "TEXT"
    blob_type = "BYTEA" if IS_POSTGRES else "BLOB"
    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS users (
            id {id_column},
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
        """,
        "CREATE UNIQUE INDEX IF NOT EXISTS users_username_nocase ON users (LOWER(username))",
        f"""
        CREATE TABLE IF NOT EXISTS tasks (
            id {id_column},
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            created_at {timestamp_type} NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL DEFAULT 'pending',
            description TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT 'Medium',
            category TEXT NOT NULL DEFAULT 'Personal',
            tags TEXT NOT NULL DEFAULT '',
            due_date TEXT,
            recurrence TEXT NOT NULL DEFAULT 'none',
            progress INTEGER NOT NULL DEFAULT 0,
            kanban_status TEXT NOT NULL DEFAULT 'todo',
            deleted_at {timestamp_type},
            parent_id INTEGER,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS subtasks (
            id {id_column},
            task_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS attachments (
            id {id_column},
            task_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            stored_name TEXT NOT NULL,
            uploaded_at {timestamp_type} NOT NULL DEFAULT CURRENT_TIMESTAMP,
            file_data {blob_type},
            FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS focus_sessions (
            id {id_column},
            user_id INTEGER NOT NULL,
            task_id INTEGER,
            minutes INTEGER NOT NULL,
            completed_at {timestamp_type} NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE SET NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS reminders (
            id {id_column},
            user_id INTEGER NOT NULL,
            task_id INTEGER,
            message TEXT NOT NULL,
            remind_at TEXT NOT NULL,
            read INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS activity (
            id {id_column},
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            created_at {timestamp_type} NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """,
    ]
    with db() as connection:
        if IS_POSTGRES:
            for statement in statements:
                connection.execute(statement)
        else:
            connection.connection.executescript(";".join(statements))
        add_column(connection, "tasks", "description", "TEXT NOT NULL DEFAULT ''")
        add_column(connection, "tasks", "priority", "TEXT NOT NULL DEFAULT 'Medium'")
        add_column(connection, "tasks", "category", "TEXT NOT NULL DEFAULT 'Personal'")
        add_column(connection, "tasks", "tags", "TEXT NOT NULL DEFAULT ''")
        add_column(connection, "tasks", "due_date", "TEXT")
        add_column(connection, "tasks", "recurrence", "TEXT NOT NULL DEFAULT 'none'")
        add_column(connection, "tasks", "progress", "INTEGER NOT NULL DEFAULT 0")
        add_column(connection, "tasks", "kanban_status", "TEXT NOT NULL DEFAULT 'todo'")
        add_column(connection, "tasks", "deleted_at", timestamp_type)
        add_column(connection, "tasks", "parent_id", "INTEGER")
        add_column(connection, "attachments", "file_data", blob_type)
        if not IS_POSTGRES:
            attachments = connection.execute(
                "SELECT id,stored_name FROM attachments WHERE file_data IS NULL"
            ).fetchall()
            for attachment in attachments:
                path = os.path.join(
                    app.config["UPLOAD_FOLDER"], attachment["stored_name"]
                )
                if os.path.exists(path):
                    with open(path, "rb") as uploaded:
                        connection.execute(
                            "UPDATE attachments SET file_data=? WHERE id=?",
                            (uploaded.read(), attachment["id"]),
                        )
        connection.execute(
            "UPDATE tasks SET status='done', completed=1 WHERE completed=1 AND status='pending'"
        )
        connection.execute(
            "UPDATE tasks SET kanban_status='completed' WHERE status='done'"
        )


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please sign in to continue.", "error")
            return redirect(url_for("signin"))
        return view(*args, **kwargs)
    return wrapped


def log_activity(message):
    with db() as connection:
        connection.execute(
            "INSERT INTO activity(user_id,message) VALUES (?,?)",
            (session["user_id"], message),
        )


def task_query(where="", params=()):
    query = """
        SELECT * FROM tasks
        WHERE user_id=? AND deleted_at IS NULL
    """
    if where:
        query += " AND " + where
    return query, (session["user_id"],) + params


def get_tasks(extra="", params=(), order="created_at DESC"):
    query, values = task_query(extra, params)
    with db() as connection:
        return connection.execute(query + " ORDER BY " + order, values).fetchall()


@app.route("/", methods=["GET", "POST"])
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
        else:
            try:
                with db() as connection:
                    connection.execute(
                        "INSERT INTO users(username,password) VALUES (?,?)",
                        (username, generate_password_hash(password)),
                    )
                flash("Account created! Please sign in.", "success")
                return redirect(url_for("signin"))
            except (sqlite3.IntegrityError, PostgresIntegrityError):
                flash("That username is already taken.", "error")
    return render_template("signup.html")


@app.route("/signin", methods=["GET", "POST"])
def signin():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with db() as connection:
            user = connection.execute(
                "SELECT * FROM users WHERE LOWER(username)=LOWER(?)",
                (username,),
            ).fetchone()
        if user and check_password_hash(user["password"], password):
            session.clear()
            session.update(user_id=user["id"], username=user["username"])
            return redirect(url_for("dashboard"))
        flash("Incorrect username or password.", "error")
    return render_template("signin.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Signed out successfully.", "success")
    return redirect(url_for("signin"))


@app.route("/dashboard")
@login_required
def dashboard():
    tasks = get_tasks()
    today = date.today().isoformat()
    total = len(tasks)
    done = sum(t["status"] == "done" for t in tasks)
    pending = sum(t["status"] != "done" for t in tasks)
    overdue = sum(
        t["due_date"] and t["due_date"] < today and t["status"] != "done"
        for t in tasks
    )
    completion = round(done / total * 100) if total else 0
    with db() as connection:
        activity = connection.execute(
            "SELECT * FROM activity WHERE user_id=? ORDER BY created_at DESC LIMIT 8",
            (session["user_id"],),
        ).fetchall()
        focus = connection.execute(
            "SELECT COALESCE(SUM(minutes),0) FROM focus_sessions WHERE user_id=?",
            (session["user_id"],),
        ).fetchone()[0]
        reminders = connection.execute(
            "SELECT * FROM reminders WHERE user_id=? AND read=0 ORDER BY remind_at LIMIT 5",
            (session["user_id"],),
        ).fetchall()
        weekly = connection.execute(
            "SELECT COUNT(*) FROM activity WHERE user_id=? AND message LIKE 'Completed:%' AND created_at>=?",
            (session["user_id"], (datetime.now() - timedelta(days=7)).isoformat()),
        ).fetchone()[0]
        monthly = connection.execute(
            "SELECT COUNT(*) FROM activity WHERE user_id=? AND message LIKE 'Completed:%' AND created_at>=?",
            (session["user_id"], (datetime.now() - timedelta(days=30)).isoformat()),
        ).fetchone()[0]
    upcoming = [t for t in tasks if t["due_date"] and t["due_date"] >= today][:5]
    return render_template(
        "dashboard.html", tasks=tasks, total=total, done=done, pending=pending,
        overdue=overdue, completion=completion, activity=activity,
        upcoming=upcoming, focus=focus, reminders=reminders,
        weekly=weekly, monthly=monthly,
    )


@app.route("/tasks", methods=["GET", "POST"])
@login_required
def tasks():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash("Task title is required.", "error")
        else:
            with db() as connection:
                connection.execute(
                    """
                    INSERT INTO tasks(user_id,title,description,priority,category,tags,
                                      due_date,recurrence,progress,kanban_status)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        session["user_id"], title,
                        request.form.get("description", "").strip(),
                        request.form.get("priority", "Medium"),
                        request.form.get("category", "Personal"),
                        request.form.get("tags", "").strip(),
                        request.form.get("due_date") or None,
                        request.form.get("recurrence", "none"),
                        int(request.form.get("progress", 0) or 0),
                        request.form.get("kanban_status", "todo"),
                    ),
                )
            log_activity(f"Created task: {title}")
            flash("Task created.", "success")
        return redirect(url_for("tasks"))

    search = request.args.get("q", "").strip()
    status = request.args.get("status", "all")
    category = request.args.get("category", "all")
    priority = request.args.get("priority", "all")
    sort = request.args.get("sort", "new")
    extra = []
    params = []
    if search:
        extra.append("(title LIKE ? OR description LIKE ? OR tags LIKE ?)")
        params += [f"%{search}%"] * 3
    if status != "all":
        extra.append("status=?")
        params.append(status)
    if category != "all":
        extra.append("category=?")
        params.append(category)
    if priority != "all":
        extra.append("priority=?")
        params.append(priority)
    order = {
        "priority": "CASE priority WHEN 'Urgent' THEN 0 WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END",
        "due": "due_date IS NULL, due_date",
        "old": "created_at",
    }.get(sort, "created_at DESC")
    task_rows = get_tasks(" AND ".join(extra), tuple(params), order)
    with db() as connection:
        subtask_rows = connection.execute(
            """
            SELECT s.* FROM subtasks s
            JOIN tasks t ON t.id=s.task_id
            WHERE t.user_id=? AND t.deleted_at IS NULL
            ORDER BY s.id
            """,
            (session["user_id"],),
        ).fetchall()
        attachment_rows = connection.execute(
            """
            SELECT a.* FROM attachments a
            JOIN tasks t ON t.id=a.task_id
            WHERE t.user_id=? AND t.deleted_at IS NULL
            ORDER BY a.uploaded_at DESC
            """,
            (session["user_id"],),
        ).fetchall()
    return render_template("tasks.html", tasks=task_rows, search=search,
                           status=status, category=category, priority=priority,
                           sort=sort, now=date.today().isoformat(),
                           subtasks=subtask_rows, attachments=attachment_rows)


@app.route("/tasks/<int:task_id>/edit", methods=["POST"])
@login_required
def edit_task(task_id):
    title = request.form.get("title", "").strip()
    if title:
        with db() as connection:
            connection.execute(
                """
                UPDATE tasks SET title=?,description=?,priority=?,category=?,tags=?,
                    due_date=?,recurrence=?,progress=? WHERE id=? AND user_id=?
                """,
                (
                    title, request.form.get("description", "").strip(),
                    request.form.get("priority", "Medium"),
                    request.form.get("category", "Personal"),
                    request.form.get("tags", "").strip(),
                    request.form.get("due_date") or None,
                    request.form.get("recurrence", "none"),
                    int(request.form.get("progress", 0) or 0),
                    task_id, session["user_id"],
                ),
            )
        log_activity(f"Edited task: {title}")
    return redirect(request.referrer or url_for("tasks"))


@app.route("/tasks/<int:task_id>/subtask", methods=["POST"])
@login_required
def add_subtask(task_id):
    title = request.form.get("title", "").strip()
    if title:
        with db() as connection:
            connection.execute(
                "INSERT INTO subtasks(task_id,title) SELECT ?,? FROM tasks WHERE id=? AND user_id=?",
                (task_id, title, task_id, session["user_id"]),
            )
    return redirect(request.referrer or url_for("tasks"))


@app.route("/subtasks/<int:subtask_id>/toggle", methods=["POST"])
@login_required
def toggle_subtask(subtask_id):
    with db() as connection:
        connection.execute(
            """
            UPDATE subtasks SET completed=CASE WHEN completed=0 THEN 1 ELSE 0 END
            WHERE id=? AND task_id IN (
                SELECT id FROM tasks WHERE user_id=? AND deleted_at IS NULL
            )
            """,
            (subtask_id, session["user_id"]),
        )
    return redirect(request.referrer or url_for("tasks"))


@app.route("/tasks/<int:task_id>/<action>", methods=["POST"])
@login_required
def task_action(task_id, action):
    activity_message = None
    with db() as connection:
        task = connection.execute(
            "SELECT * FROM tasks WHERE id=? AND user_id=?",
            (task_id, session["user_id"]),
        ).fetchone()
        if not task:
            return redirect(url_for("tasks"))
        if action == "restore":
            connection.execute("UPDATE tasks SET deleted_at=NULL WHERE id=?", (task_id,))
            activity_message = f"Restored: {task['title']}"
        elif action == "done":
            connection.execute(
                "UPDATE tasks SET status='done',completed=1,kanban_status='completed',progress=100 WHERE id=?",
                (task_id,),
            )
            activity_message = f"Completed: {task['title']}"
        elif action == "pending":
            connection.execute(
                "UPDATE tasks SET status='pending',completed=0,kanban_status='todo',progress=0 WHERE id=?",
                (task_id,),
            )
        elif action == "failed":
            connection.execute(
                "UPDATE tasks SET status='failed',completed=0,kanban_status='todo',progress=0 WHERE id=?",
                (task_id,),
            )
        elif action == "delete":
            connection.execute(
                "UPDATE tasks SET deleted_at=CURRENT_TIMESTAMP WHERE id=?", (task_id,)
            )
            activity_message = f"Deleted: {task['title']}"
        else:
            return redirect(url_for("tasks"))
    if activity_message:
        log_activity(activity_message)
    return redirect(request.referrer or url_for("tasks"))


@app.route("/tasks/bulk", methods=["POST"])
@login_required
def bulk_tasks():
    ids = request.form.getlist("task_ids")
    action = request.form.get("bulk_action")
    if ids and action:
        placeholders = ",".join("?" for _ in ids)
        with db() as connection:
            if action == "delete":
                connection.execute(
                    f"UPDATE tasks SET deleted_at=CURRENT_TIMESTAMP WHERE user_id=? AND id IN ({placeholders})",
                    (session["user_id"], *ids),
                )
            elif action == "done":
                connection.execute(
                    f"UPDATE tasks SET status='done',completed=1,progress=100 WHERE user_id=? AND id IN ({placeholders})",
                    (session["user_id"], *ids),
                )
    return redirect(url_for("tasks"))


@app.route("/deleted")
@login_required
def deleted_tasks():
    with db() as connection:
        tasks = connection.execute(
            "SELECT * FROM tasks WHERE user_id=? AND deleted_at IS NOT NULL ORDER BY deleted_at DESC",
            (session["user_id"],),
        ).fetchall()
    return render_template("deleted.html", tasks=tasks)


@app.route("/kanban")
@login_required
def kanban():
    tasks = get_tasks()
    columns = {key: [] for key in ("todo", "in_progress", "completed")}
    for task in tasks:
        columns.get(task["kanban_status"], columns["todo"]).append(task)
    return render_template("kanban.html", columns=columns)


@app.route("/kanban/<int:task_id>/move", methods=["POST"])
@login_required
def move_task(task_id):
    status = request.form.get("status")
    if status in ("todo", "in_progress", "completed"):
        with db() as connection:
            connection.execute(
                "UPDATE tasks SET kanban_status=?,status=?,completed=? WHERE id=? AND user_id=?",
                (status, "done" if status == "completed" else "pending",
                 1 if status == "completed" else 0, task_id, session["user_id"]),
            )
    return ("", 204)


@app.route("/calendar")
@login_required
def calendar():
    try:
        current = date.fromisoformat(request.args.get("month", date.today().strftime("%Y-%m") + "-01"))
    except ValueError:
        current = date.today().replace(day=1)
    start = current.replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    tasks = get_tasks("due_date IS NOT NULL", (), "due_date")
    by_date = {}
    for task in tasks:
        by_date.setdefault(task["due_date"], []).append(task)
    weeks = []
    cursor = start - timedelta(days=start.weekday())
    while cursor <= end:
        week = []
        for _ in range(7):
            week.append((cursor, by_date.get(cursor.isoformat(), [])))
            cursor += timedelta(days=1)
        weeks.append(week)
    previous = (start - timedelta(days=1)).replace(day=1)
    following = (end + timedelta(days=1)).replace(day=1)
    return render_template("calendar.html", weeks=weeks, current=start,
                           previous=previous, following=following,
                           today=date.today().isoformat())


@app.route("/pomodoro")
@login_required
def pomodoro():
    tasks = get_tasks("status!='done'", (), "priority")
    with db() as connection:
        total = connection.execute(
            "SELECT COALESCE(SUM(minutes),0) FROM focus_sessions WHERE user_id=?",
            (session["user_id"],),
        ).fetchone()[0]
    return render_template("pomodoro.html", tasks=tasks, total=total)


@app.route("/pomodoro/session", methods=["POST"])
@login_required
def pomodoro_session():
    minutes = int(request.form.get("minutes", 25))
    task_id = request.form.get("task_id") or None
    with db() as connection:
        connection.execute(
            "INSERT INTO focus_sessions(user_id,task_id,minutes) VALUES(?,?,?)",
            (session["user_id"], task_id, minutes),
        )
    log_activity(f"Completed a {minutes}-minute focus session")
    return redirect(url_for("pomodoro"))


@app.route("/streaks")
@login_required
def streaks():
    with db() as connection:
        rows = connection.execute(
            "SELECT created_at FROM activity WHERE user_id=? AND message LIKE 'Completed:%'",
            (session["user_id"],),
        ).fetchall()
    days = sorted({str(row["created_at"])[:10] for row in rows})
    current = longest = 0
    previous = None
    for day in days:
        value = date.fromisoformat(day)
        current = current + 1 if previous and value == previous + timedelta(days=1) else 1
        longest = max(longest, current)
        previous = value
    return render_template("streaks.html", days=days, current=current,
                           longest=longest, milestones=[3, 7, 14, 30])


@app.route("/reminders", methods=["GET", "POST"])
@login_required
def reminders():
    if request.method == "POST":
        with db() as connection:
            connection.execute(
                "INSERT INTO reminders(user_id,task_id,message,remind_at) VALUES(?,?,?,?)",
                (session["user_id"], request.form.get("task_id") or None,
                 request.form.get("message", "").strip(),
                 request.form.get("remind_at")),
            )
        flash("Reminder saved.", "success")
        return redirect(url_for("reminders"))
    with db() as connection:
        rows = connection.execute(
            "SELECT * FROM reminders WHERE user_id=? ORDER BY remind_at",
            (session["user_id"],),
        ).fetchall()
    tasks = get_tasks()
    return render_template("reminders.html", reminders=rows, tasks=tasks)


@app.route("/reminders/<int:reminder_id>/read", methods=["POST"])
@login_required
def read_reminder(reminder_id):
    with db() as connection:
        connection.execute(
            "UPDATE reminders SET read=1 WHERE id=? AND user_id=?",
            (reminder_id, session["user_id"]),
        )
    return redirect(url_for("dashboard"))


@app.route("/tasks/<int:task_id>/attachments", methods=["POST"])
@login_required
def upload_attachment(task_id):
    file = request.files.get("file")
    if file and file.filename:
        filename = secure_filename(file.filename)
        stored = f"{session['user_id']}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{filename}"
        with db() as connection:
            connection.execute(
                """
                INSERT INTO attachments(task_id,filename,stored_name,file_data)
                SELECT ?,?,?,? FROM tasks WHERE id=? AND user_id=?
                """,
                (task_id, filename, stored, file.read(), task_id, session["user_id"]),
            )
    return redirect(request.referrer or url_for("tasks"))


@app.route("/uploads/<filename>")
@login_required
def uploaded_file(filename):
    with db() as connection:
        attachment = connection.execute(
            """
            SELECT a.filename,a.file_data,a.stored_name
            FROM attachments a
            JOIN tasks t ON t.id=a.task_id
            WHERE a.stored_name=? AND t.user_id=? AND t.deleted_at IS NULL
            """,
            (filename, session["user_id"]),
        ).fetchone()
    if not attachment:
        return ("Not found", 404)
    if attachment["file_data"] is None:
        return send_from_directory(app.config["UPLOAD_FOLDER"], filename)
    return send_file(
        io.BytesIO(attachment["file_data"]),
        download_name=attachment["filename"],
        as_attachment=True,
    )


init_db()


if __name__ == "__main__":
    app.run(debug=True, use_reloader=False)
