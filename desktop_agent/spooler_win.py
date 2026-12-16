"""Universal Windows Print Spooler engine + CUPS / Simulator fallback.

Uses pywin32 (win32print + win32ui) and pypdfium2 on Windows so any USB, Wi-Fi, or LAN
printer prints silently at 300 DPI with DEVMODE duplex/color/paper controls and live
hardware jam/out-of-paper fault detection.
"""

import io
import os
import sys
import time
import subprocess

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    try:
        import win32print
        import win32ui
        import win32con
        from PIL import ImageWin
        HAS_WIN32 = True
    except ImportError:
        HAS_WIN32 = False
else:
    HAS_WIN32 = False

try:
    import pypdfium2 as pdfium
    HAS_PDFIUM = True
except ImportError:
    HAS_PDFIUM = False


def _decode_win_printer_status(status_mask):
    """Translates Win32 PRINTER_INFO_2 Status bitmask into (state_code, human_detail)."""
    if not IS_WINDOWS or not HAS_WIN32:
        return "ready", "Ready"
    checks = [
        (win32print.PRINTER_STATUS_PAPER_JAM, "paper_jam", "Paper jam detected in printer"),
        (win32print.PRINTER_STATUS_PAPER_OUT, "paper_out", "Printer tray is out of paper"),
        (win32print.PRINTER_STATUS_DOOR_OPEN, "door_open", "Printer cover/door is open"),
        (getattr(win32print, "PRINTER_STATUS_NO_TONER", 0x00040000), "no_toner", "Out of toner / ink"),
        (win32print.PRINTER_STATUS_OFFLINE, "offline", "Printer is offline or unplugged"),
        (win32print.PRINTER_STATUS_USER_INTERVENTION, "user_intervention", "Printer requires operator intervention"),
        (win32print.PRINTER_STATUS_ERROR, "error", "Printer reported a hardware error"),
    ]
    for flag, code, msg in checks:
        if status_mask & flag:
            return code, msg
    if status_mask & win32print.PRINTER_STATUS_PRINTING:
        return "printing", "Printing"
    return "ready", "Ready"


def _decode_win_job_fault(job_status):
    if not IS_WINDOWS or not HAS_WIN32:
        return None, ""
    checks = [
        (win32print.JOB_STATUS_PAPEROUT, "paper_out", "Job paused: printer out of paper"),
        (win32print.JOB_STATUS_USER_INTERVENTION, "paper_jam", "Job paused: check printer for paper jam or cover open"),
        (win32print.JOB_STATUS_OFFLINE, "offline", "Job paused: printer went offline"),
        (win32print.JOB_STATUS_ERROR, "error", "Spooler reported a print job error"),
        (win32print.JOB_STATUS_BLOCKED_DEVQ, "error", "Print queue blocked by printer driver"),
    ]
    for flag, code, msg in checks:
        if job_status & flag:
            return code, msg
    return None, ""


VIRTUAL_PRINTER_KEYWORDS = ("microsoft print to pdf", "onenote", "xps document writer", "fax")


def is_virtual_printer(name, port=""):
    """Identifies built-in Windows virtual/document/app printers so they aren't confused with hardware."""
    low = (name or "").lower()
    p_low = (port or "").lower()
    if "portprompt" in p_low or "shrpubw" in p_low:
        return True
    return any(k in low for k in VIRTUAL_PRINTER_KEYWORDS)


def cancel_printer_jobs(printer_name, doc_title_prefix="PrinterOfAs_"):
    """Cancels matching spooled print jobs on a Windows printer safely."""
    if not (IS_WINDOWS and HAS_WIN32 and printer_name):
        return False
    try:
        h = win32print.OpenPrinter(printer_name)
        try:
            for jb in win32print.EnumJobs(h, 0, -1, 1):
                if doc_title_prefix in str(jb.get("pDocument", "")) and jb.get("JobId"):
                    try:
                        win32print.SetJob(h, int(jb["JobId"]), 0, None, win32print.JOB_CONTROL_CANCEL)
                    except Exception:
                        pass
            return True
        finally:
            win32print.ClosePrinter(h)
    except Exception:
        return False


