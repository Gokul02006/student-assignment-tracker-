from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
from functools import wraps
from datetime import date, datetime
from pathlib import Path

app = Flask(__name__)
app.secret_key = "change-this-secret-key-before-deployment"
DB_PATH = Path(__file__).with_name("tracker.db")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            subject TEXT NOT NULL,
            description TEXT DEFAULT '',
            due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending'
                CHECK(status IN ('Pending','Completed')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """)
init_db()

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped

@app.route("/")
def index():
    return redirect(url_for("dashboard") if "user_id" in session else url_for("login"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 6:
            flash("Enter all details. Password must contain at least 6 characters.", "danger")
            return render_template("register.html")
        try:
            with get_db() as db:
                db.execute("INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                           (name, email, generate_password_hash(password)))
            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("This email is already registered.", "danger")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with get_db() as db:
            user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))

@app.route("/dashboard")
@login_required
def dashboard():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "All")
    today = date.today().isoformat()
    with get_db() as db:
        base_query = "SELECT * FROM assignments WHERE user_id=?"
        params = [session["user_id"]]
        if q:
            base_query += " AND (title LIKE ? OR subject LIKE ?)"
            params += [f"%{q}%", f"%{q}%"]
        if status in ("Pending", "Completed"):
            base_query += " AND status=?"
            params.append(status)
        base_query += " ORDER BY due_date ASC, id DESC"
        tasks = db.execute(base_query, params).fetchall()
        all_tasks = db.execute("SELECT * FROM assignments WHERE user_id=?", (session["user_id"],)).fetchall()
    total = len(all_tasks)
    completed = sum(1 for t in all_tasks if t["status"] == "Completed")
    pending = total - completed
    overdue = sum(1 for t in all_tasks if t["status"] == "Pending" and t["due_date"] < today)
    progress = round((completed / total) * 100) if total else 0
    return render_template("dashboard.html", tasks=tasks, total=total, completed=completed,
                           pending=pending, overdue=overdue, progress=progress, q=q, status=status, today=today)

@app.route("/assignment/add", methods=["GET", "POST"])
@login_required
def add_assignment():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        subject = request.form.get("subject", "").strip()
        due_date = request.form.get("due_date", "")
        description = request.form.get("description", "").strip()
        if not title or not subject or not due_date:
            flash("Title, subject and due date are required.", "danger")
        else:
            try:
                datetime.strptime(due_date, "%Y-%m-%d")
                with get_db() as db:
                    db.execute("""INSERT INTO assignments(user_id,title,subject,description,due_date)
                                  VALUES(?,?,?,?,?)""",
                               (session["user_id"], title, subject, description, due_date))
                flash("Assignment added successfully.", "success")
                return redirect(url_for("dashboard"))
            except ValueError:
                flash("Please enter a valid due date.", "danger")
    return render_template("assignment_form.html", task=None)

@app.route("/assignment/<int:task_id>/edit", methods=["GET", "POST"])
@login_required
def edit_assignment(task_id):
    with get_db() as db:
        task = db.execute("SELECT * FROM assignments WHERE id=? AND user_id=?",
                          (task_id, session["user_id"])).fetchone()
        if not task:
            flash("Assignment not found.", "danger")
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            subject = request.form.get("subject", "").strip()
            due_date = request.form.get("due_date", "")
            description = request.form.get("description", "").strip()
            if not title or not subject or not due_date:
                flash("Title, subject and due date are required.", "danger")
            else:
                db.execute("""UPDATE assignments SET title=?,subject=?,description=?,due_date=?
                              WHERE id=? AND user_id=?""",
                           (title, subject, description, due_date, task_id, session["user_id"]))
                flash("Assignment updated.", "success")
                return redirect(url_for("dashboard"))
    return render_template("assignment_form.html", task=task)

@app.route("/assignment/<int:task_id>/toggle", methods=["POST"])
@login_required
def toggle_assignment(task_id):
    with get_db() as db:
        task = db.execute("SELECT status FROM assignments WHERE id=? AND user_id=?",
                          (task_id, session["user_id"])).fetchone()
        if task:
            new_status = "Completed" if task["status"] == "Pending" else "Pending"
            db.execute("UPDATE assignments SET status=? WHERE id=? AND user_id=?",
                       (new_status, task_id, session["user_id"]))
            flash(f"Assignment marked as {new_status.lower()}.", "success")
    return redirect(url_for("dashboard"))

@app.route("/assignment/<int:task_id>/delete", methods=["POST"])
@login_required
def delete_assignment(task_id):
    with get_db() as db:
        db.execute("DELETE FROM assignments WHERE id=? AND user_id=?",
                   (task_id, session["user_id"]))
    flash("Assignment deleted.", "success")
    return redirect(url_for("dashboard"))

if __name__ == "__main__":
    app.run(debug=True)
