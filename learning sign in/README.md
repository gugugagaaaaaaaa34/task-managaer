# Ultimate Productivity Manager

A beginner-friendly Flask productivity app with accounts, tasks, Kanban,
calendar, focus timer, streaks, reminders, and SQLite/PostgreSQL support.

## Run locally

1. Open PowerShell in this project folder.
2. Create a virtual environment:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

4. Start the app:

   ```powershell
   python app.py
   ```

5. Open <http://127.0.0.1:5000>.

Without `DATABASE_URL`, the app automatically uses the local `users.db`
SQLite file. Database tables and new columns are created automatically.

## Free deployment: Neon + Render

### 1. Create the free Neon database

1. Create a free account at <https://neon.tech>.
2. Create a project and database.
3. Copy the PostgreSQL connection string.
4. Keep this string private. It contains your database password.

Neon's connection string usually starts with `postgresql://`.

### 2. Put the project on GitHub

1. Create a new GitHub repository.
2. Upload this project folder to that repository.
3. Do not upload `.env` or your real database password.

### 3. Create the free Render service

1. Create a free account at <https://render.com>.
2. Choose **New > Blueprint**.
3. Connect your GitHub repository.
4. Render reads `render.yaml` and creates the web service.
5. When asked for `DATABASE_URL`, paste the Neon connection string.
6. Render automatically creates a `SECRET_KEY`.
7. Wait for the build to finish, then open the Render URL.

Render runs the app with:

```text
gunicorn app:app
```

The app automatically creates its PostgreSQL tables at startup.

### 4. Test PostgreSQL locally before deploying

In PowerShell:

```powershell
$env:DATABASE_URL="paste-your-neon-url"
$env:SECRET_KEY="a-long-random-secret"
python app.py
```

Then open <http://127.0.0.1:5000>. This verifies the Neon connection
without changing the deployment.

### 5. Move existing local data to Neon

If you already have accounts/tasks in `users.db`, run:

```powershell
$env:DATABASE_URL="paste-your-neon-url"
python migrate_sqlite_to_neon.py
```

The script copies users, tasks, subtasks, attachments, focus history,
reminders, and activity to Neon. Run it once against a fresh Neon database.

## Environment variables

- `DATABASE_URL`: Neon PostgreSQL connection string. If omitted, SQLite is
  used for local development.
- `SECRET_KEY`: Long random value used to secure Flask sessions. Render
  generates this automatically from `render.yaml`.

Never commit real credentials. Use `.env.example` as a template.