def list_printers():
    """Returns a list of installed printers with current health states."""
    if IS_WINDOWS and HAS_WIN32:
        printers = []
        default_name = ""
        try:
            default_name = win32print.GetDefaultPrinter()
        except Exception:
            pass
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        for info in win32print.EnumPrinters(flags, None, 2):
            name = info.get("pPrinterName", "")
            port = info.get("pPortName", "")
            state, detail = _decode_win_printer_status(int(info.get("Status") or 0))
            printers.append({
                "name": name,
                "is_default": name == default_name,
                "state": state,
                "detail": detail,
                "port": port,
                "is_virtual": is_virtual_printer(name, port),
            })
        return printers

    # macOS / Linux CUPS discovery fallback
    printers = []
    try:
        out = subprocess.check_output(["lpstat", "-p"], stderr=subprocess.DEVNULL, text=True, timeout=4)
        for line in out.splitlines():
            if line.startswith("printer "):
                parts = line.split()
                if len(parts) >= 2:
                    printers.append({
                        "name": parts[1],
                        "is_default": False,
                        "state": "ready" if "disabled" not in line else "offline",
                        "detail": line,
                        "port": "CUPS",
                    })
    except Exception:
        pass
    return printers


def get_printer_health(printer_name):
    if not printer_name:
        return "sim", "Virtual Simulator"
    if IS_WINDOWS and HAS_WIN32:
        try:
            h = win32print.OpenPrinter(printer_name)
            try:
                info = win32print.GetPrinter(h, 2)
                return _decode_win_printer_status(int(info.get("Status") or 0))
            finally:
                win32print.ClosePrinter(h)
        except Exception as e:
            return "offline", f"Cannot access printer ({e})"
    return "ready", "Ready"


def get_pdf_page_count(pdf_path):
    """Returns total number of pages in a cached PDF cleanly."""
    if not pdf_path or not os.path.exists(pdf_path):
        return 0
    if HAS_PDFIUM:
        doc = pdfium.PdfDocument(pdf_path)
        try:
            return len(doc)
        finally:
            doc.close()
    from pypdf import PdfReader
    return len(PdfReader(pdf_path).pages)


def render_pdf_page_png(pdf_path, page_num, scale=1.45):
    """Renders a 1-indexed PDF page to PNG bytes using pypdfium2 (None if unavailable)."""
    if not HAS_PDFIUM or not pdf_path or not os.path.exists(pdf_path):
        return None
    doc = pdfium.PdfDocument(pdf_path)
    try:
        idx = int(page_num) - 1
        if idx < 0 or idx >= len(doc):
            return None
        page = doc[idx]
        bitmap = page.render(scale=scale)
        pil_img = bitmap.to_pil().convert("RGB")
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    finally:
        doc.close()


def print_pdf_with_monitor(
    pdf_path,
    job_id,
    printer_name="",
    copies=1,
    color="bw",
    duplex=False,
    paper_size="A4",
    orientation="portrait",
    is_sim=False,
    on_progress=None,
    fault_injector=None,
    stop_checker=None,
    done_checker=None,
):
    """Spools PDF to Windows printer (or simulator) and monitors Spooler for jam/failure.

    Returns dict: {"ok": bool, "error_code": str, "message": str, "pages_printed": int}
    """
    if not os.path.exists(pdf_path):
        return {"ok": False, "error_code": "missing_file", "message": "Cached PDF missing", "pages_printed": 0}

    total_pages = max(1, get_pdf_page_count(pdf_path))

    # Simulator / No Physical Printer Path (also allows testing paper jams & operator stop safely!)
    if is_sim or not printer_name or (IS_WINDOWS and not HAS_WIN32):
        for p_idx in range(1, total_pages + 1):
            if done_checker and done_checker():
                return {"ok": True, "error_code": "", "message": "Manually marked Done by operator", "pages_printed": total_pages}
            if stop_checker and stop_checker():
                return {
                    "ok": False,
                    "error_code": "paused_operator",
                    "message": f"Stopped by shopkeeper at page {p_idx} of {total_pages}",
                    "pages_printed": max(0, p_idx - 1),
                }
            if fault_injector and fault_injector():
                return {
                    "ok": False,
                    "error_code": "paper_jam",
                    "message": f"Simulated paper jam at page {p_idx} of {total_pages}",
                    "pages_printed": max(0, p_idx - 1),
                }
            if on_progress:
                on_progress(p_idx, total_pages, f"Simulating page {p_idx} of {total_pages}...")
            # Sleep in short slices so clicking Stop or Done interrupts promptly
            for _ in range(9):
                if done_checker and done_checker():
                    return {"ok": True, "error_code": "", "message": "Manually marked Done by operator", "pages_printed": total_pages}
                if stop_checker and stop_checker():
                    return {
                        "ok": False,
                        "error_code": "paused_operator",
                        "message": f"Stopped by shopkeeper after page {p_idx} of {total_pages}",
                        "pages_printed": p_idx,
                    }
                time.sleep(0.1)
        return {"ok": True, "error_code": "", "message": "Printed in simulator", "pages_printed": total_pages}

    # Windows Production GDI + Spooler Path (pywin32 + pypdfium2)
    if IS_WINDOWS and HAS_WIN32 and HAS_PDFIUM:
        return _print_windows_gdi(
            pdf_path=pdf_path,
            job_id=job_id,
            printer_name=printer_name,
            copies=copies,
            color=color,
            duplex=duplex,
            paper_size=paper_size,
            orientation=orientation,
            on_progress=on_progress,
            fault_injector=fault_injector,
            stop_checker=stop_checker,
            done_checker=done_checker,
        )

    # macOS / Linux CUPS fallback
    cmd = ["lp", "-d", printer_name, "-n", str(copies)]
    cmd.extend(["-o", "sides=two-sided-long-edge" if duplex else "sides=one-sided"])
    cmd.extend(["-o", "ColorModel=Gray" if color == "bw" else "ColorModel=RGB"])
    cmd.append(pdf_path)
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        if on_progress:
            on_progress(total_pages, total_pages, "Spooling complete via CUPS")
        return {"ok": True, "error_code": "", "message": "Printed via CUPS", "pages_printed": total_pages}
    except Exception as e:
        return {"ok": False, "error_code": "cups_error", "message": str(e), "pages_printed": 0}


