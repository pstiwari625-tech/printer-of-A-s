"""Persistent SQLite cache, settings, and IST daily page-count store for Windows Print Agent."""

import os
import sys
import json
import sqlite3
import socket
import threading
from datetime import datetime, timezone, timedelta

IST_TZ = timezone(timedelta(hours=5, minutes=30))


def get_default_data_dir():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "PrinterOfAs")
    return os.path.join(os.path.expanduser("~"), ".printer_of_as")


DEFAULT_SETTINGS = {
    "server_url": os.environ.get("KIOSK_SERVER_URL", "https://printer-of-a-s.onrender.com"),
    "token": os.environ.get("PI_TOKEN", "kiosk-secret-token-123"),
    "station_id": socket.gethostname()[:32] or "shop-pc-1",
    "pc_name": socket.gethostname()[:48] or "Shop Counter PC",
    "mode": "auto",  # "auto" (physical printer) or "sim" (virtual simulator)
    "bw_printer": "",
    "color_printer": "",
    "auto_print": False,
    "setup_completed": False,
    "operator_paused": False,
    "chime_enabled": True,
    "auto_start": False,
}


class LocalStore:
    """Thread-safe local SQLite store for cached jobs, settings, and daily printed page metrics."""

    def __init__(self, data_dir=None):
        self.data_dir = data_dir or get_default_data_dir()
        self.cache_dir = os.path.join(self.data_dir, "cache")
        os.makedirs(self.cache_dir, exist_ok=True)
        self.db_path = os.path.join(self.data_dir, "agent.db")
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self):
        con = sqlite3.connect(self.db_path, check_same_thread=False)
        con.row_factory = sqlite3.Row
        return con

    def _init_db(self):
        with self._lock:
            con = self._connect()
            with con:
                con.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
                con.execute("""CREATE TABLE IF NOT EXISTS cached_jobs (
                    id TEXT PRIMARY KEY,
                    filename TEXT,
                    pages INTEGER,
                    copies INTEGER,
                    color TEXT,
                    duplex INTEGER,
                    paper_size TEXT,
                    orientation TEXT,
                    pages_per_sheet INTEGER,
                    paper_quality TEXT,
                    amount REAL,
                    status TEXT,
                    notes TEXT,
                    created TEXT,
                    local_pdf_path TEXT DEFAULT '',
                    last_printed_page INTEGER DEFAULT 0,
                    error_code TEXT DEFAULT '',
                    error_message TEXT DEFAULT '',
                    updated_at TEXT DEFAULT ''
                )""")
                con.execute("""CREATE TABLE IF NOT EXISTS print_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_ist TEXT,
                    job_id TEXT,
                    filename TEXT,
                    pages_printed INTEGER,
                    sheets_used INTEGER,
                    color TEXT,
                    duplex INTEGER,
                    amount REAL,
                    printer_name TEXT,
                    printed_at TEXT
                )""")
            con.close()

    def get_settings(self):
        with self._lock:
            con = self._connect()
            rows = con.execute("SELECT k, v FROM settings").fetchall()
            con.close()
        result = dict(DEFAULT_SETTINGS)
        for r in rows:
            try:
                result[r["k"]] = json.loads(r["v"])
            except Exception:
                result[r["k"]] = r["v"]
        return result

    def update_settings(self, updates):
        with self._lock:
            con = self._connect()
            with con:
                for k, v in updates.items():
                    if k in DEFAULT_SETTINGS:
                        con.execute("INSERT OR REPLACE INTO settings (k, v) VALUES (?, ?)", (k, json.dumps(v)))
            con.close()
        return self.get_settings()

    def cached_pdf_path(self, job_id):
        return os.path.join(self.cache_dir, f"{job_id}.pdf")

    def upsert_cloud_job(self, job):
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            con = self._connect()
            existing = con.execute("SELECT * FROM cached_jobs WHERE id=?", (job["id"],)).fetchone()
            local_path = existing["local_pdf_path"] if existing else ""
            last_page = existing["last_printed_page"] if existing else 0
            err_code = existing["error_code"] if existing else ""
            err_msg = existing["error_message"] if existing else ""
            # Keep local failed/paused state if operator hasn't resolved/rescheduled yet
            status = job.get("status", "queued")
            if existing and existing["status"] == "paused_error" and status == "printing":
                status = "paused_error"

            with con:
                con.execute("""INSERT OR REPLACE INTO cached_jobs
                    (id, filename, pages, copies, color, duplex, paper_size, orientation,
                     pages_per_sheet, paper_quality, amount, status, notes, created,
                     local_pdf_path, last_printed_page, error_code, error_message, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                    job["id"],
                    job.get("filename", "Document.pdf"),
                    int(job.get("pages", 1)),
                    int(job.get("copies", 1)),
                    job.get("color", "bw"),
                    1 if job.get("duplex") else 0,
                    job.get("paper_size", "A4"),
                    job.get("orientation", "portrait"),
                    int(job.get("pages_per_sheet", 1)),
                    job.get("paper_quality", "normal"),
                    float(job.get("amount", 0.0)),
                    status,
                    job.get("notes", ""),
                    job.get("created", ""),
                    local_path,
                    last_page,
                    err_code,
                    err_msg,
                    now_iso,
                ))
            con.close()

    def set_local_pdf_path(self, job_id, path):
        with self._lock:
            con = self._connect()
            with con:
                con.execute("UPDATE cached_jobs SET local_pdf_path=? WHERE id=?", (path, job_id))
            con.close()

    def mark_job_fault(self, job_id, error_code, error_message, last_printed_page=0):
        with self._lock:
            con = self._connect()
            with con:
                con.execute(
                    "UPDATE cached_jobs SET status='paused_error', error_code=?, error_message=?, last_printed_page=? WHERE id=?",
                    (error_code, error_message, int(last_printed_page or 0), job_id)
                )
            con.close()

    def clear_job_fault(self, job_id, new_status="queued"):
        with self._lock:
            con = self._connect()
            with con:
                con.execute(
                    "UPDATE cached_jobs SET status=?, error_code='', error_message='', last_printed_page=0 WHERE id=?",
                    (new_status, job_id)
                )
            con.close()

    def record_job_completed(self, job, pages_printed, printer_name):
        now_ist = datetime.now(IST_TZ)
        date_ist = now_ist.strftime("%Y-%m-%d")
        printed_at = now_ist.isoformat(timespec="seconds")
        pps = max(1, int(job.get("pages_per_sheet") or 1))
        is_dup = bool(job.get("duplex"))
        eff = (pages_printed + pps - 1) // pps
        sheets = (eff + 1) // 2 if is_dup else eff

        with self._lock:
            con = self._connect()
            with con:
                con.execute("""INSERT INTO print_history
                    (date_ist, job_id, filename, pages_printed, sheets_used, color, duplex, amount, printer_name, printed_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""", (
                    date_ist,
                    job["id"],
                    job.get("filename", "Document.pdf"),
                    int(pages_printed),
                    int(sheets),
                    job.get("color", "bw"),
                    1 if is_dup else 0,
                    float(job.get("amount", 0.0)),
                    printer_name,
                    printed_at,
                ))
                con.execute("DELETE FROM cached_jobs WHERE id=?", (job["id"],))
            con.close()

        # Zero-retention wipe of cached PDF after verified completion
        p = self.cached_pdf_path(job["id"])
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass
        temp_p = os.path.join(self.cache_dir, f"{job['id']}_prepared.pdf")
        if os.path.exists(temp_p):
            try:
                os.remove(temp_p)
            except Exception:
                pass

    def prune_missing_active_jobs(self, active_ids):
        with self._lock:
            con = self._connect()
            rows = con.execute("SELECT id, status, local_pdf_path FROM cached_jobs").fetchall()
            for r in rows:
                if r["id"] not in active_ids and r["status"] != "paused_error":
                    with con:
                        con.execute("DELETE FROM cached_jobs WHERE id=?", (r["id"],))
                    lp = r["local_pdf_path"]
                    if lp and os.path.exists(lp):
                        try:
                            os.remove(lp)
                        except Exception:
                            pass
            con.close()

    def get_active_cached_jobs(self):
        with self._lock:
            con = self._connect()
            rows = con.execute("""SELECT * FROM cached_jobs
                ORDER BY CASE status WHEN 'paused_error' THEN 0 WHEN 'printing' THEN 1 ELSE 2 END, created ASC""").fetchall()
            con.close()
        return [dict(r) for r in rows]

    def get_cached_job(self, job_id):
        with self._lock:
            con = self._connect()
            row = con.execute("SELECT * FROM cached_jobs WHERE id=?", (job_id,)).fetchone()
            con.close()
        return dict(row) if row else None

    def get_today_stats(self):
        today_ist = datetime.now(IST_TZ).strftime("%Y-%m-%d")
        with self._lock:
            con = self._connect()
            rows = con.execute("SELECT * FROM print_history WHERE date_ist=? ORDER BY id DESC", (today_ist,)).fetchall()
            con.close()

        pages_today = sum(int(r["pages_printed"]) for r in rows)
        sheets_today = sum(int(r["sheets_used"]) for r in rows)
        bw_pages = sum(int(r["pages_printed"]) for r in rows if r["color"] != "color")
        color_pages = sum(int(r["pages_printed"]) for r in rows if r["color"] == "color")
        revenue_today = round(sum(float(r["amount"]) for r in rows), 2)
        recent = [dict(r) for r in rows[:15]]
        return {
            "date_ist": today_ist,
            "pages_today": pages_today,
            "sheets_today": sheets_today,
            "bw_pages_today": bw_pages,
            "color_pages_today": color_pages,
            "jobs_done_today": len(rows),
            "revenue_today": revenue_today,
            "recent_history": recent,
        }
