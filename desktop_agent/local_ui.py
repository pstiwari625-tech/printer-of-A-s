"""Embedded local HTTP UI server for Printer of A's Desktop Print Agent."""

import os
import sys
import json
import time
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import unquote

from desktop_agent import __version__ as AGENT_VERSION
from desktop_agent import spooler_win

DASHBOARD_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Printer of A's — Shop Print Agent</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    :root {
      --bg: #0D0D11;
      --card: #16161C;
      --card2: #1E1F27;
      --border: rgba(255,255,255,0.09);
      --accent: #10B981;
      --blue: #38BDF8;
      --warn: #F59E0B;
      --danger: #EF4444;
      --text: #F8FAFC;
      --muted: #94A3B8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text); font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; min-height: 100vh; }
    .topbar {
      background: #111116; border-bottom: 1px solid var(--border); padding: 14px 24px;
      display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand-dot { width: 36px; height: 36px; border-radius: 10px; background: linear-gradient(135deg,#10B981,#059669); display: flex; align-items: center; justify-content: center; font-size: 18px; }
    .brand h1 { font-size: 17px; font-weight: 800; }
    .brand small { font-size: 11.5px; color: var(--muted); display: block; }
    .controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .btn {
      border: 1px solid var(--border); background: var(--card2); color: var(--text);
      padding: 8px 14px; border-radius: 9px; font-size: 13px; font-weight: 700; cursor: pointer;
    }
    .btn:hover { filter: brightness(1.12); }
    .btn-green { background: #10B981; color: #042F2E; border-color: #10B981; }
    .btn-warn { background: rgba(245,158,11,0.16); color: #FCD34D; border-color: rgba(245,158,11,0.4); }
    .btn-red { background: rgba(239,68,68,0.18); color: #FCA5A5; border-color: rgba(239,68,68,0.45); }
    .btn-blue { background: rgba(56,189,248,0.16); color: #7DD3FC; border-color: rgba(56,189,248,0.4); }

    .container { max-width: 1280px; margin: 0 auto; padding: 20px 24px 40px; }

    /* Today's Stats Grid */
    .stats-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 18px; }
    .stat-card {
      background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 16px 18px;
    }
    .stat-label { font-size: 12px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; }
    .stat-value { font-size: 28px; font-weight: 800; margin: 6px 0 4px; color: #FFFFFF; }
    .stat-sub { font-size: 12px; color: var(--muted); }

    /* Ongoing + Up Next Row */
    .hero-grid { display: grid; grid-template-columns: 1.35fr 1fr; gap: 16px; margin-bottom: 18px; }
    .panel { background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 18px 20px; }
    .panel-title { font-size: 12px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--muted); font-weight: 800; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; }

    .ongoing-active { border-color: rgba(16,185,129,0.45); background: linear-gradient(180deg, rgba(16,185,129,0.08), var(--card)); }
    .job-big-title { font-size: 20px; font-weight: 800; margin: 4px 0 8px; word-break: break-word; }
    .pill-row { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
    .pill { background: rgba(255,255,255,0.07); color: #E2E8F0; font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 999px; }
    .pill-green { background: rgba(16,185,129,0.16); color: #6EE7B7; }
    .pill-blue { background: rgba(56,189,248,0.16); color: #7DD3FC; }
    .progress-track { width: 100%; height: 10px; background: rgba(255,255,255,0.08); border-radius: 999px; overflow: hidden; margin-bottom: 8px; }
    .progress-fill { height: 100%; background: linear-gradient(90deg, #10B981, #38BDF8); transition: width 0.25s ease; }

    /* Fault Recovery Box */
    .fault-banner {
      display: none; margin-bottom: 18px; padding: 18px 20px; border-radius: 16px;
      background: rgba(239,68,68,0.12); border: 2px solid rgba(239,68,68,0.55);
    }
    .fault-banner h2 { color: #FCA5A5; font-size: 18px; margin-bottom: 6px; }
    .fault-actions { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-top: 14px; }
    .input-sm { background: #0D0D11; border: 1px solid var(--border); color: #FFFFFF; padding: 7px 10px; border-radius: 8px; width: 70px; font-weight: 700; }
    .select-sm { background: #0D0D11; border: 1px solid var(--border); color: #FFFFFF; padding: 8px 10px; border-radius: 8px; font-size: 13px; }

    /* Preview Container */
    .bottom-grid { display: grid; grid-template-columns: 1fr 1.25fr; gap: 16px; align-items: start; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th { text-align: left; color: var(--muted); font-size: 11.5px; text-transform: uppercase; padding: 8px 10px; border-bottom: 1px solid var(--border); }
    td { padding: 10px; border-bottom: 1px solid rgba(255,255,255,0.05); vertical-align: middle; }
    .preview-meta {
      display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
      margin-bottom: 10px; padding: 10px 12px; border-radius: 10px; background: #101016; border: 1px solid var(--border);
      font-size: 12.5px;
    }
    .preview-scroll {
      height: 640px; overflow-y: auto; background: #09090D; border: 1px solid var(--border);
      border-radius: 12px; padding: 14px; display: flex; flex-direction: column; gap: 14px;
    }
    .preview-page-card { display: flex; flex-direction: column; gap: 6px; }
    .preview-page-label { font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; }
    .preview-page-img { width: 100%; height: auto; border-radius: 8px; background: #FFFFFF; box-shadow: 0 6px 20px rgba(0,0,0,0.45); display: block; }

    /* Modal */
    .modal-bg { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.75); backdrop-filter: blur(6px); align-items: center; justify-content: center; z-index: 999; padding: 20px; }
    .modal-card { background: #18181F; border: 1px solid var(--border); border-radius: 16px; padding: 24px; max-width: 480px; width: 100%; }
    .field { margin-bottom: 14px; }
    .field label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 5px; font-weight: 700; }
    .field input, .field select { width: 100%; background: #0E0E13; border: 1px solid var(--border); color: #FFFFFF; padding: 9px 12px; border-radius: 9px; font-size: 13.5px; }

    @media (max-width: 960px) {
      .stats-grid { grid-template-columns: repeat(2, 1fr); }
      .hero-grid, .bottom-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <div class="brand-dot">🖨️</div>
      <div>
        <h1>Printer of A's — Shop Print Agent</h1>
        <small id="conn-sub">Connecting to cloud...</small>
      </div>
    </div>
    <div class="controls">
      <button id="btn-update-app" class="btn btn-blue" style="display:none; border-color:#38BDF8;" onclick="triggerAppUpdate()">🔄 Update Available</button>
      <button id="btn-stop-resume" class="btn btn-red" onclick="toggleStopPrinting()">⏹ Stop Printing</button>
      <button id="btn-autoprint" class="btn btn-green" onclick="toggleAutoPrint()">Auto-Print: ON</button>
      <button class="btn btn-blue" onclick="runTestPrint()">Test Print</button>
      <button class="btn btn-warn" onclick="injectJam()">Simulate Jam 🧪</button>
      <button class="btn" onclick="openSettings()">Settings ⚙</button>
    </div>
  </header>

  <main class="container">
    <!-- Today's Printed Counters -->
    <section class="stats-grid">
      <div class="stat-card">
        <div class="stat-label">Pages Printed Today</div>
        <div class="stat-value" id="stat-pages" style="color: #10B981;">0</div>
        <div class="stat-sub" id="stat-pages-sub">B&amp;W: 0 · Colour: 0</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Sheets Used Today</div>
        <div class="stat-value" id="stat-sheets">0</div>
        <div class="stat-sub">Accounts for Duplex &amp; N-up</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Jobs Done Today</div>
        <div class="stat-value" id="stat-jobs">0</div>
        <div class="stat-sub" id="stat-rev">Today Revenue: ₹0.00</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Printer Hardware Health</div>
        <div class="stat-value" id="stat-health" style="font-size: 19px; margin-top: 10px;">Checking...</div>
        <div class="stat-sub" id="stat-health-sub">Windows Spooler Monitor</div>
      </div>
    </section>

    <!-- First-Time Printer Setup Banner -->
    <section id="setup-banner" style="display: none; margin-bottom: 18px; padding: 16px 20px; border-radius: 16px; background: rgba(56,189,248,0.12); border: 2px solid rgba(56,189,248,0.45);">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:12px;">
        <div>
          <h2 style="font-size:17px; color:#7DD3FC; margin-bottom:4px;">⚙️ Printer Setup Required First</h2>
          <p style="font-size:13px; color:#E2E8F0;">Auto-Print is safely PAUSED until you select your shop printer (or switch to Virtual Simulator for testing).</p>
        </div>
        <div style="display:flex; gap:10px; flex-wrap:wrap;">
          <button class="btn btn-green" onclick="openSettings()">Configure Printer ⚙</button>
          <button class="btn btn-blue" onclick="enableSimulatorQuick()">Use Virtual Simulator</button>
        </div>
      </div>
    </section>

    <!-- Operator Paused Banner -->
    <section id="operator-pause-banner" style="display: none; margin-bottom: 18px; padding: 16px 20px; border-radius: 16px; background: rgba(245,158,11,0.14); border: 2px solid rgba(245,158,11,0.5);">
      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:12px;">
        <div>
          <h2 style="font-size:17px; color:#FCD34D; margin-bottom:4px;">⏸️ Printing Paused by Shopkeeper</h2>
          <p style="font-size:13px; color:#FEF3C7;">Customers checking the live website queue are currently seeing a "Printing Paused Temporarily" notice. Click Resume whenever you are ready.</p>
        </div>
        <button class="btn btn-green" onclick="resumePrinting()">▶ Resume Printing</button>
      </div>
    </section>

    <!-- Jam / Failure Recovery Box -->
    <section class="fault-banner" id="fault-banner">
      <h2 id="fault-title">⚠️ Print Interrupted / Paper Jam</h2>
      <p id="fault-desc" style="font-size: 13.5px; color: #E2E8F0;"></p>
      <div class="fault-actions">
        <label style="font-size: 12.5px; color: #CBD5E1;">Resume from Page:
          <input type="number" id="fault-start-page" class="input-sm" min="1" value="1">
        </label>
        <button class="btn btn-green" onclick="recoverJob('resume')">Resume Range ▶</button>
        <button class="btn btn-green" onclick="markFaultDone()">✅ Mark Done</button>
        <button class="btn btn-blue" onclick="recoverJob('full')">Reprint Full ↻</button>
        <select id="fault-backup-printer" class="select-sm"></select>
        <button class="btn btn-warn" onclick="recoverJob('switch')">Print on Selected Printer ⇄</button>
        <button class="btn" onclick="rescheduleFault('keep')">Reschedule (#1) ⏭</button>
        <button class="btn btn-red" onclick="rescheduleFault('back')">Move to Back ⏭</button>
      </div>
    </section>

    <!-- Ongoing + Up Next -->
    <section class="hero-grid">
      <div class="panel" id="ongoing-panel">
        <div class="panel-title">
          <span>Now Printing (Ongoing)</span>
          <span id="ongoing-badge" class="pill">Idle</span>
        </div>
        <div id="ongoing-body" style="color: var(--muted); padding: 20px 0;">Waiting for next paid customer job...</div>
      </div>

      <div class="panel">
        <div class="panel-title">
          <span>Up Next in Queue</span>
          <span id="queue-count-pill" class="pill">0 waiting</span>
        </div>
        <div id="upnext-body" style="color: var(--muted); padding: 20px 0;">No queued jobs waiting.</div>
      </div>
    </section>

    <!-- Live Queue & Activity / Today Log -->
    <section class="bottom-grid">
      <div class="panel">
        <div class="panel-title"><span>Live Cached Queue</span></div>
        <div style="overflow-x: auto;">
          <table>
            <thead>
              <tr><th>#</th><th>Document</th><th>Specs</th><th>Cache</th><th>Actions</th></tr>
            </thead>
            <tbody id="queue-tbody">
              <tr><td colspan="5" style="color: var(--muted); text-align:center;">Queue empty</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel">
        <div class="panel-title">
          <span>📄 Live Document Preview</span>
          <button id="btn-preview-follow" class="btn" style="display:none; padding:4px 10px; font-size:11.5px;" onclick="followActivePreview()">↺ Follow Live Job</button>
        </div>

        <div class="preview-meta" id="preview-meta">
          <span style="color: var(--muted);">Waiting for a document to print...</span>
        </div>
        <div class="preview-scroll" id="preview-scroll-box">
          <div style="color: var(--muted); text-align: center; padding: 100px 20px; font-size: 13.5px;">
            No active print job yet. As soon as a customer submits a paid PDF (or you run Test Print), every page will appear here for full scrolling.
          </div>
        </div>
      </div>
    </section>
  </main>

  <!-- Settings Modal -->
  <div class="modal-bg" id="settings-modal" onclick="if(event.target===this)this.style.display='none'">
    <div class="modal-card">
      <h2 style="margin-bottom: 14px; font-size: 18px;">Shop Agent Settings</h2>
      <div class="field"><label>Server URL</label><input id="cfg-url" type="text"></div>
      <div class="field"><label>Station Access Token (PI_TOKEN)</label><input id="cfg-token" type="text"></div>
      <div class="field"><label>Mode</label>
        <select id="cfg-mode">
          <option value="auto">Physical Hardware Printer</option>
          <option value="sim">Virtual Simulator (No Printer)</option>
        </select>
      </div>
      <div class="field"><label>B&amp;W Printer</label><select id="cfg-bw"></select></div>
      <div class="field"><label>Colour Printer</label><select id="cfg-color"></select></div>
      <div class="field" style="display:flex; align-items:center; gap:8px;">
        <input id="cfg-autostart" type="checkbox" style="width:auto;">
        <label style="margin:0;">Start automatically with Windows</label>
      </div>
      <div style="display:flex; justify-content:flex-end; gap:10px; margin-top: 16px;">
        <button class="btn" onclick="document.getElementById('settings-modal').style.display='none'">Cancel</button>
        <button class="btn btn-green" onclick="saveSettings()">Save Settings</button>
      </div>
    </div>
  </div>

  <script>
    let latestState = null;
    let lastKnownQueueIds = new Set();
    let manualPreviewId = null;
    let currentPreviewKey = '';

    function previewQueueJob(jobId) {
      manualPreviewId = jobId;
      if (latestState) renderPreviewPane(latestState);
    }

    function followActivePreview() {
      manualPreviewId = null;
      if (latestState) renderPreviewPane(latestState);
    }

    function playChime() {
      try {
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        const now = ctx.currentTime;
        [587.33, 880].forEach((freq, idx) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = 'sine';
          osc.frequency.setValueAtTime(freq, now + idx * 0.14);
          gain.gain.setValueAtTime(0.08, now + idx * 0.14);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.14 + 0.35);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(now + idx * 0.14); osc.stop(now + idx * 0.14 + 0.36);
        });
      } catch (e) {}
    }

    function esc(s) {
      const d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML;
    }

    async function api(path, body) {
      const res = await fetch(path, {
        method: body === undefined ? 'GET' : 'POST',
        headers: {'Content-Type': 'application/json'},
        body: body === undefined ? undefined : JSON.stringify(body)
      });
      return res.json();
    }

    async function refreshState() {
      try {
        const st = await api('/api/state');
        latestState = st;
        renderState(st);
      } catch (e) {}
    }

    function renderState(st) {
      const s = st.today_stats;
      document.getElementById('stat-pages').textContent = s.pages_today;
      document.getElementById('stat-pages-sub').textContent = `B&W: ${s.bw_pages_today} · Colour: ${s.color_pages_today} (${s.date_ist})`;
      document.getElementById('stat-sheets').textContent = s.sheets_today;
      document.getElementById('stat-jobs').textContent = s.jobs_done_today;
      document.getElementById('stat-rev').textContent = `Today Revenue: ₹${Number(s.revenue_today || 0).toFixed(2)}`;

      const h = st.health;
      const hEl = document.getElementById('stat-health');
      const hColor = h.state === 'ready' || h.state === 'printing' ? '#10B981' : (h.state === 'sim' ? '#38BDF8' : '#EF4444');
      hEl.style.color = hColor;
      hEl.textContent = h.state.toUpperCase().replace('_', ' ');
      document.getElementById('stat-health-sub').textContent = `${h.printer} — ${h.detail}`;

      document.getElementById('conn-sub').textContent = st.connected
        ? `Connected · ${st.settings.pc_name} · v${st.app_version || '1.2.0'}`
        : `Offline / Reconnecting: ${st.last_sync_error || 'Check internet'}`;

      const updBtn = document.getElementById('btn-update-app');
      if (updBtn) {
        if (st.updating_now) {
          updBtn.style.display = 'inline-block';
          updBtn.textContent = '⏳ Updating App...';
          updBtn.disabled = true;
        } else if (st.update_info && st.update_info.version) {
          updBtn.style.display = 'inline-block';
          updBtn.textContent = `🔄 Update to v${st.update_info.version}`;
          updBtn.disabled = false;
        } else {
          updBtn.style.display = 'none';
        }
      }

      const autoBtn = document.getElementById('btn-autoprint');
      const setupDone = !!st.settings.setup_completed;
      const opPaused = !!st.operator_paused;
      const isAuto = setupDone && !!st.settings.auto_print && !opPaused && !st.auto_paused_reason;
      autoBtn.textContent = !setupDone ? 'Auto-Print: SETUP NEEDED' : (isAuto ? 'Auto-Print: ON' : 'Auto-Print: PAUSED');
      autoBtn.className = isAuto ? 'btn btn-green' : 'btn btn-warn';

      const stopBtn = document.getElementById('btn-stop-resume');
      if (stopBtn) {
        stopBtn.textContent = opPaused ? '▶ Resume Printing' : '⏹ Stop Printing';
        stopBtn.className = opPaused ? 'btn btn-green' : 'btn btn-red';
      }
      const opBanner = document.getElementById('operator-pause-banner');
      if (opBanner) opBanner.style.display = opPaused ? 'block' : 'none';

      const sb = document.getElementById('setup-banner');
      if (sb) sb.style.display = setupDone ? 'none' : 'block';

      // Fault Banner
      const fb = document.getElementById('fault-banner');
      if (st.fault_job) {
        fb.style.display = 'block';
        const fj = st.fault_job;
        const resumeAt = Math.min(fj.pages, Math.max(1, (fj.last_printed_page || 0) + 1));
        document.getElementById('fault-title').textContent = `⚠️ Fault on #${fj.id}: ${fj.filename}`;
        document.getElementById('fault-desc').textContent = `${fj.error_message || st.auto_paused_reason} · Total pages: ${fj.pages}`;
        const spInput = document.getElementById('fault-start-page');
        if (document.activeElement !== spInput) spInput.value = resumeAt;
        const sel = document.getElementById('fault-backup-printer');
        const opts = (st.printers || []).map(p => `<option value="${esc(p.name)}">${esc(p.name)} (${esc(p.state)})</option>`).join('');
        sel.innerHTML = opts || `<option value="">Default / Simulator</option>`;
      } else {
        fb.style.display = 'none';
      }

      // Ongoing Card
      const op = document.getElementById('ongoing-panel');
      const ob = document.getElementById('ongoing-body');
      const obadge = document.getElementById('ongoing-badge');
      if (st.active_job) {
        const aj = st.active_job;
        op.className = 'panel ongoing-active';
        obadge.className = 'pill pill-green';
        obadge.textContent = `Queue #${aj.queue_no} · Printing`;
        const pct = aj.total_pages > 0 ? Math.round((aj.current_page / aj.total_pages) * 100) : 15;
        ob.innerHTML = `
          <div class="job-big-title">${esc(aj.filename)}</div>
          <div class="pill-row">
            <span class="pill">${aj.pages}p × ${aj.copies} copy</span>
            <span class="pill">${aj.color === 'color' ? 'Colour' : 'B&W'}</span>
            <span class="pill">${aj.duplex ? 'Duplex' : 'Single-sided'}</span>
            <span class="pill pill-blue">${esc(aj.printer)}</span>
          </div>
          <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
          <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap;">
            <div style="font-size:12.5px; color:#CBD5E1;">${esc(aj.stage)} (${aj.current_page}/${aj.total_pages})</div>
            <div style="display:flex; gap:8px; flex-wrap:wrap;">
              <button class="btn btn-green" style="padding:5px 11px; font-size:12px;" onclick="markJobDone('${esc(aj.id)}')">✅ Done</button>
              <button class="btn btn-red" style="padding:5px 11px; font-size:12px;" onclick="stopPrinting()">⏹ Stop Now</button>
            </div>
          </div>
        `;
      } else {
        op.className = 'panel';
        obadge.className = 'pill';
        obadge.textContent = opPaused ? 'Stopped' : (st.auto_paused_reason ? 'Paused' : 'Idle');
        const resumeInline = opPaused ? `<div style="margin-top:10px;"><button class="btn btn-green" onclick="resumePrinting()">▶ Resume Printing</button></div>` : '';
        ob.innerHTML = `<div style="color: var(--muted); padding: 10px 0;">${st.auto_paused_reason ? 'Paused: ' + esc(st.auto_paused_reason) : 'No print job active right now. Ready for incoming jobs.'}${resumeInline}</div>`;
      }

      // Up Next Card
      const ub = document.getElementById('upnext-body');
      document.getElementById('queue-count-pill').textContent = `${st.queue.length} waiting`;
      if (st.next_job) {
        const nj = st.next_job;
        ub.innerHTML = `
          <div class="job-big-title" style="font-size:17px;">#1 Next: ${esc(nj.filename)}</div>
          <div class="pill-row">
            <span class="pill">${nj.pages}p × ${nj.copies} copy</span>
            <span class="pill">${nj.color === 'color' ? 'Colour' : 'B&W'}</span>
            <span class="pill">${nj.duplex ? 'Duplex' : 'Single'}</span>
            <span class="pill">${nj.paper_size || 'A4'} · ${nj.pages_per_sheet || 1}/sheet</span>
          </div>
          <button class="btn btn-green" onclick="printNow('${nj.id}')">Print Now ▶</button>
        `;
      } else {
        ub.innerHTML = `<div style="color: var(--muted); padding: 14px 0;">Queue is clear. New paid jobs auto-cache here in 2.5s.</div>`;
      }

      // Queue Table + Chime on new job
      const tbody = document.getElementById('queue-tbody');
      const curIds = new Set(st.queue.map(q => q.id));
      if (st.settings.chime_enabled && st.queue.some(q => !lastKnownQueueIds.has(q.id)) && lastKnownQueueIds.size > 0) {
        playChime();
      }
      lastKnownQueueIds = curIds;

      if (st.queue.length === 0) {
        tbody.innerHTML = `<tr><td colspan="5" style="color: var(--muted); text-align:center;">Queue empty</td></tr>`;
      } else {
        tbody.innerHTML = st.queue.map((q, i) => `
          <tr>
            <td><strong>#${i + 1}</strong><br><small style="color:var(--muted);">${esc(q.id)}</small></td>
            <td><strong>${esc(q.filename)}</strong><br><small style="color:var(--muted);">₹${Number(q.amount||0).toFixed(2)}</small></td>
            <td>${q.pages}p × ${q.copies} · ${q.color === 'color' ? 'Colour' : 'B&W'} ${q.duplex ? '· Duplex' : ''}</td>
            <td>${q.local_pdf_path ? '<span class="pill pill-green">Cached ✓</span>' : '<span class="pill">Syncing...</span>'}</td>
            <td style="white-space:nowrap;">
              <button class="btn btn-blue" style="padding:5px 8px; font-size:12px;" title="Preview PDF" onclick="previewQueueJob('${q.id}')">👁</button>
              <button class="btn btn-green" style="padding:5px 9px; font-size:12px;" onclick="printNow('${q.id}')">Print ▶</button>
              <button class="btn" style="padding:5px 9px; font-size:12px;" onclick="rescheduleQueued('${q.id}')">Back ⏭</button>
            </td>
          </tr>
        `).join('');
      }

      renderPreviewPane(st);
    }

    async function renderPreviewPane(st) {
      const metaEl = document.getElementById('preview-meta');
      const boxEl = document.getElementById('preview-scroll-box');
      const followBtn = document.getElementById('btn-preview-follow');

      let pj = st.preview_job;
      if (manualPreviewId) {
        const match = (st.active_job && st.active_job.id === manualPreviewId)
          ? { id: st.active_job.id, filename: st.active_job.filename, pages: st.active_job.total_pages, has_pdf: true, source: 'printing' }
          : (st.queue || []).find(q => q.id === manualPreviewId);
        if (match) {
          pj = { id: match.id, filename: match.filename, pages: match.pages || 1, has_pdf: match.has_pdf !== undefined ? match.has_pdf : !!match.local_pdf_path, source: match.source || 'selected' };
        } else {
          manualPreviewId = null;
        }
      }
      if (followBtn) followBtn.style.display = manualPreviewId ? 'inline-block' : 'none';

      if (!pj) {
        if (currentPreviewKey !== 'none') {
          currentPreviewKey = 'none';
          metaEl.innerHTML = `<span style="color: var(--muted);">Waiting for an active or queued document to preview...</span>`;
          boxEl.innerHTML = `<div style="color: var(--muted); text-align: center; padding: 80px 20px; font-size: 13.5px;">No active print job yet. As soon as a customer submits a paid PDF, all pages will load here for full scroll preview.</div>`;
        }
        return;
      }

      const srcBadge = pj.source === 'printing'
        ? `<span class="pill pill-green">PRINTING NOW</span>`
        : (pj.source === 'fault' ? `<span class="pill" style="background:rgba(239,68,68,0.2);color:#FCA5A5;">PAUSED / STOPPED</span>`
        : `<span class="pill pill-blue">${pj.source === 'selected' ? 'SELECTED' : 'UP NEXT'}</span>`);
      const progText = (st.active_job && st.active_job.id === pj.id)
        ? `Page ${st.active_job.current_page}/${st.active_job.total_pages}`
        : `${pj.pages} page${pj.pages === 1 ? '' : 's'}`;
      metaEl.innerHTML = `
        <div style="display:flex; align-items:center; gap:8px; min-width:0;">
          ${srcBadge}
          <strong style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:260px;">${esc(pj.filename)}</strong>
        </div>
        <span style="color:#CBD5E1; font-weight:700;">${esc(progText)} · Scroll to view all pages</span>
      `;

      const key = `${pj.id}:${pj.has_pdf}:${pj.pages}`;
      if (key === currentPreviewKey) return;
      currentPreviewKey = key;

      if (!pj.has_pdf) {
        boxEl.innerHTML = `<div style="color: var(--muted); text-align: center; padding: 60px 20px;">Downloading PDF from server for local preview...</div>`;
        return;
      }

      try {
        const info = await api(`/api/preview/${encodeURIComponent(pj.id)}/info`);
        if (currentPreviewKey !== key) return;
        if (!info.ok) {
          boxEl.innerHTML = `<div style="color: var(--muted); text-align: center; padding: 60px 20px;">Preview unavailable (${esc(info.error || 'not cached')}).</div>`;
          return;
        }
        if (info.mode === 'images' && info.pages > 0) {
          let html = '';
          for (let p = 1; p <= info.pages; p++) {
            html += `
              <div class="preview-page-card">
                <div class="preview-page-label">Page ${p} of ${info.pages}</div>
                <img class="preview-page-img" src="/api/preview/${encodeURIComponent(pj.id)}/page/${p}?v=${encodeURIComponent(key)}" alt="Page ${p}">
              </div>
            `;
          }
          boxEl.innerHTML = html;
        } else {
          boxEl.innerHTML = `<iframe src="/api/preview/${encodeURIComponent(pj.id)}#toolbar=1&view=FitH" style="width:100%; height:600px; border:0; border-radius:8px; background:#111;"></iframe>`;
        }
      } catch (e) {
        boxEl.innerHTML = `<div style="color: #FCA5A5; text-align: center; padding: 40px 20px;">Could not load PDF preview.</div>`;
      }
    }

    async function toggleStopPrinting() {
      if (latestState && latestState.operator_paused) {
        await resumePrinting();
      } else {
        await stopPrinting();
      }
    }
    async function stopPrinting() {
      await api('/api/stop-printing', {reason: 'Printing paused by shopkeeper'});
      refreshState();
    }
    async function resumePrinting() {
      await api('/api/resume-printing', {});
      refreshState();
    }
    async function markJobDone(jobId) {
      await api('/api/mark-done', {job_id: jobId});
      refreshState();
    }
    async function markFaultDone() {
      if (!latestState || !latestState.fault_job) return;
      await api('/api/mark-done', {job_id: latestState.fault_job.id});
      refreshState();
    }
    async function triggerAppUpdate() {
      const r = await api('/api/self-update', {});
      if (r && r.message) alert(r.message);
      refreshState();
    }

    async function toggleAutoPrint() {
      if (!latestState) return;
      if (!latestState.settings.setup_completed) {
        openSettings();
        return;
      }
      const next = !(latestState.settings.auto_print && !latestState.auto_paused_reason);
      await api('/api/settings', {auto_print: next, clear_pause: true});
      refreshState();
    }
    async function enableSimulatorQuick() {
      await api('/api/settings', {mode: 'sim', setup_completed: true, auto_print: false, clear_pause: true});
      refreshState();
    }
    async function printNow(id) { await api('/api/print-now', {job_id: id}); refreshState(); }
    async function rescheduleQueued(id) { await api('/api/reschedule', {job_id: id, priority: 'back', reason: 'Moved to back by operator'}); refreshState(); }
    async function recoverJob(mode) {
      if (!latestState || !latestState.fault_job) return;
      const jid = latestState.fault_job.id;
      const sp = mode === 'resume' ? parseInt(document.getElementById('fault-start-page').value || '1', 10) : 1;
      const pr = mode === 'switch' ? document.getElementById('fault-backup-printer').value : null;
      await api('/api/recover', {job_id: jid, start_page: sp, override_printer: pr});
      refreshState();
    }
    async function rescheduleFault(priority) {
      if (!latestState || !latestState.fault_job) return;
      await api('/api/reschedule', {job_id: latestState.fault_job.id, priority, reason: latestState.fault_job.error_message || 'Paper jam reschedule'});
      refreshState();
    }
    async function runTestPrint() { await api('/api/test-print', {}); refreshState(); }
    async function injectJam() { await api('/api/simulate-jam', {}); alert('Next print job will simulate a Paper Jam so you can test recovery!'); }

    function openSettings() {
      if (!latestState) return;
      const c = latestState.settings;
      document.getElementById('cfg-url').value = c.server_url || '';
      document.getElementById('cfg-token').value = c.token || '';
      document.getElementById('cfg-mode').value = c.mode || 'auto';
      document.getElementById('cfg-autostart').checked = !!c.auto_start;
      const opts = `<option value="">System Default (Physical Printer Only)</option>` + (latestState.printers || []).map(p => {
        const tag = p.is_virtual
          ? ((p.name || '').toLowerCase().includes('pdf') ? ' [Virtual PDF - Silent Save]' : ' [Virtual App - Avoid]')
          : ` (${esc(p.state)})`;
        return `<option value="${esc(p.name)}">${esc(p.name)}${tag}</option>`;
      }).join('');
      document.getElementById('cfg-bw').innerHTML = opts;
      document.getElementById('cfg-color').innerHTML = opts;
      document.getElementById('cfg-bw').value = c.bw_printer || '';
      document.getElementById('cfg-color').value = c.color_printer || '';
      document.getElementById('settings-modal').style.display = 'flex';
    }

    async function saveSettings() {
      await api('/api/settings', {
        server_url: document.getElementById('cfg-url').value.trim(),
        token: document.getElementById('cfg-token').value.trim(),
        mode: document.getElementById('cfg-mode').value,
        bw_printer: document.getElementById('cfg-bw').value,
        color_printer: document.getElementById('cfg-color').value,
        auto_start: document.getElementById('cfg-autostart').checked,
        setup_completed: true,
        clear_pause: true
      });
      document.getElementById('settings-modal').style.display = 'none';
      refreshState();
    }

    refreshState();
    setInterval(refreshState, 1200);
  </script>
</body>
</html>
"""


def set_windows_autostart(enabled):
    """Registers or removes Windows HKCU Run startup entry when running on Windows."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        exe_cmd = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, "PrinterOfAsAgent", 0, winreg.REG_SZ, exe_cmd)
            else:
                try:
                    winreg.DeleteValue(k, "PrinterOfAsAgent")
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def _fetch_live_ui_html(controller):
    """Fetches newer cloud-hosted UI when online; falls back to bundled DASHBOARD_HTML seamlessly."""
    cache = getattr(controller, "_live_ui_cache", None)
    now = time.time()
    if cache and (now - cache["ts"] < 30):
        return cache["html"]
    try:
        base = (controller.store.get_settings().get("server_url") or "").rstrip("/")
        if base:
            url = f"{base}/api/agent/ui?client_version={AGENT_VERSION}"
            req = urllib.request.Request(url, headers={"User-Agent": "PrinterOfAs-WinAgent/1.2"})
            with urllib.request.urlopen(req, timeout=1.8) as resp:
                html = resp.read().decode("utf-8")
                if "preview-scroll-box" in html and "</html>" in html:
                    controller._live_ui_cache = {"ts": now, "html": html}
                    return html
    except Exception:
        pass
    controller._live_ui_cache = {"ts": now, "html": DASHBOARD_HTML}
    return DASHBOARD_HTML


def create_ui_server(controller, host="127.0.0.1", port=8765):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, obj, code=200):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            ln = int(self.headers.get("Content-Length", 0) or 0)
            raw = self.rfile.read(ln) if ln > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _send_bytes(self, content_type, data_bytes, code=200, extra_headers=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data_bytes)))
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(data_bytes)

        def do_GET(self):
            clean_path = self.path.split("?", 1)[0]
            if clean_path == "/":
                self._send_bytes("text/html; charset=utf-8", _fetch_live_ui_html(controller).encode("utf-8"))
            elif clean_path == "/api/version":
                self._send_json({"ok": True, "version": AGENT_VERSION})
            elif clean_path == "/api/state":
                self._send_json(controller.get_dashboard_state())
            elif clean_path.startswith("/api/preview/"):
                parts = [unquote(p) for p in clean_path[len("/api/preview/"):].split("/") if p]
                job_id = parts[0] if parts else ""
                pdf_path = controller.get_preview_pdf_path(job_id)
                if not pdf_path:
                    self._send_json({"ok": False, "error": "cached pdf not found"}, 404)
                    return
                if len(parts) == 2 and parts[1] == "info":
                    pages = spooler_win.get_pdf_page_count(pdf_path)
                    mode = "images" if spooler_win.HAS_PDFIUM else "iframe"
                    self._send_json({"ok": True, "job_id": job_id, "pages": pages, "mode": mode})
                elif len(parts) == 3 and parts[1] == "page":
                    try:
                        page_num = int(parts[2])
                    except ValueError:
                        self._send_json({"ok": False, "error": "invalid page number"}, 400)
                        return
                    png_bytes = spooler_win.render_pdf_page_png(pdf_path, page_num)
                    if not png_bytes:
                        self._send_json({"ok": False, "error": "page render unavailable"}, 404)
                        return
                    self._send_bytes("image/png", png_bytes, extra_headers={"Cache-Control": "public, max-age=300"})
                elif len(parts) == 1:
                    with open(pdf_path, "rb") as f:
                        pdf_bytes = f.read()
                    self._send_bytes(
                        "application/pdf",
                        pdf_bytes,
                        extra_headers={"Content-Disposition": f'inline; filename="{job_id}.pdf"'},
                    )
                else:
                    self._send_json({"error": "not found"}, 404)
            else:
                self._send_json({"error": "not found"}, 404)

        def do_POST(self):
            data = self._read_json()
            if self.path == "/api/settings":
                if data.pop("clear_pause", False):
                    controller.auto_paused_reason = ""
                    controller.operator_pause_requested = bool(data.get("operator_paused", False))
                    data.setdefault("operator_paused", False)
                updated = controller.store.update_settings(data)
                if "auto_start" in data:
                    set_windows_autostart(bool(data["auto_start"]))
                self._send_json({"ok": True, "settings": updated})
            elif self.path == "/api/stop-printing":
                ok, msg = controller.stop_printing(data.get("reason") or "Printing paused by shopkeeper")
                self._send_json({"ok": ok, "message": msg})
            elif self.path == "/api/resume-printing":
                ok, msg = controller.resume_printing()
                self._send_json({"ok": ok, "message": msg})
            elif self.path == "/api/mark-done":
                ok, msg = controller.mark_job_done_manually(data.get("job_id"))
                self._send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            elif self.path == "/api/print-now":
                controller.print_now(data.get("job_id"))
                self._send_json({"ok": True})
            elif self.path == "/api/recover":
                ok, msg = controller.retry_fault_job(
                    data.get("job_id"),
                    start_page=data.get("start_page", 1),
                    override_printer=data.get("override_printer"),
                )
                self._send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            elif self.path == "/api/reschedule":
                ok, msg = controller.reschedule_job(
                    data.get("job_id"),
                    priority=data.get("priority", "keep"),
                    reason=data.get("reason", "Operator rescheduled"),
                )
                self._send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            elif self.path == "/api/test-print":
                controller.run_diagnostic_print()
                self._send_json({"ok": True})
            elif self.path == "/api/simulate-jam":
                controller.inject_fault_once = True
                controller.add_log("Fault injection armed: next print job will simulate a Paper Jam.", "WARN")
                self._send_json({"ok": True})
            elif self.path == "/api/self-update":
                ok, msg = controller.trigger_self_update()
                self._send_json({"ok": ok, "message": msg}, 200 if ok else 400)
            elif self.path == "/api/shutdown":
                self._send_json({"ok": True})
                import threading
                def _die():
                    time.sleep(0.15)
                    controller.stop()
                    os._exit(0)
                threading.Thread(target=_die, daemon=True).start()
            else:
                self._send_json({"error": "not found"}, 404)

    return ThreadingHTTPServer((host, port), Handler)