def _print_windows_gdi(pdf_path, job_id, printer_name, copies, color, duplex, paper_size, orientation, on_progress, fault_injector, stop_checker=None, done_checker=None):
    """Renders 300 DPI pages directly to Windows GDI Device Context and monitors Win32 Spooler."""
    low_name = (printer_name or "").lower()
    if "onenote" in low_name or low_name == "fax":
        return {
            "ok": False,
            "error_code": "virtual_printer",
            "message": f"'{printer_name}' is a virtual app printer (not for paper). Select a physical printer or Virtual Simulator in Settings.",
            "pages_printed": 0,
        }

    is_pdf_file_printer = ("microsoft print to pdf" in low_name) or ("xps document writer" in low_name)
    silent_out_file = None
    if is_pdf_file_printer:
        out_dir = os.path.join(os.path.expanduser("~"), "Documents", "PrinterOfAs_Printed")
        os.makedirs(out_dir, exist_ok=True)
        ext = "xps" if "xps" in low_name else "pdf"
        silent_out_file = os.path.join(out_dir, f"{job_id}.{ext}")
        if os.path.exists(silent_out_file):
            try:
                os.unlink(silent_out_file)
            except Exception:
                pass

    doc_title = f"PrinterOfAs_{job_id}"
    h_printer = win32print.OpenPrinter(printer_name)
    pdf_doc = pdfium.PdfDocument(pdf_path)
    total_pages = len(pdf_doc)
    pages_sent = 0

    try:
        info = win32print.GetPrinter(h_printer, 2)
        state, detail = _decode_win_printer_status(int(info.get("Status") or 0))
        if state in ("paper_jam", "paper_out", "offline", "door_open", "no_toner", "error"):
            return {"ok": False, "error_code": state, "message": detail, "pages_printed": 0}

        devmode = info.get("pDevMode")
        if devmode is not None:
            devmode.Copies = max(1, int(copies or 1))
            devmode.Color = win32con.DMCOLOR_MONOCHROME if color == "bw" else win32con.DMCOLOR_COLOR
            if duplex:
                devmode.Duplex = win32con.DMDUP_VERTICAL
            else:
                devmode.Duplex = win32con.DMDUP_SIMPLEX
            paper_map = {"A4": win32con.DMPAPER_A4, "A3": win32con.DMPAPER_A3, "Letter": win32con.DMPAPER_LETTER}
            if paper_size in paper_map:
                devmode.PaperSize = paper_map[paper_size]
            devmode.Orientation = win32con.DMORIENT_LANDSCAPE if orientation == "landscape" else win32con.DMORIENT_PORTRAIT

        hdc = win32ui.CreateDC()
        hdc.CreatePrinterDC(printer_name)
        try:
            printable_w = hdc.GetDeviceCaps(win32con.HORZRES)
            printable_h = hdc.GetDeviceCaps(win32con.VERTRES)
            if silent_out_file:
                # Passing 2nd arg (lpszOutput) makes Microsoft Print to PDF save silently with NO Save As popup!
                hdc.StartDoc(doc_title, silent_out_file)
            else:
                hdc.StartDoc(doc_title)
            for idx in range(total_pages):
                if done_checker and done_checker():
                    hdc.AbortDoc()
                    return {"ok": True, "error_code": "", "message": "Manually marked Done by operator", "pages_printed": total_pages}
                if stop_checker and stop_checker():
                    hdc.AbortDoc()
                    return {
                        "ok": False,
                        "error_code": "paused_operator",
                        "message": f"Stopped by shopkeeper at page {idx + 1} of {total_pages}",
                        "pages_printed": idx,
                    }
                if fault_injector and fault_injector():
                    hdc.AbortDoc()
                    return {
                        "ok": False,
                        "error_code": "paper_jam",
                        "message": f"Simulated jam at page {idx + 1} of {total_pages}",
                        "pages_printed": idx,
                    }
                page = pdf_doc[idx]
                bitmap = page.render(scale=300.0 / 72.0)
                pil_img = bitmap.to_pil().convert("RGB")
                img_w, img_h = pil_img.size
                scale = min(printable_w / max(1, img_w), printable_h / max(1, img_h))
                draw_w = int(img_w * scale)
                draw_h = int(img_h * scale)
                ox = max(0, (printable_w - draw_w) // 2)
                oy = max(0, (printable_h - draw_h) // 2)

                hdc.StartPage()
                dib = ImageWin.Dib(pil_img)
                dib.draw(hdc.GetHandleOutput(), (ox, oy, ox + draw_w, oy + draw_h))
                hdc.EndPage()
                pages_sent = idx + 1
                if on_progress:
                    on_progress(pages_sent, total_pages, f"Spooling page {pages_sent} of {total_pages}...")
            hdc.EndDoc()
        finally:
            hdc.DeleteDC()

        # Monitor Windows Spooler until the job physically exits without jam/offline/paper_out
        if on_progress:
            on_progress(total_pages, total_pages, "Waiting for hardware print completion...")
        deadline = time.time() + max(60, total_pages * copies * 10)
        while time.time() < deadline:
            if done_checker and done_checker():
                cancel_printer_jobs(printer_name, doc_title)
                return {"ok": True, "error_code": "", "message": "Manually marked Done by operator", "pages_printed": total_pages}
            if silent_out_file and os.path.exists(silent_out_file) and os.path.getsize(silent_out_file) > 100:
                return {"ok": True, "error_code": "", "message": f"Saved silently to {silent_out_file}", "pages_printed": total_pages}
            if stop_checker and stop_checker():
                try:
                    jobs = win32print.EnumJobs(h_printer, 0, -1, 1)
                    our_job = next((jb for jb in jobs if doc_title in str(jb.get("pDocument", ""))), None)
                    done_p = int(our_job.get("PagesPrinted") or pages_sent) if our_job else pages_sent
                    if our_job and our_job.get("JobId"):
                        win32print.SetJob(h_printer, int(our_job["JobId"]), 0, None, win32print.JOB_CONTROL_CANCEL)
                except Exception:
                    done_p = pages_sent
                return {
                    "ok": False,
                    "error_code": "paused_operator",
                    "message": f"Stopped by shopkeeper ({done_p} of {total_pages} pages printed)",
                    "pages_printed": done_p,
                }
            if fault_injector and fault_injector():
                return {"ok": False, "error_code": "paper_jam", "message": "Simulated paper jam in spooler", "pages_printed": max(0, total_pages - 1)}

            p_info = win32print.GetPrinter(h_printer, 2)
            p_state, p_detail = _decode_win_printer_status(int(p_info.get("Status") or 0))
            if p_state in ("paper_jam", "paper_out", "offline", "door_open", "no_toner", "error"):
                return {"ok": False, "error_code": p_state, "message": p_detail, "pages_printed": max(0, pages_sent - 1)}

            jobs = win32print.EnumJobs(h_printer, 0, -1, 1)
            our_job = next((jb for jb in jobs if doc_title in str(jb.get("pDocument", ""))), None)
            if not our_job:
                return {"ok": True, "error_code": "", "message": "Hardware print confirmed complete", "pages_printed": total_pages}

            j_err, j_msg = _decode_win_job_fault(int(our_job.get("Status") or 0))
            if j_err:
                done_p = int(our_job.get("PagesPrinted") or 0)
                return {"ok": False, "error_code": j_err, "message": j_msg, "pages_printed": done_p}

            done_p = int(our_job.get("PagesPrinted") or pages_sent)
            if on_progress:
                on_progress(min(total_pages, done_p), total_pages, f"Hardware printing ({done_p}/{total_pages})...")
            time.sleep(1.0)

        return {"ok": False, "error_code": "timeout", "message": "Printer timed out waiting to finish", "pages_printed": 0}
    finally:
        pdf_doc.close()
        win32print.ClosePrinter(h_printer)
