"""Core background orchestrator for the Windows Print Shop Agent."""

import os
import sys
import json
import time
import threading
import urllib.request
import urllib.error
from collections import deque

from desktop_agent import __version__ as AGENT_VERSION
from desktop_agent.pdf_processor import prepare_printable_pdf
from desktop_agent import spooler_win


def _ver_tuple(v):
    try:
        return tuple(int(x) for x in str(v or "0").strip().lstrip("v").split(".")[:3])
    except Exception:
        return (0,)


class PrintAgentController:
    """Coordinates cloud queue polling, local PDF pre-fetch caching, spooling, and jam recovery."""

    def __init__(self, store):
        self.store = store
        self._stop_event = threading.Event()
        self._work_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.logs = deque(maxlen=120)

        self.connected = False
        self.last_sync_error = ""
        self.cloud_today_stats = {}
        self.active_job_ui = None
        self.next_job_ui = None
        self.fault_job = None
        self.operator_pause_requested = bool(self.store.get_settings().get("operator_paused"))
        self.auto_paused_reason = "Printing paused by shopkeeper" if self.operator_pause_requested else ""
        self.inject_fault_once = False
        self.update_info = None
        self._last_update_check = 0.0
        self.updating_now = False
        self.manual_done_ids = set()
        self._threads_started = False

        # Recover any job left interrupted in 'printing' from an unexpected power cut/crash
        for cj in self.store.get_active_cached_jobs():
            if cj["status"] == "printing":
                self.store.mark_job_fault(
                    cj["id"],
                    "interrupted",
                    "Previous print was interrupted (PC restarted or closed). Resume or reschedule below.",
                    cj.get("last_printed_page", 0),
                )
            if cj["status"] in ("printing", "paused_error"):
                self.fault_job = self.store.get_cached_job(cj["id"])
                self.auto_paused_reason = "Interrupted job waiting for operator recovery"

        self.add_log("Shop Print Agent initialized.", "INFO")

    def add_log(self, msg, level="INFO"):
        ts = time.strftime("%H:%M:%S")
        with self._log_lock:
            self.logs.appendleft({"time": ts, "level": level, "msg": msg})

    def _api_json(self, path, method="GET", data=None, timeout=12):
        cfg = self.store.get_settings()
        base = cfg["server_url"].rstrip("/")
        url = f"{base}{path}"
        headers = {
            "Authorization": f"Bearer {cfg['token']}",
            "Content-Type": "application/json",
            "User-Agent": "PrinterOfAs-WinAgent/1.0",
        }
        body = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            txt = resp.read().decode("utf-8")
            return json.loads(txt) if txt else {}

    def _download_pdf(self, rel_or_abs_url, dest_path):
        cfg = self.store.get_settings()
        base = cfg["server_url"].rstrip("/")
        url = f"{base}{rel_or_abs_url}" if rel_or_abs_url.startswith("/") else rel_or_abs_url
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {cfg['token']}",
                "User-Agent": "PrinterOfAs-WinAgent/1.0",
            },
            method="GET",
        )
        tmp_path = dest_path + ".part"
        with urllib.request.urlopen(req, timeout=45) as resp, open(tmp_path, "wb") as f:
            f.write(resp.read())
        os.replace(tmp_path, dest_path)

    def start(self):
        if self._threads_started:
            return
        self._threads_started = True
        threading.Thread(target=self._sync_loop, daemon=True, name="AgentSync").start()
        threading.Thread(target=self._print_loop, daemon=True, name="AgentPrinter").start()
        threading.Thread(target=self._heartbeat_loop, daemon=True, name="AgentHeartbeat").start()

    def stop(self):
        self._stop_event.set()

    def _pick_first_physical_printer(self, printers):
        physical = [p for p in printers if not p.get("is_virtual") and not spooler_win.is_virtual_printer(p.get("name"), p.get("port", ""))]
        default_p = next((p["name"] for p in physical if p.get("is_default")), "")
        if not default_p and physical:
            default_p = physical[0]["name"]
        return default_p

    def _resolve_target_printer(self, job, override_printer=None):
        cfg = self.store.get_settings()
        if override_printer:
            return override_printer, False
        if cfg.get("mode") == "sim":
            return "", True
        if not cfg.get("setup_completed"):
            return None, False
        printers = spooler_win.list_printers()
        installed_names = {p["name"] for p in printers}
        if (job.get("color") or "bw") == "color" and cfg.get("color_printer") in installed_names:
            return cfg["color_printer"], False
        if cfg.get("bw_printer") in installed_names:
            return cfg["bw_printer"], False
        # Never auto-pick Microsoft Print to PDF / OneNote / Fax when using System Default!
        default_p = self._pick_first_physical_printer(printers)
        return (default_p or None), False

    def _sync_once(self):
        data = self._api_json("/api/kiosk/queue")
        self.connected = True
        self.last_sync_error = ""
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        if isinstance(data, dict) and data.get("today_stats"):
            self.cloud_today_stats = data["today_stats"]

        active_ids = set()
        for jb in jobs:
            active_ids.add(jb["id"])
            self.store.upsert_cloud_job(jb)
            # Pre-fetch first 5 queued/printing PDFs into local cache automatically
            if len(active_ids) <= 5:
                cache_path = self.store.cached_pdf_path(jb["id"])
                if not os.path.exists(cache_path) or os.path.getsize(cache_path) < 100:
                    try:
                        self._download_pdf(jb["file_url"], cache_path)
                        self.store.set_local_pdf_path(jb["id"], cache_path)
                        self.add_log(f"Pre-cached #{jb['id']} ({jb['filename']}) locally.", "CACHE")
                    except Exception as dl_err:
                        self.add_log(f"Pre-cache failed for #{jb['id']}: {dl_err}", "WARN")

        self.store.prune_missing_active_jobs(active_ids)

        cached = self.store.get_active_cached_jobs()
        faulted = next((c for c in cached if c["status"] == "paused_error"), None)
        if faulted:
            self.fault_job = faulted
        queued = [c for c in cached if c["status"] == "queued"]
        self.next_job_ui = queued[0] if queued else None

        if time.time() - self._last_update_check > 180:
            self._last_update_check = time.time()
            try:
                v_info = self._api_json("/api/agent/version", timeout=6)
                latest_v = str(v_info.get("version") or "").strip()
                if latest_v and _ver_tuple(latest_v) > _ver_tuple(AGENT_VERSION):
                    self.update_info = {
                        "version": latest_v,
                        "url": v_info.get("download_url") or "/download/windows-agent",
                    }
                else:
                    self.update_info = None
            except Exception:
                pass

    def _sync_loop(self):
        while not self._stop_event.is_set():
            try:
                self._sync_once()
            except Exception as e:
                self.connected = False
                self.last_sync_error = str(e)
            self._stop_event.wait(2.5)

    def _send_heartbeat_once(self):
        cfg = self.store.get_settings()
        printers = spooler_win.list_printers()
        p_name = cfg.get("bw_printer") or self._pick_first_physical_printer(printers)
        if cfg.get("mode") == "sim":
            p_state, p_detail = "sim", "Virtual Simulator Active"
        elif not cfg.get("setup_completed"):
            p_state, p_detail = "setup_required", "Printer setup pending — Auto-Print paused"
        elif not p_name:
            p_state, p_detail = "offline", "No printer connected"
        else:
            p_state, p_detail = spooler_win.get_printer_health(p_name)

        if cfg.get("operator_paused") or self.operator_pause_requested:
            p_state = "paused_operator"
            p_detail = "Printing paused temporarily by shopkeeper — queue will resume shortly."
        elif self.fault_job:
            p_state = self.fault_job.get("error_code") or "paused_jam"
            p_detail = self.fault_job.get("error_message") or "Paused for operator recovery"
        elif self.active_job_ui:
            p_state = "printing"
            p_detail = f"Printing {self.active_job_ui.get('filename', '')}"

        self._api_json("/api/worker/heartbeat", method="POST", data={
            "station_id": cfg.get("station_id"),
            "pc_name": cfg.get("pc_name"),
            "printer_state": p_state,
            "active_printer": p_name,
            "printers": [p["name"] for p in printers],
            "detail": p_detail,
            "active_job_id": (self.active_job_ui or {}).get("id", ""),
        })

    def _heartbeat_loop(self):
        while not self._stop_event.is_set():
            try:
                self._send_heartbeat_once()
            except Exception:
                pass
            self._stop_event.wait(5.0)

    def stop_printing(self, reason="Printing paused by shopkeeper"):
        self.operator_pause_requested = True
        self.auto_paused_reason = reason
        self.store.update_settings({"operator_paused": True})
        self.add_log("STOP pressed: printing paused — customers notified on live queue.", "WARN")
        def _notify():
            try:
                self._send_heartbeat_once()
            except Exception:
                pass
        threading.Thread(target=_notify, daemon=True).start()
        return True, reason

    def resume_printing(self):
        self.operator_pause_requested = False
        self.store.update_settings({"operator_paused": False})
        if self.fault_job and self.fault_job.get("error_code") == "paused_operator":
            self.auto_paused_reason = "Stopped job waiting — click Resume Range or Reprint in recovery bar"
        else:
            self.auto_paused_reason = ""
        self.add_log("RESUME pressed: queue active again.", "DONE")
        def _notify():
            try:
                self._send_heartbeat_once()
            except Exception:
                pass
        threading.Thread(target=_notify, daemon=True).start()
        return True, "Printing resumed"

    def _print_loop(self):
        while not self._stop_event.is_set():
            cfg = self.store.get_settings()
            if (
                cfg.get("auto_print")
                and cfg.get("setup_completed")
                and not cfg.get("operator_paused")
                and not self.operator_pause_requested
                and not self.auto_paused_reason
                and not self.fault_job
            ):
                cached = self.store.get_active_cached_jobs()
                first_queued = next((c for c in cached if c["status"] == "queued"), None)
                if first_queued:
                    try:
                        # Verify a valid target exists BEFORE claiming from cloud!
                        tp, _ = self._resolve_target_printer(first_queued)
                        if tp is None:
                            self.auto_paused_reason = "No physical printer configured/connected. Open Settings to select a printer."
                            self._stop_event.wait(2.5)
                            continue
                        claimed = self._api_json(f"/api/job/{first_queued['id']}/claim", method="POST")
                        if claimed and claimed.get("job"):
                            self._execute_job(claimed["job"], queue_no=1)
                    except urllib.error.HTTPError as he:
                        if he.code not in (400, 404):
                            self.add_log(f"Claim error: {he}", "WARN")
                    except Exception as e:
                        self.add_log(f"Auto-print loop error: {e}", "WARN")
            self._stop_event.wait(1.5)

    def _execute_job(self, job, queue_no=1, start_page=1, end_page=None, override_printer=None):
        with self._work_lock:
            job_id = job["id"]
            src_pdf = self.store.cached_pdf_path(job_id)
            if not os.path.exists(src_pdf) or os.path.getsize(src_pdf) < 100:
                self._download_pdf(job.get("file_url", f"/api/job/{job_id}/file?token={self.store.get_settings()['token']}"), src_pdf)
                self.store.set_local_pdf_path(job_id, src_pdf)

            prep_pdf = os.path.join(self.store.cache_dir, f"{job_id}_prepared.pdf")
            final_pdf, logical_pages = prepare_printable_pdf(
                src_pdf,
                prep_pdf,
                start_page=start_page,
                end_page=end_page,
                pages_per_sheet=job.get("pages_per_sheet", 1),
                paper_size=job.get("paper_size", "A4"),
                orientation=job.get("orientation", "portrait"),
            )

            target_printer, is_sim = self._resolve_target_printer(job, override_printer=override_printer)
            if target_printer is None and not is_sim:
                msg = "No physical printer selected or connected. Open Settings to pick a printer or enable Virtual Simulator."
                self.store.mark_job_fault(job_id, "offline", msg, 0)
                self.fault_job = self.store.get_cached_job(job_id)
                self.auto_paused_reason = msg
                self.add_log(msg, "ERROR")
                return
            printer_label = "Virtual Simulator" if is_sim else target_printer

            self.active_job_ui = {
                "id": job_id,
                "queue_no": queue_no,
                "filename": job.get("filename", "Document.pdf"),
                "pages": int(job.get("pages", 1)),
                "copies": int(job.get("copies", 1)),
                "color": job.get("color", "bw"),
                "duplex": bool(job.get("duplex")),
                "paper_size": job.get("paper_size", "A4"),
                "orientation": job.get("orientation", "portrait"),
                "pages_per_sheet": int(job.get("pages_per_sheet", 1)),
                "printer": printer_label,
                "current_page": 0,
                "total_pages": logical_pages,
                "stage": f"Spooling to {printer_label}...",
            }
            self.add_log(f"Printing #{job_id}: {job['filename']} on {printer_label}", "PRINT")

            def _on_prog(cur_p, tot_p, msg):
                if self.active_job_ui and self.active_job_ui["id"] == job_id:
                    self.active_job_ui["current_page"] = cur_p
                    self.active_job_ui["total_pages"] = tot_p
                    self.active_job_ui["stage"] = msg

            def _fault_check():
                if self.inject_fault_once:
                    self.inject_fault_once = False
                    return True
                return False

            res = spooler_win.print_pdf_with_monitor(
                pdf_path=final_pdf,
                job_id=job_id,
                printer_name=target_printer,
                copies=int(job.get("copies", 1)),
                color=job.get("color", "bw"),
                duplex=bool(job.get("duplex")),
                paper_size=job.get("paper_size", "A4"),
                orientation=job.get("orientation", "portrait"),
                is_sim=is_sim,
                on_progress=_on_prog,
                fault_injector=_fault_check,
                stop_checker=lambda: self.operator_pause_requested,
                done_checker=lambda jid=job_id: jid in self.manual_done_ids,
            )

            if job_id in self.manual_done_ids:
                self.manual_done_ids.discard(job_id)
                self.active_job_ui = None
                return

            if res["ok"]:
                try:
                    self._api_json(f"/api/job/{job_id}/status", method="POST", data={"status": "done"})
                except Exception as e:
                    self.add_log(f"Warning: cloud status update failed ({e}), will retry sync", "WARN")
                total_printed = logical_pages * int(job.get("copies", 1))
                self.store.record_job_completed(job, total_printed, printer_label)
                self.fault_job = None
                self.auto_paused_reason = ""
                self.add_log(f"Completed #{job_id}: {total_printed} pages printed on {printer_label}.", "DONE")
            else:
                abs_last_page = (int(start_page) - 1) + int(res.get("pages_printed") or 0)
                self.store.mark_job_fault(job_id, res["error_code"], res["message"], abs_last_page)
                self.fault_job = self.store.get_cached_job(job_id)
                self.auto_paused_reason = res["message"]
                level = "WARN" if res.get("error_code") == "paused_operator" else "ERROR"
                prefix = "PAUSED" if res.get("error_code") == "paused_operator" else "FAULT"
                self.add_log(f"{prefix} on #{job_id}: {res['message']} (stopped after page {abs_last_page})", level)

            self.active_job_ui = None

    def print_now(self, job_id, override_printer=None):
        def _runner():
            try:
                self.operator_pause_requested = False
                self.store.update_settings({"operator_paused": False})
                claimed = self._api_json(f"/api/job/{job_id}/claim", method="POST")
                if claimed and claimed.get("job"):
                    self.fault_job = None
                    self.auto_paused_reason = ""
                    self._execute_job(claimed["job"], queue_no=1, override_printer=override_printer)
            except Exception as e:
                self.add_log(f"Print Now failed for #{job_id}: {e}", "ERROR")
        threading.Thread(target=_runner, daemon=True).start()

    def retry_fault_job(self, job_id, start_page=1, end_page=None, override_printer=None):
        cj = self.store.get_cached_job(job_id)
        if not cj:
            return False, "Job not found in local cache"

        def _runner():
            self.operator_pause_requested = False
            self.store.update_settings({"operator_paused": False})
            self.store.clear_job_fault(job_id, new_status="printing")
            self.fault_job = None
            self.auto_paused_reason = ""
            threading.Thread(target=lambda: self._safe_heartbeat(), daemon=True).start()
            job_payload = dict(cj)
            job_payload["file_url"] = f"/api/job/{job_id}/file?token={self.store.get_settings()['token']}"
            self._execute_job(
                job_payload,
                queue_no=1,
                start_page=int(start_page or 1),
                end_page=int(end_page) if end_page else None,
                override_printer=override_printer or None,
            )

        threading.Thread(target=_runner, daemon=True).start()
        return True, "Retrying job"

    def reschedule_job(self, job_id, priority="keep", reason="Operator rescheduled"):
        try:
            self._api_json(f"/api/job/{job_id}/reschedule", method="POST", data={"priority": priority, "reason": reason})
            self.store.clear_job_fault(job_id, new_status="queued")
            if self.fault_job and self.fault_job["id"] == job_id:
                self.fault_job = None
            self.auto_paused_reason = ""
            self.add_log(f"Rescheduled #{job_id} ({priority} queue position): {reason}", "WARN")
            return True, "Job rescheduled back to cloud queue"
        except Exception as e:
            return False, str(e)

    def run_diagnostic_print(self, override_printer=None):
        def _runner():
            try:
                diag_path = os.path.join(self.store.cache_dir, "diagnostic_test.pdf")
                self._download_pdf("/api/kiosk/diagnostic-pdf", diag_path)
                target_printer, is_sim = self._resolve_target_printer({"color": "color"}, override_printer=override_printer)
                if target_printer is None and not is_sim:
                    self.add_log("Cannot run hardware test print: no printer selected in Settings (or switch Mode to Virtual Simulator).", "WARN")
                    return
                label = "Virtual Simulator" if is_sim else target_printer
                self.add_log(f"Running diagnostic print on {label}...", "INFO")
                self.active_job_ui = {
                    "id": "DIAG",
                    "queue_no": 0,
                    "filename": "Diagnostic Test Sheet.pdf",
                    "pages": 1,
                    "copies": 1,
                    "color": "color",
                    "duplex": False,
                    "paper_size": "A4",
                    "orientation": "portrait",
                    "pages_per_sheet": 1,
                    "printer": label,
                    "current_page": 0,
                    "total_pages": 1,
                    "stage": f"Test printing on {label}...",
                }
                def _diag_prog(cur_p, tot_p, msg):
                    if self.active_job_ui and self.active_job_ui["id"] == "DIAG":
                        self.active_job_ui["current_page"] = cur_p
                        self.active_job_ui["total_pages"] = tot_p
                        self.active_job_ui["stage"] = msg
                res = spooler_win.print_pdf_with_monitor(
                    diag_path,
                    "DIAG",
                    printer_name=target_printer,
                    is_sim=is_sim,
                    on_progress=_diag_prog,
                    stop_checker=lambda: self.operator_pause_requested,
                    done_checker=lambda: "DIAG" in self.manual_done_ids,
                )
                self.manual_done_ids.discard("DIAG")
                if res["ok"]:
                    self.add_log(f"Diagnostic print passed on {label}.", "DONE")
                else:
                    self.add_log(f"Diagnostic print stopped/failed: {res['message']}", "WARN")
            except Exception as e:
                self.add_log(f"Diagnostic test error: {e}", "ERROR")
            finally:
                if self.active_job_ui and self.active_job_ui.get("id") == "DIAG":
                    self.active_job_ui = None
        threading.Thread(target=_runner, daemon=True).start()

    def _safe_heartbeat(self):
        try:
            self._send_heartbeat_once()
        except Exception:
            pass

    def mark_job_done_manually(self, job_id):
        """Manually marks an ongoing or faulted/paused job Done immediately in case of spooler/printer mishap."""
        if not job_id:
            return False, "Missing job_id"
        self.manual_done_ids.add(job_id)

        job_meta = None
        printer_label = "Manual Operator Done"
        if self.active_job_ui and self.active_job_ui.get("id") == job_id:
            job_meta = dict(self.active_job_ui)
            printer_label = job_meta.get("printer") or printer_label
        elif self.fault_job and self.fault_job.get("id") == job_id:
            job_meta = dict(self.fault_job)
        else:
            cj = self.store.get_cached_job(job_id)
            if cj:
                job_meta = dict(cj)

        cfg = self.store.get_settings()
        target_p = (job_meta or {}).get("printer") or cfg.get("bw_printer") or ""
        if target_p and target_p != "Virtual Simulator":
            spooler_win.cancel_printer_jobs(target_p, f"PrinterOfAs_{job_id}")

        if job_id != "DIAG" and job_meta:
            total_printed = int(job_meta.get("total_pages") or job_meta.get("pages") or 1) * int(job_meta.get("copies") or 1)
            self.store.record_job_completed(job_meta, total_printed, printer_label)

        if self.active_job_ui and self.active_job_ui.get("id") == job_id:
            self.active_job_ui = None
        if self.fault_job and self.fault_job.get("id") == job_id:
            self.fault_job = None
        self.operator_pause_requested = False
        self.auto_paused_reason = ""
        self.store.update_settings({"operator_paused": False})
        self.add_log(f"Manually marked #{job_id} as DONE by operator.", "DONE")

        def _cloud_done():
            if job_id != "DIAG":
                try:
                    self._api_json(f"/api/job/{job_id}/status", method="POST", data={"status": "done"})
                except Exception as e:
                    self.add_log(f"Cloud mark-done retry needed for #{job_id}: {e}", "WARN")
            self._safe_heartbeat()

        threading.Thread(target=_cloud_done, daemon=True).start()
        return True, f"Job #{job_id} marked Done"

    def trigger_self_update(self):
        if sys.platform != "win32":
            return False, "Auto-update installer runs on Windows PCs"
        if self.updating_now:
            return True, "Update already downloading..."
        self.updating_now = True
        def _upd():
            import subprocess, tempfile
            try:
                upd_url = (self.update_info or {}).get("url") or "/download/windows-agent"
                dest = os.path.join(tempfile.gettempdir(), "PrinterOfAs-Setup-Update.exe")
                self._download_pdf(upd_url, dest)
                subprocess.Popen(
                    [dest, "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                time.sleep(1.0)
                self.stop()
                os._exit(0)
            except Exception as e:
                self.add_log(f"Auto-update failed: {e}", "ERROR")
            finally:
                self.updating_now = False
        threading.Thread(target=_upd, daemon=True).start()
        return True, "Downloading latest installer — app will restart automatically."

    def get_preview_pdf_path(self, job_id):
        """Returns cached PDF path for live preview (preferring prepared PDF if active)."""
        if not job_id:
            return None
        if job_id == "DIAG":
            diag_path = os.path.join(self.store.cache_dir, "diagnostic_test.pdf")
            return diag_path if os.path.exists(diag_path) else None
        prep_pdf = os.path.join(self.store.cache_dir, f"{job_id}_prepared.pdf")
        if self.active_job_ui and self.active_job_ui.get("id") == job_id and os.path.exists(prep_pdf):
            return prep_pdf
        src_pdf = self.store.cached_pdf_path(job_id)
        if os.path.exists(src_pdf):
            return src_pdf
        cj = self.store.get_cached_job(job_id)
        if cj and cj.get("local_pdf_path") and os.path.exists(cj["local_pdf_path"]):
            return cj["local_pdf_path"]
        return None

    def get_dashboard_state(self):
        cfg = self.store.get_settings()
        local_stats = self.store.get_today_stats()
        cloud_stats = self.cloud_today_stats or {}
        # Prefer local accurate history; fall back to cloud today's count if higher (e.g. printed from another station)
        merged_stats = {
            "date_ist": local_stats["date_ist"],
            "pages_today": max(local_stats["pages_today"], int(cloud_stats.get("pages_today", 0))),
            "sheets_today": max(local_stats["sheets_today"], int(cloud_stats.get("sheets_today", 0))),
            "bw_pages_today": max(local_stats["bw_pages_today"], int(cloud_stats.get("bw_pages_today", 0))),
            "color_pages_today": max(local_stats["color_pages_today"], int(cloud_stats.get("color_pages_today", 0))),
            "jobs_done_today": max(local_stats["jobs_done_today"], int(cloud_stats.get("jobs_done_today", 0))),
            "revenue_today": max(local_stats["revenue_today"], float(cloud_stats.get("revenue_today", 0.0))),
            "local_pages_today": local_stats["pages_today"],
            "recent_history": local_stats["recent_history"],
        }

        printers = spooler_win.list_printers()
        bw_p = cfg.get("bw_printer") or self._pick_first_physical_printer(printers)
        if cfg.get("mode") == "sim":
            health_state, health_detail = "sim", "Virtual Simulator (Test mode)"
        elif not cfg.get("setup_completed"):
            health_state, health_detail = "setup_required", "Configure your printer in Settings before enabling Auto-Print"
        elif not bw_p:
            virt_names = [p["name"] for p in printers if p.get("is_virtual")]
            hint = f" (ignoring virtual {', '.join(virt_names[:2])})" if virt_names else ""
            health_state, health_detail = "offline", f"No physical printer connected{hint} — plug printer or switch to Virtual Simulator"
        else:
            health_state, health_detail = spooler_win.get_printer_health(bw_p)

        cached = self.store.get_active_cached_jobs()
        queued = [c for c in cached if c["status"] == "queued"]
        preview_src = self.active_job_ui or self.fault_job or (queued[0] if queued else None)
        preview_job = None
        if preview_src:
            p_id = preview_src.get("id")
            p_path = self.get_preview_pdf_path(p_id)
            preview_job = {
                "id": p_id,
                "filename": preview_src.get("filename", "Document.pdf"),
                "pages": int(preview_src.get("total_pages") or preview_src.get("pages") or 1),
                "has_pdf": bool(p_path),
                "source": "printing" if self.active_job_ui else ("fault" if self.fault_job else "next"),
            }
        operator_paused = bool(cfg.get("operator_paused") or self.operator_pause_requested)
        return {
            "app_version": AGENT_VERSION,
            "update_info": self.update_info,
            "updating_now": self.updating_now,
            "connected": self.connected,
            "last_sync_error": self.last_sync_error,
            "settings": cfg,
            "printers": printers,
            "health": {"state": health_state, "detail": health_detail, "printer": bw_p or "Simulator"},
            "today_stats": merged_stats,
            "active_job": self.active_job_ui,
            "next_job": queued[0] if queued else None,
            "preview_job": preview_job,
            "queue": queued,
            "fault_job": self.fault_job,
            "operator_paused": operator_paused,
            "auto_paused_reason": self.auto_paused_reason,
        }
