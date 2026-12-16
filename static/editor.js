/* ==========================================================================
   A's Printer — Mobile-First Document Editor & Print Customization
   ========================================================================== */
(function () {
  'use strict';

  const PAPER_DIMS = {
    A4: { w: 595.28, h: 841.89, label: 'A4' },
    A3: { w: 841.89, h: 1190.55, label: 'A3' },
    Letter: { w: 612.0, h: 792.0, label: 'Letter' },
  };

  function getPricingConfig() {
    const p = window.PRINTER_PRICING || {};
    return {
      currency: p.currency || '₹',
      bw: Number(p.bw) || 2.0,
      bw_duplex: Number(p.bw_duplex) || 1.5,
      color: Number(p.color) || 8.0,
    };
  }

  // ---------- Global Upload Card + Editor State ----------
  const state = {
    sourceFilesMeta: [], // [{ file, name, size, isPdf, pages, pdfDoc, imgBitmap, status }]
    editedFile: null,    // File produced after editing/confirming
    editedSummary: '',   // Human summary of edited state
    masterPages: [],     // Full original page list (preserves upload-card selection)
    pages: [],           // Active pages visible in the editor
    currentPageIdx: 0,
    zoom: 1.0,
    selectionMode: false,
    selectionModeType: 'all', // 'all' | 'odd' | 'even' | 'custom' | 'exclude' | 'visual'
    customRangeText: '',
    excludeRangeText: '',
    undoStack: [],
    redoStack: [],
    dirty: false,
    thumbObserver: null,
    renderedThumbs: new Map(), // pageId + key -> dataUrl
    printSettings: {
      paperSize: 'A4',
      color: 'bw',
      sides: 'single',       // 'single' | 'double'
      orientation: 'portrait', // 'portrait' | 'landscape'
      copies: 1,
      pagesPerSheet: 1,      // 1 | 2 | 4 | 6
      quality: 'normal',     // 'normal' | 'high'
    },
    activeScreen: 'editor',  // 'editor' | 'settings' | 'confirm'
    cropDraft: null,
    filterDraft: { filter: 'original', scope: 'current' },
    rotateScope: 'current',
    pagesPanelDraft: null,
    confirmAction: null,
  };

  let uidCounter = 1;
  function nextUid() {
    return 'p_' + (uidCounter++);
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text == null ? '' : String(text);
    return div.innerHTML;
  }

  function formatBytes(bytes) {
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
    return (bytes / 1024).toFixed(1) + ' KB';
  }

  function clonePages(pages) {
    return pages.map(p => ({
      id: p.id,
      sourceIndex: p.sourceIndex,
      sourcePageNum: p.sourcePageNum,
      origNum: p.origNum,
      rotation: p.rotation,
      crop: p.crop ? { ...p.crop } : null,
      filter: p.filter,
      selected: p.selected,
    }));
  }

  function pushUndoSnapshot() {
    state.undoStack.push({
      pages: clonePages(state.pages),
      currentPageIdx: state.currentPageIdx,
      selectionModeType: state.selectionModeType,
      customRangeText: state.customRangeText,
      excludeRangeText: state.excludeRangeText,
    });
    if (state.undoStack.length > 35) state.undoStack.shift();
    state.redoStack = [];
    state.dirty = true;
    const selOrig = new Set(state.pages.filter(p => p.selected).map(p => p.origNum));
    state.masterPages.forEach(mp => { mp.selected = selOrig.has(mp.origNum); });
    updateUndoRedoUI();
    updateSaveStatusUI();
  }

  function performUndo() {
    if (!state.undoStack.length) return;
    state.redoStack.push({
      pages: clonePages(state.pages),
      currentPageIdx: state.currentPageIdx,
      selectionModeType: state.selectionModeType,
      customRangeText: state.customRangeText,
      excludeRangeText: state.excludeRangeText,
    });
    const snap = state.undoStack.pop();
    state.pages = snap.pages;
    state.currentPageIdx = Math.max(0, Math.min(snap.currentPageIdx, state.pages.length - 1));
    state.selectionModeType = snap.selectionModeType;
    state.customRangeText = snap.customRangeText;
    state.excludeRangeText = snap.excludeRangeText;
    state.dirty = state.undoStack.length > 0;
    const selOrig = new Set(state.pages.filter(p => p.selected).map(p => p.origNum));
    state.masterPages.forEach(mp => { mp.selected = selOrig.has(mp.origNum); });
    updateUndoRedoUI();
    updateSaveStatusUI();
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  function performRedo() {
    if (!state.redoStack.length) return;
    state.undoStack.push({
      pages: clonePages(state.pages),
      currentPageIdx: state.currentPageIdx,
      selectionModeType: state.selectionModeType,
      customRangeText: state.customRangeText,
      excludeRangeText: state.excludeRangeText,
    });
    const snap = state.redoStack.pop();
    state.pages = snap.pages;
    state.currentPageIdx = Math.max(0, Math.min(snap.currentPageIdx, state.pages.length - 1));
    state.selectionModeType = snap.selectionModeType;
    state.customRangeText = snap.customRangeText;
    state.excludeRangeText = snap.excludeRangeText;
    state.dirty = true;
    const selOrig = new Set(state.pages.filter(p => p.selected).map(p => p.origNum));
    state.masterPages.forEach(mp => { mp.selected = selOrig.has(mp.origNum); });
    updateUndoRedoUI();
    updateSaveStatusUI();
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  function updateUndoRedoUI() {
    const undoBtn = document.getElementById('mde-btn-undo');
    const redoBtn = document.getElementById('mde-btn-redo');
    if (undoBtn) undoBtn.disabled = state.undoStack.length === 0;
    if (redoBtn) redoBtn.disabled = state.redoStack.length === 0;
  }

  function updateSaveStatusUI() {
    const el = document.getElementById('mde-save-status');
    if (!el) return;
    if (state.dirty) {
      el.textContent = 'Unsaved edits';
      el.classList.add('is-dirty');
    } else {
      el.textContent = 'Saved';
      el.classList.remove('is-dirty');
    }
  }

  // ---------- Source Loading & Upload Card Integration ----------
  let metadataLoadVersion = 0;

  async function inspectSelectedFiles(files) {
    const version = ++metadataLoadVersion;
    state.editedFile = null;
    state.editedSummary = '';
    state.masterPages = [];
    state.pages = [];
    state.sourceFilesMeta = files.map(f => {
      const lower = f.name.toLowerCase();
      const isPdf = f.type === 'application/pdf' || lower.endsWith('.pdf');
      return {
        file: f,
        name: f.name,
        size: f.size,
        isPdf,
        pages: isPdf ? null : 1,
        pdfDoc: null,
        imgEl: null,
        status: isPdf ? 'Reading...' : 'Ready',
      };
    });

    renderUploadCard();

    for (let i = 0; i < state.sourceFilesMeta.length; i++) {
      if (version !== metadataLoadVersion) return;
      const meta = state.sourceFilesMeta[i];
      if (meta.isPdf && window.pdfjsLib) {
        try {
          const buf = await meta.file.arrayBuffer();
          const pdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
          if (version !== metadataLoadVersion) {
            pdfDoc.destroy();
            return;
          }
          meta.pdfDoc = pdfDoc;
          meta.pages = pdfDoc.numPages;
          meta.status = 'Ready';
        } catch (err) {
          console.warn('Could not inspect PDF pages:', err);
          meta.pages = 0;
          meta.status = 'Invalid PDF';
        }
      } else if (!meta.isPdf) {
        meta.status = 'Ready';
      }
      renderUploadCard();
    }
  }

  function renderUploadCard() {
    const card = document.getElementById('file-selected-card');
    const listContainer = document.getElementById('file-list-container');
    const summaryText = document.getElementById('file-summary-text');
    const submitBtn = document.getElementById('btn-submit');
    const submitText = document.getElementById('btn-submit-text');
    const dropzoneText = document.getElementById('dropzone-main-text');
    const docHeader = document.getElementById('mde-upload-doc-header');
    if (!card || !listContainer) return;

    const files = state.sourceFilesMeta;
    if (!files || files.length === 0) {
      card.style.display = 'none';
      if (submitBtn) submitBtn.style.display = 'none';
      if (dropzoneText) dropzoneText.textContent = 'Click to choose PDFs or images, or drag them here';
      return;
    }

    card.style.display = 'block';
    if (submitBtn) submitBtn.style.display = 'inline-flex';
    if (dropzoneText) dropzoneText.textContent = '+ Drop or click to add more files';

    let totalBytes = 0;
    let totalPages = 0;
    let readingAny = false;
    files.forEach(m => {
      totalBytes += m.size;
      if (m.pages == null) readingAny = true;
      else totalPages += m.pages;
    });

    const displayName = state.editedFile
      ? state.editedFile.name
      : (files.length === 1 ? files[0].name : `${files[0].name} (+${files.length - 1} more)`);

    const displayPages = state.editedFile
      ? state.pages.filter(p => p.selected).length
      : totalPages;

    const statusLabel = state.editedFile
      ? 'Edited · Ready'
      : (readingAny ? 'Reading pages...' : 'Ready');

    if (docHeader) {
      docHeader.innerHTML = `
        <div class="mde-doc-header-left">
          <div class="mde-pdf-badge" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <polyline points="14 2 14 8 20 8"></polyline>
              <line x1="8" y1="13" x2="16" y2="13"></line>
              <line x1="8" y1="17" x2="13" y2="17"></line>
            </svg>
          </div>
          <div class="mde-doc-meta">
            <div class="mde-doc-title" title="${escapeHtml(displayName)}">${escapeHtml(displayName)}</div>
            <div class="mde-doc-sub">
              <span>${readingAny ? 'Counting pages...' : `${displayPages} ${displayPages === 1 ? 'page' : 'pages'}`}</span>
              <span>·</span>
              <span>${formatBytes(state.editedFile ? state.editedFile.size : totalBytes)}</span>
              <span class="mde-status-pill ${state.editedFile ? 'is-edited' : ''}">${escapeHtml(statusLabel)}</span>
            </div>
          </div>
        </div>
      `;
    }

    listContainer.innerHTML = '';
    files.forEach((meta, index) => {
      const item = document.createElement('div');
      item.className = 'file-list-item';
      const pageLabel = meta.pages == null ? '...' : `${meta.pages} ${meta.pages === 1 ? 'pg' : 'pgs'}`;
      item.innerHTML = `
        <div class="file-item-left">
          <div class="file-mini-icon">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <polyline points="14 2 14 8 20 8"></polyline>
            </svg>
          </div>
          <div class="file-item-info">
            <span class="file-item-name" title="${escapeHtml(meta.name)}">${escapeHtml(meta.name)}</span>
            <span class="file-item-size">${formatBytes(meta.size)} · ${pageLabel} · ${escapeHtml(meta.status)}</span>
          </div>
        </div>
        <button type="button" class="btn-remove-file" onclick="removeSelectedFile(${index})" aria-label="Remove ${escapeHtml(meta.name)}" title="Remove document">✕</button>
      `;
      listContainer.appendChild(item);
    });

    const docLabel = files.length === 1 ? '1 document' : `${files.length} documents`;
    if (summaryText) {
      summaryText.textContent = state.editedFile
        ? `${state.editedSummary || 'Edited PDF ready'} (${formatBytes(state.editedFile.size)})`
        : `${docLabel} · ${readingAny ? '...' : totalPages + ' pages'} (${formatBytes(totalBytes)})`;
    }
    if (submitText) {
      submitText.textContent = state.editedFile
        ? 'Continue to Checkout'
        : `Continue with ${docLabel}`;
    }
  }

  async function ensureSourcesAndPagesInitialized() {
    if (!state.sourceFilesMeta.length) return false;
    if (!window.pdfjsLib) {
      alert('PDF viewer library is still loading. Please try again in a moment.');
      return false;
    }

    // Ensure all PDFs and images are loaded before building virtual page list
    for (let i = 0; i < state.sourceFilesMeta.length; i++) {
      const meta = state.sourceFilesMeta[i];
      if (meta.isPdf && !meta.pdfDoc) {
        try {
          const buf = await meta.file.arrayBuffer();
          meta.pdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
          meta.pages = meta.pdfDoc.numPages;
          meta.status = 'Ready';
        } catch (err) {
          alert(`Could not open ${meta.name} as a PDF.`);
          return false;
        }
      } else if (!meta.isPdf && !meta.imgEl) {
        meta.imgEl = await loadImageElement(meta.file);
      }
    }

    if (!state.masterPages || state.masterPages.length === 0) {
      buildInitialPagesFromSources();
    }
    return true;
  }

  function hasPageEditsOrSelection() {
    if (!state.pages.length) return false;
    if (state.pages.length !== state.masterPages.length) return true;
    return state.pages.some((p, idx) =>
      !p.selected || p.origNum !== idx + 1 || p.rotation !== 0 || p.crop !== null || (p.filter && p.filter !== 'original')
    );
  }

  async function openSelectPagesDirectly() {
    const ok = await ensureSourcesAndPagesInitialized();
    if (!ok) return;
    openPagesToPrintPanel('upload');
  }

  // ---------- Open Full-Screen Mobile Document Editor ----------
  async function openDocumentEditor() {
    const dialog = document.getElementById('mde-dialog');
    if (!dialog) return;
    const ok = await ensureSourcesAndPagesInitialized();
    if (!ok) return;

    state.preEditSnapshot = {
      pages: clonePages(state.pages),
      masterPages: clonePages(state.masterPages),
      currentPageIdx: state.currentPageIdx,
    };
    state.undoStack = [];
    state.redoStack = [];
    state.dirty = false;

    state.activeScreen = 'editor';
    switchEditorScreen('editor');

    const titleEl = document.getElementById('mde-doc-name');
    if (titleEl) {
      titleEl.textContent = state.sourceFilesMeta.length === 1
        ? state.sourceFilesMeta[0].name
        : `${state.sourceFilesMeta[0].name} (+${state.sourceFilesMeta.length - 1})`;
    }

    if (!dialog.open) {
      dialog.showModal();
    }
    updateUndoRedoUI();
    updateSaveStatusUI();
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  // ---------- Open Preview & Print Flow ----------
  async function openPreviewAndPrint() {
    const dialog = document.getElementById('mde-dialog');
    if (!dialog) return;
    const ok = await ensureSourcesAndPagesInitialized();
    if (!ok) return;

    state.dirty = false;
    switchEditorScreen('preview');
    if (!dialog.open) {
      dialog.showModal();
    }
  }

  async function renderSheetPreviewList(containerEl, activePages, options = {}) {
    if (!containerEl) return;
    const {
      cardClass = 'mde-preview-page-card',
      sheetPixelWidth = 600,
      showBadge = true,
      applyPrintColor = true,
    } = options;

    const s = state.printSettings;
    const nup = s.pagesPerSheet || 1;
    const basePaper = PAPER_DIMS[s.paperSize] || PAPER_DIMS.A4;
    const targetW = s.orientation === 'landscape' ? basePaper.h : basePaper.w;
    const targetH = s.orientation === 'landscape' ? basePaper.w : basePaper.h;

    const gridMap = {
      1: [1, 1],
      2: s.orientation === 'landscape' ? [2, 1] : [1, 2],
      4: [2, 2],
      6: s.orientation === 'landscape' ? [3, 2] : [2, 3],
    };
    const [cols, rows] = gridMap[nup] || [1, 1];
    const perSheet = cols * rows;
    const totalSheets = Math.max(0, Math.ceil(activePages.length / perSheet));

    const sheetW = sheetPixelWidth;
    const sheetH = Math.round(sheetW * (targetH / targetW));
    const scaleFactor = sheetW / targetW;
    const margin = (nup > 1 ? 18 : 12) * scaleFactor;
    const cellW = (sheetW - margin * (cols + 1)) / cols;
    const cellH = (sheetH - margin * (rows + 1)) / rows;

    containerEl.innerHTML = '';

    for (let sheetIdx = 0; sheetIdx < totalSheets; sheetIdx++) {
      const slice = activePages.slice(sheetIdx * perSheet, (sheetIdx + 1) * perSheet);
      const card = document.createElement('div');
      card.className = cardClass;

      const canvas = document.createElement('canvas');
      canvas.width = sheetW;
      canvas.height = sheetH;
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(0, 0, sheetW, sheetH);

      card.appendChild(canvas);
      if (showBadge) {
        const badge = document.createElement('span');
        badge.className = 'mde-preview-page-badge';
        badge.textContent = `Sheet ${sheetIdx + 1} of ${totalSheets}`;
        card.appendChild(badge);
      }
      containerEl.appendChild(card);

      const drawSheet = async () => {
        for (let pos = 0; pos < slice.length; pos++) {
          const pageObj = slice[pos];
          const col = pos % cols;
          const rowFromTop = Math.floor(pos / cols);
          const cellX = margin + col * (cellW + margin);
          const cellY = margin + rowFromTop * (cellH + margin);

          try {
            const pageCanvas = await renderPageToCanvas(pageObj, Math.max(280, Math.round(cellW * 1.4)), {
              includeCrop: true,
              includeFilter: true,
            });
            const fitScale = Math.min(cellW / Math.max(1, pageCanvas.width), cellH / Math.max(1, pageCanvas.height));
            const dw = pageCanvas.width * fitScale;
            const dh = pageCanvas.height * fitScale;
            const dx = cellX + (cellW - dw) / 2;
            const dy = cellY + (cellH - dh) / 2;
            ctx.drawImage(pageCanvas, dx, dy, dw, dh);
            pageCanvas.width = 0;
            pageCanvas.height = 0;
          } catch (err) {
            console.warn('Sheet preview page render error:', err);
          }
        }
        if (applyPrintColor && s.color === 'bw') {
          applyCanvasFilter(ctx, sheetW, sheetH, 'grayscale');
        }
      };

      if ('IntersectionObserver' in window) {
        const io = new IntersectionObserver((entries) => {
          if (entries[0].isIntersecting) {
            io.disconnect();
            drawSheet();
          }
        }, { root: containerEl, rootMargin: '260px' });
        io.observe(card);
      } else {
        drawSheet();
      }
    }
  }

  function renderPreviewAndPrintScreen() {
    const activePages = state.pages.filter(p => p.selected);
    const listEl = document.getElementById('mde-preview-scroll-list');
    const titleEl = document.getElementById('mde-preview-doc-name');
    const subEl = document.getElementById('mde-preview-sub');
    const specPillEl = document.getElementById('mde-preview-spec-pill');
    const metaEl = document.getElementById('mde-preview-summary-meta');
    const pagesBadgeEl = document.getElementById('mde-preview-summary-pages');
    const goSettingsBtn = document.getElementById('mde-btn-go-settings');

    const s = state.printSettings;
    const perSheet = s.pagesPerSheet || 1;
    const totalSheets = Math.max(0, Math.ceil(activePages.length / perSheet));

    const docName = state.sourceFilesMeta.length === 1
      ? state.sourceFilesMeta[0].name
      : `${state.sourceFilesMeta[0].name} (+${state.sourceFilesMeta.length - 1})`;
    if (titleEl) titleEl.textContent = `Preview & Print · ${docName}`;
    const sheetLabel = `${totalSheets} ${totalSheets === 1 ? 'sheet' : 'sheets'}`;
    const pageLabel = `${activePages.length} ${activePages.length === 1 ? 'page' : 'pages'}`;
    if (subEl) subEl.textContent = perSheet > 1 ? `${sheetLabel} (${pageLabel})` : `${pageLabel} ready`;
    if (specPillEl) {
      specPillEl.textContent = `${s.paperSize} · ${s.orientation === 'landscape' ? 'Landscape' : 'Portrait'} · ${perSheet}/sheet · ${s.color === 'color' ? 'Full Colour' : 'Black & White'}`;
    }
    if (metaEl) metaEl.textContent = hasPageEditsOrSelection() ? formatSelectedPagesSummary() : 'Showing actual printed page layout';
    if (pagesBadgeEl) pagesBadgeEl.textContent = perSheet > 1 ? sheetLabel : pageLabel;
    if (goSettingsBtn) goSettingsBtn.disabled = activePages.length === 0;

    const targetW = Math.min(720, Math.max(460, ((listEl ? listEl.clientWidth : 375) - 32) * 1.4));
    renderSheetPreviewList(listEl, activePages, {
      cardClass: 'mde-preview-page-card',
      sheetPixelWidth: targetW,
      showBadge: true,
      applyPrintColor: true,
    });
  }

  function loadImageElement(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Image load failed')); };
      img.src = url;
    });
  }

  function buildInitialPagesFromSources() {
    const pages = [];
    let origNum = 1;
    state.sourceFilesMeta.forEach((meta, sIdx) => {
      const count = meta.isPdf ? (meta.pages || 0) : 1;
      for (let p = 1; p <= count; p++) {
        pages.push({
          id: nextUid(),
          sourceIndex: sIdx,
          sourcePageNum: p,
          origNum: origNum++,
          rotation: 0,
          crop: null,
          filter: 'original',
          selected: true,
        });
      }
    });
    state.masterPages = clonePages(pages);
    state.pages = pages;
    state.currentPageIdx = 0;
    state.zoom = 1.0;
    state.selectionMode = false;
    state.selectionModeType = 'all';
    state.customRangeText = '';
    state.excludeRangeText = '';
    state.undoStack = [];
    state.redoStack = [];
    state.dirty = false;
    state.renderedThumbs.clear();
    updateSelectionModeBtnUI();
  }

  function switchEditorScreen(screenName) {
    state.activeScreen = screenName;
    ['editor', 'preview', 'settings', 'confirm'].forEach(name => {
      const el = document.getElementById(`mde-screen-${name}`);
      if (el) el.classList.toggle('is-active', name === screenName);
    });
    if (screenName === 'preview') {
      renderPreviewAndPrintScreen();
    } else if (screenName === 'settings') {
      syncPrintSettingsUI();
    } else if (screenName === 'confirm') {
      renderFinalConfirmation();
    }
  }

  // ---------- Pixel Filters & Canvas Rendering ----------
  function applyCanvasFilter(ctx, width, height, filterName) {
    if (!filterName || filterName === 'original') return;
    const imgData = ctx.getImageData(0, 0, width, height);
    const d = imgData.data;

    if (filterName === 'grayscale') {
      for (let i = 0; i < d.length; i += 4) {
        const g = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
        d[i] = d[i + 1] = d[i + 2] = g;
      }
    } else if (filterName === 'bw') {
      for (let i = 0; i < d.length; i += 4) {
        const g = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
        const v = g > 148 ? 255 : 0;
        d[i] = d[i + 1] = d[i + 2] = v;
      }
    } else if (filterName === 'high-contrast') {
      const contrast = 1.65;
      const intercept = 128 * (1 - contrast);
      for (let i = 0; i < d.length; i += 4) {
        const g = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
        let v = g * contrast + intercept;
        if (v > 235) v = 255;
        else if (v < 20) v = 0;
        d[i] = d[i + 1] = d[i + 2] = v;
      }
    }
    ctx.putImageData(imgData, 0, 0);
  }

  // Render a single page object onto a fresh offscreen canvas with rotation + optional crop + optional filter
  async function renderPageToCanvas(pageObj, targetWidth, options = {}) {
    const { includeCrop = true, includeFilter = true } = options;
    const meta = state.sourceFilesMeta[pageObj.sourceIndex];
    const tmpCanvas = document.createElement('canvas');
    const tmpCtx = tmpCanvas.getContext('2d', { willReadFrequently: true });

    if (meta.isPdf) {
      const pdfPage = await meta.pdfDoc.getPage(pageObj.sourcePageNum);
      const baseVp = pdfPage.getViewport({ scale: 1, rotation: (pdfPage.rotate + pageObj.rotation) % 360 });
      const scale = Math.max(0.25, Math.min(3.0, targetWidth / Math.max(1, baseVp.width)));
      const vp = pdfPage.getViewport({ scale, rotation: (pdfPage.rotate + pageObj.rotation) % 360 });
      tmpCanvas.width = Math.max(1, Math.round(vp.width));
      tmpCanvas.height = Math.max(1, Math.round(vp.height));
      tmpCtx.fillStyle = '#FFFFFF';
      tmpCtx.fillRect(0, 0, tmpCanvas.width, tmpCanvas.height);
      await pdfPage.render({ canvasContext: tmpCtx, viewport: vp }).promise;
    } else {
      const img = meta.imgEl || await loadImageElement(meta.file);
      meta.imgEl = img;
      const rot = ((pageObj.rotation % 360) + 360) % 360;
      const rawW = img.naturalWidth || img.width;
      const rawH = img.naturalHeight || img.height;
      const rotW = (rot === 90 || rot === 270) ? rawH : rawW;
      const rotH = (rot === 90 || rot === 270) ? rawW : rawH;
      const scale = Math.min(1.0, targetWidth / Math.max(1, rotW));
      const outW = Math.max(1, Math.round(rotW * scale));
      const outH = Math.max(1, Math.round(rotH * scale));
      tmpCanvas.width = outW;
      tmpCanvas.height = outH;
      tmpCtx.fillStyle = '#FFFFFF';
      tmpCtx.fillRect(0, 0, outW, outH);
      tmpCtx.save();
      tmpCtx.translate(outW / 2, outH / 2);
      tmpCtx.rotate((rot * Math.PI) / 180);
      const drawW = (rot === 90 || rot === 270) ? outH : outW;
      const drawH = (rot === 90 || rot === 270) ? outW : outH;
      tmpCtx.drawImage(img, -drawW / 2, -drawH / 2, drawW, drawH);
      tmpCtx.restore();
    }

    if (includeFilter && pageObj.filter && pageObj.filter !== 'original') {
      applyCanvasFilter(tmpCtx, tmpCanvas.width, tmpCanvas.height, pageObj.filter);
    }

    if (includeCrop && pageObj.crop) {
      const c = pageObj.crop;
      const sx = Math.max(0, Math.round(c.x * tmpCanvas.width));
      const sy = Math.max(0, Math.round(c.y * tmpCanvas.height));
      const sw = Math.max(4, Math.min(tmpCanvas.width - sx, Math.round(c.w * tmpCanvas.width)));
      const sh = Math.max(4, Math.min(tmpCanvas.height - sy, Math.round(c.h * tmpCanvas.height)));
      const croppedCanvas = document.createElement('canvas');
      croppedCanvas.width = sw;
      croppedCanvas.height = sh;
      const cCtx = croppedCanvas.getContext('2d', { willReadFrequently: true });
      cCtx.fillStyle = '#FFFFFF';
      cCtx.fillRect(0, 0, sw, sh);
      cCtx.drawImage(tmpCanvas, sx, sy, sw, sh, 0, 0, sw, sh);
      tmpCanvas.width = 0;
      tmpCanvas.height = 0;
      return croppedCanvas;
    }

    return tmpCanvas;
  }

  let mainRenderToken = 0;
  async function renderMainPreview() {
    const pageObj = state.pages[state.currentPageIdx];
    const canvas = document.getElementById('mde-preview-canvas');
    const stage = document.getElementById('mde-preview-stage');
    const viewportEl = document.getElementById('mde-preview-viewport');
    const loadingEl = document.getElementById('mde-preview-loading');
    const indicatorEl = document.getElementById('mde-page-indicator');
    const prevBtn = document.getElementById('mde-btn-prev');
    const nextBtn = document.getElementById('mde-btn-next');
    const zoomLabel = document.getElementById('mde-zoom-label');

    if (!pageObj || !canvas || !viewportEl) return;

    const token = ++mainRenderToken;
    if (indicatorEl) indicatorEl.textContent = `Page ${state.currentPageIdx + 1} of ${state.pages.length}`;
    if (prevBtn) prevBtn.disabled = state.currentPageIdx <= 0;
    if (nextBtn) nextBtn.disabled = state.currentPageIdx >= state.pages.length - 1;
    if (zoomLabel) zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
    if (stage) stage.classList.toggle('is-excluded', !pageObj.selected);
    if (loadingEl) loadingEl.classList.add('is-visible');

    updateSelectedSummaryUI();

    try {
      const availW = Math.max(260, viewportEl.clientWidth - 28);
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const renderW = Math.round(availW * Math.min(2.2, Math.max(1.2, state.zoom)) * dpr);
      const rendered = await renderPageToCanvas(pageObj, renderW, { includeCrop: true, includeFilter: true });
      if (token !== mainRenderToken) {
        rendered.width = 0;
        rendered.height = 0;
        return;
      }

      canvas.width = rendered.width;
      canvas.height = rendered.height;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(rendered, 0, 0);
      rendered.width = 0;
      rendered.height = 0;

      // Fit to viewport width * zoom while preserving aspect ratio
      const baseDisplayW = Math.min(availW, 640);
      const availH = Math.max(240, viewportEl.clientHeight - 28);
      const aspect = canvas.height / Math.max(1, canvas.width);
      let fitW = baseDisplayW;
      if (fitW * aspect > availH && state.zoom <= 1.01) {
        fitW = availH / aspect;
      }
      canvas.style.width = `${Math.round(fitW * state.zoom)}px`;
      canvas.style.maxWidth = state.zoom > 1.01 ? 'none' : '100%';
    } catch (err) {
      console.error('Preview render failed:', err);
    } finally {
      if (token === mainRenderToken && loadingEl) {
        loadingEl.classList.remove('is-visible');
      }
    }
  }

  function updateSelectedSummaryUI() {
    const selectedCount = state.pages.filter(p => p.selected).length;
    const total = state.pages.length;
    const label = document.getElementById('mde-selected-count');
    if (label) label.textContent = `${selectedCount} of ${total} selected`;
    const doneBtn = document.getElementById('mde-btn-editor-done');
    if (doneBtn) {
      doneBtn.disabled = selectedCount === 0;
      doneBtn.textContent = selectedCount > 0 ? `Done ✓` : 'Select at least 1 page';
    }
  }

  // ---------- Virtualized Thumbnail Strip ----------
  function getThumbCacheKey(pageObj) {
    const c = pageObj.crop ? `${pageObj.crop.x.toFixed(2)},${pageObj.crop.y.toFixed(2)},${pageObj.crop.w.toFixed(2)},${pageObj.crop.h.toFixed(2)}` : '0';
    return `${pageObj.id}_${pageObj.rotation}_${pageObj.filter}_${c}`;
  }

  function renderThumbnailStrip(rebuildDom = false) {
    const strip = document.getElementById('mde-thumb-strip');
    if (!strip) return;

    if (rebuildDom) {
      if (state.thumbObserver) {
        state.thumbObserver.disconnect();
        state.thumbObserver = null;
      }
      strip.innerHTML = '';

      state.pages.forEach((pageObj, idx) => {
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'mde-thumb-item';
        item.dataset.idx = String(idx);
        item.dataset.pageId = pageObj.id;
        item.setAttribute('aria-label', `Page ${idx + 1}`);

        item.innerHTML = `
          <div class="mde-thumb-box">
            <canvas class="mde-thumb-canvas"></canvas>
            <span class="mde-thumb-check" aria-hidden="true">✓</span>
          </div>
          <span class="mde-thumb-num">${idx + 1}</span>
        `;

        // Tap + Long-Press detection
        let pressTimer = null;
        let longPressed = false;

        item.addEventListener('pointerdown', (e) => {
          if (e.button && e.button !== 0) return;
          longPressed = false;
          pressTimer = setTimeout(() => {
            longPressed = true;
            if (!state.selectionMode) {
              state.selectionMode = true;
              updateSelectionModeBtnUI();
            }
            togglePageSelected(idx);
          }, 420);
        });

        const clearPress = () => {
          if (pressTimer) {
            clearTimeout(pressTimer);
            pressTimer = null;
          }
        };

        item.addEventListener('pointerup', clearPress);
        item.addEventListener('pointercancel', clearPress);
        item.addEventListener('pointermove', clearPress);

        item.addEventListener('click', () => {
          if (longPressed) {
            longPressed = false;
            return;
          }
          if (state.selectionMode) {
            togglePageSelected(idx);
          } else {
            goToPage(idx);
          }
        });

        strip.appendChild(item);
      });

      setupThumbObserver(strip);
    }

    syncThumbStates();
  }

  function setupThumbObserver(strip) {
    if (!('IntersectionObserver' in window)) {
      strip.querySelectorAll('.mde-thumb-item').forEach((el, idx) => drawThumbnailCanvas(el, idx));
      return;
    }

    state.thumbObserver = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          const el = entry.target;
          const idx = parseInt(el.dataset.idx, 10);
          drawThumbnailCanvas(el, idx);
          state.thumbObserver.unobserve(el);
        }
      });
    }, { root: strip, rootMargin: '180px' });

    strip.querySelectorAll('.mde-thumb-item').forEach(el => state.thumbObserver.observe(el));
  }

  async function drawThumbnailCanvas(itemEl, idx) {
    const pageObj = state.pages[idx];
    if (!pageObj) return;
    const canvas = itemEl.querySelector('canvas.mde-thumb-canvas');
    if (!canvas) return;

    const key = getThumbCacheKey(pageObj);
    if (itemEl.dataset.renderedKey === key) return;

    try {
      const rendered = await renderPageToCanvas(pageObj, 140, { includeCrop: true, includeFilter: true });
      canvas.width = rendered.width;
      canvas.height = rendered.height;
      canvas.getContext('2d').drawImage(rendered, 0, 0);
      rendered.width = 0;
      rendered.height = 0;
      itemEl.dataset.renderedKey = key;
    } catch (err) {
      console.warn('Thumbnail render failed:', err);
    }
  }

  function syncThumbStates() {
    const strip = document.getElementById('mde-thumb-strip');
    if (!strip) return;
    const items = strip.querySelectorAll('.mde-thumb-item');
    items.forEach((item, idx) => {
      const p = state.pages[idx];
      if (!p) return;
      item.classList.toggle('is-current', idx === state.currentPageIdx);
      item.classList.toggle('is-selected', Boolean(p.selected));
      if (idx === state.currentPageIdx) {
        item.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
      }
    });
    updateSelectedSummaryUI();
  }

  function goToPage(idx) {
    if (idx < 0 || idx >= state.pages.length) return;
    state.currentPageIdx = idx;
    syncThumbStates();
    renderMainPreview();
  }

  function togglePageSelected(idx) {
    if (!state.pages[idx]) return;
    pushUndoSnapshot();
    state.pages[idx].selected = !state.pages[idx].selected;
    state.selectionModeType = 'visual';
    syncThumbStates();
    if (idx === state.currentPageIdx) {
      const stage = document.getElementById('mde-preview-stage');
      if (stage) stage.classList.toggle('is-excluded', !state.pages[idx].selected);
    }
  }

  function updateSelectionModeBtnUI() {
    const btn = document.getElementById('mde-btn-select-mode');
    if (!btn) return;
    btn.classList.toggle('is-active', state.selectionMode);
    btn.textContent = state.selectionMode ? '✓ Selecting' : 'Select Pages';
  }

  // ---------- Pinch-to-Zoom & Zoom Controls ----------
  function setupPreviewGestures() {
    const viewport = document.getElementById('mde-preview-viewport');
    if (!viewport) return;

    let pinchStartDist = 0;
    let pinchStartZoom = 1.0;

    viewport.addEventListener('touchstart', (e) => {
      if (e.touches.length === 2) {
        pinchStartDist = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY
        );
        pinchStartZoom = state.zoom;
      }
    }, { passive: true });

    viewport.addEventListener('touchmove', (e) => {
      if (e.touches.length === 2 && pinchStartDist > 0) {
        const dist = Math.hypot(
          e.touches[0].clientX - e.touches[1].clientX,
          e.touches[0].clientY - e.touches[1].clientY
        );
        const nextZoom = Math.max(0.6, Math.min(2.8, pinchStartZoom * (dist / pinchStartDist)));
        state.zoom = nextZoom;
        const canvas = document.getElementById('mde-preview-canvas');
        const zoomLabel = document.getElementById('mde-zoom-label');
        if (zoomLabel) zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
        if (canvas) {
          const availW = Math.max(260, viewport.clientWidth - 28);
          canvas.style.width = `${Math.round(Math.min(availW, 640) * state.zoom)}px`;
          canvas.style.maxWidth = state.zoom > 1.01 ? 'none' : '100%';
        }
      }
    }, { passive: true });
  }

  // ---------- Dialog Helper (light dismiss fallback for Safari) ----------
  function setupSheetLightDismiss(dialog) {
    if (!dialog || dialog.dataset.dismissBound) return;
    dialog.dataset.dismissBound = '1';
    if (!('closedBy' in HTMLDialogElement.prototype) && dialog.getAttribute('closedby') === 'any') {
      let pressedOutside = false;
      const outside = (e) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      dialog.addEventListener('pointerdown', (e) => { pressedOutside = outside(e); });
      dialog.addEventListener('pointerup', (e) => { if (pressedOutside && outside(e)) dialog.close(); });
    }
  }

  function showConfirm(title, message, confirmLabel, isDanger) {
    return new Promise((resolve) => {
      const dlg = document.getElementById('mde-confirm-dialog');
      const tEl = document.getElementById('mde-confirm-title');
      const mEl = document.getElementById('mde-confirm-msg');
      const okBtn = document.getElementById('mde-confirm-ok');
      const cancelBtn = document.getElementById('mde-confirm-cancel');
      if (!dlg) { resolve(window.confirm(message)); return; }

      tEl.textContent = title;
      mEl.textContent = message;
      okBtn.textContent = confirmLabel || 'Confirm';
      okBtn.style.background = isDanger ? '#EF4444' : 'var(--accent)';
      okBtn.style.color = isDanger ? '#FFFFFF' : '#111215';

      const onClose = () => {
        const val = dlg.returnValue;
        dlg.returnValue = '';
        dlg.removeEventListener('close', onClose);
        resolve(val === 'confirm');
      };
      dlg.addEventListener('close', onClose);
      dlg.showModal();
      if (cancelBtn) cancelBtn.focus();
    });
  }

  // ---------- Crop Tool ----------
  async function openCropTool() {
    const pageObj = state.pages[state.currentPageIdx];
    const dlg = document.getElementById('mde-crop-dialog');
    const canvas = document.getElementById('mde-crop-canvas');
    if (!pageObj || !dlg || !canvas) return;

    const existing = pageObj.crop ? { ...pageObj.crop } : { x: 0.06, y: 0.06, w: 0.88, h: 0.88 };
    state.cropDraft = { ...existing, previewCropped: false };

    const scopeSelBtn = document.getElementById('mde-crop-apply-selected');
    const selCount = state.pages.filter(p => p.selected).length;
    if (scopeSelBtn) {
      scopeSelBtn.textContent = `Apply to Selected (${selCount})`;
      scopeSelBtn.disabled = selCount === 0;
    }

    dlg.showModal();
    const rendered = await renderPageToCanvas(pageObj, 700, { includeCrop: false, includeFilter: true });
    canvas.width = rendered.width;
    canvas.height = rendered.height;
    canvas.getContext('2d').drawImage(rendered, 0, 0);
    rendered.width = 0;
    rendered.height = 0;

    updateCropRectUI();
  }

  function updateCropRectUI() {
    const rectEl = document.getElementById('mde-crop-rect');
    const c = state.cropDraft;
    if (!rectEl || !c) return;
    rectEl.style.left = (c.x * 100) + '%';
    rectEl.style.top = (c.y * 100) + '%';
    rectEl.style.width = (c.w * 100) + '%';
    rectEl.style.height = (c.h * 100) + '%';
  }

  function setupCropInteractions() {
    const container = document.getElementById('mde-crop-container');
    const rectEl = document.getElementById('mde-crop-rect');
    if (!container || !rectEl) return;

    let dragMode = null; // 'move' | 'nw' | 'ne' | 'sw' | 'se'
    let startX = 0, startY = 0;
    let startCrop = null;
    let boxW = 1, boxH = 1;

    container.addEventListener('pointerdown', (e) => {
      const handle = e.target.closest('.mde-crop-handle');
      if (handle) {
        dragMode = handle.dataset.handle;
      } else if (e.target === rectEl) {
        dragMode = 'move';
      } else {
        return;
      }
      e.preventDefault();
      const bounds = container.getBoundingClientRect();
      boxW = Math.max(1, bounds.width);
      boxH = Math.max(1, bounds.height);
      startX = e.clientX;
      startY = e.clientY;
      startCrop = { ...state.cropDraft };
      e.target.setPointerCapture(e.pointerId);
    });

    container.addEventListener('pointermove', (e) => {
      if (!dragMode || !startCrop) return;
      e.preventDefault();
      const dx = (e.clientX - startX) / boxW;
      const dy = (e.clientY - startY) / boxH;
      const minSize = 0.12;
      let { x, y, w, h } = startCrop;

      if (dragMode === 'move') {
        x = Math.max(0, Math.min(1 - w, x + dx));
        y = Math.max(0, Math.min(1 - h, y + dy));
      } else {
        let right = x + w;
        let bottom = y + h;
        if (dragMode.includes('n')) {
          y = Math.max(0, Math.min(bottom - minSize, y + dy));
        }
        if (dragMode.includes('s')) {
          bottom = Math.min(1, Math.max(y + minSize, bottom + dy));
        }
        if (dragMode.includes('w')) {
          x = Math.max(0, Math.min(right - minSize, x + dx));
        }
        if (dragMode.includes('e')) {
          right = Math.min(1, Math.max(x + minSize, right + dx));
        }
        w = right - x;
        h = bottom - y;
      }

      state.cropDraft.x = x;
      state.cropDraft.y = y;
      state.cropDraft.w = w;
      state.cropDraft.h = h;
      updateCropRectUI();
    });

    const endDrag = () => { dragMode = null; startCrop = null; };
    container.addEventListener('pointerup', endDrag);
    container.addEventListener('pointercancel', endDrag);
  }

  function applyCrop(scope) {
    const c = state.cropDraft;
    if (!c) return;
    const isFull = c.x <= 0.01 && c.y <= 0.01 && c.w >= 0.98 && c.h >= 0.98;
    const finalCrop = isFull ? null : { x: c.x, y: c.y, w: c.w, h: c.h };

    pushUndoSnapshot();
    if (scope === 'selected') {
      state.pages.forEach(p => {
        if (p.selected) p.crop = finalCrop ? { ...finalCrop } : null;
      });
    } else {
      state.pages[state.currentPageIdx].crop = finalCrop ? { ...finalCrop } : null;
    }

    document.getElementById('mde-crop-dialog').close();
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  // ---------- Filters Bottom Sheet ----------
  async function openFiltersSheet() {
    const pageObj = state.pages[state.currentPageIdx];
    const dlg = document.getElementById('mde-filter-dialog');
    if (!pageObj || !dlg) return;

    state.filterDraft.filter = pageObj.filter || 'original';
    state.filterDraft.scope = 'current';
    updateFilterScopeUI();
    updateFilterCardsSelectionUI();

    dlg.showModal();

    // Render live previews for each of the 4 filters
    const baseThumb = await renderPageToCanvas(pageObj, 180, { includeCrop: true, includeFilter: false });
    const filterNames = ['original', 'bw', 'grayscale', 'high-contrast'];
    filterNames.forEach(fName => {
      const targetImg = document.getElementById(`mde-filter-preview-${fName}`);
      if (!targetImg) return;
      const tmp = document.createElement('canvas');
      tmp.width = baseThumb.width;
      tmp.height = baseThumb.height;
      const ctx = tmp.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(baseThumb, 0, 0);
      applyCanvasFilter(ctx, tmp.width, tmp.height, fName);
      targetImg.src = tmp.toDataURL('image/jpeg', 0.85);
      tmp.width = 0;
      tmp.height = 0;
    });
    baseThumb.width = 0;
    baseThumb.height = 0;
  }

  function updateFilterCardsSelectionUI() {
    document.querySelectorAll('.mde-filter-card').forEach(btn => {
      btn.classList.toggle('is-selected', btn.dataset.filter === state.filterDraft.filter);
    });
  }

  function updateFilterScopeUI() {
    const selCount = state.pages.filter(p => p.selected).length;
    const btnCur = document.getElementById('mde-filter-scope-current');
    const btnSel = document.getElementById('mde-filter-scope-selected');
    if (btnCur) btnCur.classList.toggle('is-active', state.filterDraft.scope === 'current');
    if (btnSel) {
      btnSel.classList.toggle('is-active', state.filterDraft.scope === 'selected');
      btnSel.textContent = `Selected (${selCount})`;
      btnSel.disabled = selCount === 0;
    }
  }

  function applyFilterDraft(resetToOriginal = false) {
    const targetFilter = resetToOriginal ? 'original' : state.filterDraft.filter;
    pushUndoSnapshot();
    if (state.filterDraft.scope === 'selected') {
      state.pages.forEach(p => { if (p.selected) p.filter = targetFilter; });
    } else {
      state.pages[state.currentPageIdx].filter = targetFilter;
    }
    document.getElementById('mde-filter-dialog').close();
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  // ---------- Rotate Bottom Sheet ----------
  function openRotateSheet() {
    const dlg = document.getElementById('mde-rotate-dialog');
    if (!dlg) return;
    state.rotateScope = 'current';
    updateRotateScopeUI();
    dlg.showModal();
  }

  function updateRotateScopeUI() {
    const selCount = state.pages.filter(p => p.selected).length;
    const btnCur = document.getElementById('mde-rotate-scope-current');
    const btnSel = document.getElementById('mde-rotate-scope-selected');
    if (btnCur) btnCur.classList.toggle('is-active', state.rotateScope === 'current');
    if (btnSel) {
      btnSel.classList.toggle('is-active', state.rotateScope === 'selected');
      btnSel.textContent = `Selected (${selCount})`;
      btnSel.disabled = selCount === 0;
    }
  }

  function applyRotate(deltaDeg) {
    pushUndoSnapshot();
    if (state.rotateScope === 'selected') {
      state.pages.forEach(p => {
        if (p.selected) p.rotation = ((p.rotation + deltaDeg) % 360 + 360) % 360;
      });
    } else {
      const p = state.pages[state.currentPageIdx];
      p.rotation = ((p.rotation + deltaDeg) % 360 + 360) % 360;
    }
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  // ---------- More Menu: Delete, Duplicate, Reorder, Reset ----------
  function openMoreSheet() {
    const dlg = document.getElementById('mde-more-dialog');
    if (!dlg) return;
    const delCurBtn = document.getElementById('mde-more-delete-current');
    if (delCurBtn) delCurBtn.disabled = state.pages.length <= 1;
    dlg.showModal();
  }

  async function deleteCurrentPage() {
    if (state.pages.length <= 1) {
      alert('At least 1 page must remain in the document.');
      return;
    }
    const pageNum = state.currentPageIdx + 1;
    const ok = await showConfirm(
      `Delete Page ${pageNum}?`,
      'This removes the page from your edited document. You can still Undo inside the editor.',
      'Delete Page',
      true
    );
    if (!ok) return;

    document.getElementById('mde-more-dialog').close();
    pushUndoSnapshot();
    state.pages.splice(state.currentPageIdx, 1);
    if (state.currentPageIdx >= state.pages.length) {
      state.currentPageIdx = state.pages.length - 1;
    }
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  function duplicateCurrentPage() {
    const cur = state.pages[state.currentPageIdx];
    if (!cur) return;
    document.getElementById('mde-more-dialog').close();
    pushUndoSnapshot();
    const copy = {
      id: nextUid(),
      sourceIndex: cur.sourceIndex,
      sourcePageNum: cur.sourcePageNum,
      origNum: cur.origNum,
      rotation: cur.rotation,
      crop: cur.crop ? { ...cur.crop } : null,
      filter: cur.filter,
      selected: true,
    };
    state.pages.splice(state.currentPageIdx + 1, 0, copy);
    state.currentPageIdx += 1;
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  function resetCurrentPage() {
    const cur = state.pages[state.currentPageIdx];
    if (!cur) return;
    document.getElementById('mde-more-dialog').close();
    pushUndoSnapshot();
    cur.rotation = 0;
    cur.crop = null;
    cur.filter = 'original';
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  async function resetAllEdits() {
    const ok = await showConfirm(
      'Reset All Edits?',
      'This restores the original pages, order, and settings for this document.',
      'Reset All',
      true
    );
    if (!ok) return;
    document.getElementById('mde-more-dialog').close();
    buildInitialPagesFromSources();
    updateUndoRedoUI();
    updateSaveStatusUI();
    renderThumbnailStrip(true);
    renderMainPreview();
  }

  // ---------- Reorder Pages Sheet ----------
  async function openReorderSheet() {
    document.getElementById('mde-more-dialog').close();
    const dlg = document.getElementById('mde-reorder-dialog');
    if (!dlg) return;
    await renderReorderList();
    dlg.showModal();
  }

  async function renderReorderList() {
    const listEl = document.getElementById('mde-reorder-list');
    if (!listEl) return;
    listEl.innerHTML = '';

    for (let idx = 0; idx < state.pages.length; idx++) {
      const p = state.pages[idx];
      const row = document.createElement('div');
      row.className = 'mde-reorder-row';
      row.innerHTML = `
        <div class="mde-reorder-left">
          <img class="mde-reorder-thumb" id="mde-ro-img-${idx}" alt="Page ${idx + 1}">
          <div>
            <div style="font-weight:700; font-size:14px;">Position ${idx + 1}</div>
            <div style="font-size:12px; color:var(--text-muted);">Original page ${p.origNum} · ${p.selected ? 'Included' : 'Excluded'}</div>
          </div>
        </div>
        <div class="mde-reorder-btns">
          <button type="button" class="mde-ctrl-btn" ${idx === 0 ? 'disabled' : ''} data-move="-1" data-idx="${idx}" aria-label="Move page ${idx + 1} up">↑</button>
          <button type="button" class="mde-ctrl-btn" ${idx === state.pages.length - 1 ? 'disabled' : ''} data-move="1" data-idx="${idx}" aria-label="Move page ${idx + 1} down">↓</button>
        </div>
      `;
      listEl.appendChild(row);

      // Populate mini thumbnail asynchronously
      renderPageToCanvas(p, 76, { includeCrop: true, includeFilter: true }).then(c => {
        const imgEl = document.getElementById(`mde-ro-img-${idx}`);
        if (imgEl) imgEl.src = c.toDataURL('image/jpeg', 0.8);
        c.width = 0;
        c.height = 0;
      }).catch(() => {});
    }

    listEl.querySelectorAll('button[data-move]').forEach(btn => {
      btn.addEventListener('click', () => {
        const idx = parseInt(btn.dataset.idx, 10);
        const dir = parseInt(btn.dataset.move, 10);
        const nextIdx = idx + dir;
        if (nextIdx < 0 || nextIdx >= state.pages.length) return;
        pushUndoSnapshot();
        const [moved] = state.pages.splice(idx, 1);
        state.pages.splice(nextIdx, 0, moved);
        if (state.currentPageIdx === idx) state.currentPageIdx = nextIdx;
        else if (state.currentPageIdx === nextIdx) state.currentPageIdx = idx;
        renderReorderList();
        renderThumbnailStrip(true);
        renderMainPreview();
      });
    });
  }

  // ---------- Pages to Print Panel (7 Options) ----------
  function parsePageRanges(inputStr, maxPages) {
    const trimmed = (inputStr || '').trim();
    if (!trimmed) return { valid: false, indices: [], error: 'Enter page numbers or ranges (e.g. 1-5, 8).' };

    const parts = trimmed.split(',');
    const seen = new Set();
    const indices = [];

    for (const rawPart of parts) {
      const part = rawPart.trim();
      if (!part) return { valid: false, indices: [], error: 'Remove extra commas in page range.' };

      const singleMatch = /^(\d+)$/.exec(part);
      const rangeMatch = /^(\d+)\s*-\s*(\d+)$/.exec(part);

      if (singleMatch) {
        const num = parseInt(singleMatch[1], 10);
        if (num < 1 || num > maxPages) {
          return { valid: false, indices: [], error: `Page ${num} is out of bounds (1–${maxPages}).` };
        }
        if (!seen.has(num - 1)) {
          seen.add(num - 1);
          indices.push(num - 1);
        }
      } else if (rangeMatch) {
        const start = parseInt(rangeMatch[1], 10);
        const end = parseInt(rangeMatch[2], 10);
        if (start < 1 || end > maxPages || start > end) {
          return { valid: false, indices: [], error: `Invalid range "${part}" (valid: 1–${maxPages}).` };
        }
        for (let n = start; n <= end; n++) {
          if (!seen.has(n - 1)) {
            seen.add(n - 1);
            indices.push(n - 1);
          }
        }
      } else {
        return { valid: false, indices: [], error: `Invalid syntax "${part}". Use numbers and hyphens like 1-5, 8.` };
      }
    }
    return { valid: true, indices, error: '' };
  }

  function openPagesToPrintPanel(source = 'editor') {
    const dlg = document.getElementById('mde-pages-dialog');
    if (!dlg) return;

    const panelPages = source === 'upload' ? state.masterPages : state.pages;
    state.pagesPanelDraft = {
      source,
      pages: panelPages,
      mode: state.selectionModeType || 'all',
      selectedFlags: panelPages.map(p => Boolean(p.selected)),
      customRangeText: state.customRangeText || '',
      excludeRangeText: state.excludeRangeText || '',
      error: '',
    };

    const customInput = document.getElementById('mde-custom-range-input');
    const excludeInput = document.getElementById('mde-exclude-range-input');
    if (customInput) customInput.value = state.pagesPanelDraft.customRangeText;
    if (excludeInput) excludeInput.value = state.pagesPanelDraft.excludeRangeText;

    renderPagesPanelUI(true);
    dlg.showModal();
  }

  function setPagesPanelMode(mode) {
    const d = state.pagesPanelDraft;
    if (!d) return;
    d.mode = mode;
    d.error = '';

    const panelPages = d.pages || state.pages;
    const total = panelPages.length;
    if (mode === 'all') {
      d.selectedFlags = Array(total).fill(true);
    } else if (mode === 'odd') {
      d.selectedFlags = panelPages.map((_, idx) => (idx + 1) % 2 === 1);
    } else if (mode === 'even') {
      d.selectedFlags = panelPages.map((_, idx) => (idx + 1) % 2 === 0);
    } else if (mode === 'custom') {
      applyCustomRangeDraft();
    } else if (mode === 'exclude') {
      applyExcludeRangeDraft();
    }
    renderPagesPanelUI(false);
  }

  function applyCustomRangeDraft() {
    const d = state.pagesPanelDraft;
    const panelPages = (d && d.pages) ? d.pages : state.pages;
    const input = document.getElementById('mde-custom-range-input');
    d.customRangeText = input ? input.value : '';
    const parsed = parsePageRanges(d.customRangeText, panelPages.length);
    if (!parsed.valid) {
      d.error = parsed.error;
      return false;
    }
    d.error = '';
    const set = new Set(parsed.indices);
    d.selectedFlags = panelPages.map((_, idx) => set.has(idx));
    return true;
  }

  function applyExcludeRangeDraft() {
    const d = state.pagesPanelDraft;
    const panelPages = (d && d.pages) ? d.pages : state.pages;
    const input = document.getElementById('mde-exclude-range-input');
    d.excludeRangeText = input ? input.value : '';
    if (!d.excludeRangeText.trim()) {
      d.error = 'Enter pages to exclude (e.g. 3, 7, 12-14).';
      return false;
    }
    const parsed = parsePageRanges(d.excludeRangeText, panelPages.length);
    if (!parsed.valid) {
      d.error = parsed.error;
      return false;
    }
    const excluded = new Set(parsed.indices);
    const remaining = panelPages.length - excluded.size;
    if (remaining <= 0) {
      d.error = 'You cannot exclude every page.';
      return false;
    }
    d.error = '';
    d.selectedFlags = panelPages.map((_, idx) => !excluded.has(idx));
    return true;
  }

  function renderPagesPanelUI(rebuildGrid = false) {
    const d = state.pagesPanelDraft;
    if (!d) return;
    const panelPages = d.pages || state.pages;

    document.querySelectorAll('#mde-pages-dialog .mde-mode-btn').forEach(btn => {
      btn.classList.toggle('is-active', btn.dataset.mode === d.mode);
    });

    const customWrap = document.getElementById('mde-custom-range-wrap');
    const excludeWrap = document.getElementById('mde-exclude-range-wrap');
    const errEl = document.getElementById('mde-pages-range-error');
    if (customWrap) customWrap.style.display = d.mode === 'custom' ? 'block' : 'none';
    if (excludeWrap) excludeWrap.style.display = d.mode === 'exclude' ? 'block' : 'none';
    if (errEl) {
      errEl.textContent = d.error || '';
      errEl.style.display = d.error ? 'block' : 'none';
    }

    const selCount = d.selectedFlags.filter(Boolean).length;
    const total = panelPages.length;
    const summaryEl = document.getElementById('mde-pages-summary');
    const applyBtn = document.getElementById('mde-pages-apply');
    if (summaryEl) summaryEl.textContent = `${selCount} of ${total} pages selected`;
    if (applyBtn) {
      applyBtn.disabled = selCount === 0 || Boolean(d.error);
      applyBtn.textContent = `Apply Selection (${selCount} ${selCount === 1 ? 'page' : 'pages'})`;
    }

    const grid = document.getElementById('mde-visual-grid');
    if (!grid) return;

    if (rebuildGrid) {
      grid.innerHTML = '';
      panelPages.forEach((p, idx) => {
        const card = document.createElement('button');
        card.type = 'button';
        card.className = 'mde-visual-card';
        card.dataset.idx = String(idx);
        card.innerHTML = `
          <div class="mde-visual-thumb">
            <canvas id="mde-vis-canvas-${idx}"></canvas>
          </div>
          <span style="font-size:12px; font-weight:700;">Page ${idx + 1}</span>
        `;
        card.addEventListener('click', () => {
          d.mode = 'visual';
          d.error = '';
          d.selectedFlags[idx] = !d.selectedFlags[idx];
          renderPagesPanelUI(false);
        });
        grid.appendChild(card);

        // Lazy render via IntersectionObserver
        if ('IntersectionObserver' in window) {
          const io = new IntersectionObserver((entries) => {
            if (entries[0].isIntersecting) {
              io.disconnect();
              renderPageToCanvas(p, 130, { includeCrop: true, includeFilter: true }).then(c => {
                const target = document.getElementById(`mde-vis-canvas-${idx}`);
                if (target) {
                  target.width = c.width;
                  target.height = c.height;
                  target.getContext('2d').drawImage(c, 0, 0);
                }
                c.width = 0; c.height = 0;
              }).catch(() => {});
            }
          }, { root: document.querySelector('#mde-pages-dialog .mde-sheet-body'), rootMargin: '140px' });
          io.observe(card);
        }
      });
    }

    grid.querySelectorAll('.mde-visual-card').forEach((card, idx) => {
      card.classList.toggle('is-selected', Boolean(d.selectedFlags[idx]));
    });
  }

  async function applyPagesSelection() {
    const d = state.pagesPanelDraft;
    if (!d) return;
    if (d.mode === 'custom' && !applyCustomRangeDraft()) {
      renderPagesPanelUI(false);
      return;
    }
    if (d.mode === 'exclude' && !applyExcludeRangeDraft()) {
      renderPagesPanelUI(false);
      return;
    }

    state.selectionModeType = d.mode;
    state.customRangeText = d.customRangeText;
    state.excludeRangeText = d.excludeRangeText;

    const editorDlg = document.getElementById('mde-dialog');
    if (d.source !== 'upload' && editorDlg && editorDlg.open) {
      // Selection made inside Edit Document -> keep only selected pages visible
      pushUndoSnapshot();
      state.pages = state.pages
        .filter((_, idx) => Boolean(d.selectedFlags[idx]))
        .map(p => ({ ...p, selected: true }));
      const selectedOrigSet = new Set(state.pages.map(p => p.origNum));
      state.masterPages.forEach(mp => {
        mp.selected = selectedOrigSet.has(mp.origNum);
      });
      state.currentPageIdx = 0;
      document.getElementById('mde-pages-dialog').close();
      renderThumbnailStrip(true);
      renderMainPreview();
      return;
    }

    // Opened directly from the Upload Card ("Select Pages")
    state.masterPages.forEach((mp, idx) => {
      mp.selected = Boolean(d.selectedFlags[idx]);
    });
    const existingByOrig = new Map(state.pages.map(p => [p.origNum, p]));
    state.pages = state.masterPages
      .filter(mp => mp.selected)
      .map(mp => {
        const prev = existingByOrig.get(mp.origNum);
        return prev
          ? { ...prev, selected: true }
          : { ...mp, crop: mp.crop ? { ...mp.crop } : null, selected: true };
      });
    state.currentPageIdx = 0;
    state.undoStack = [];
    state.redoStack = [];

    const applyBtn = document.getElementById('mde-pages-apply');
    const prevBtnText = applyBtn ? applyBtn.textContent : '';
    if (applyBtn) {
      applyBtn.disabled = true;
      applyBtn.textContent = 'Applying Selection...';
    }
    try {
      if (hasPageEditsOrSelection()) {
        const editedPdf = await buildEditedPdfFile();
        state.editedFile = editedPdf;
        state.editedSummary = `${formatSelectedPagesSummary()} · Selected`;
      } else {
        state.editedFile = null;
        state.editedSummary = '';
      }
      state.dirty = false;
      updateUndoRedoUI();
      updateSaveStatusUI();
      renderUploadCard();
      document.getElementById('mde-pages-dialog').close();
    } catch (err) {
      alert('Could not apply page selection: ' + err.message);
    } finally {
      if (applyBtn) {
        applyBtn.disabled = false;
        applyBtn.textContent = prevBtnText;
      }
    }
  }

  // ---------- Print Settings & Pricing Integration ----------
  function computePrintTotals() {
    const pricing = getPricingConfig();
    const selectedPages = state.pages.filter(p => p.selected);
    const selectedCount = selectedPages.length;
    const s = state.printSettings;
    const effectiveSheets = Math.max(0, Math.ceil(selectedCount / Math.max(1, s.pagesPerSheet)));
    const isBwDuplex = (s.color === 'bw' && s.sides === 'double');
    const unitRate = s.color === 'color' ? pricing.color : (isBwDuplex ? pricing.bw_duplex : pricing.bw);
    const total = Math.round(effectiveSheets * s.copies * unitRate * 100) / 100;
    return { pricing, selectedCount, effectiveSheets, unitRate, total };
  }

  function syncPrintSettingsUI() {
    const s = state.printSettings;
    document.querySelectorAll('#mde-screen-settings [data-setting]').forEach(btn => {
      const key = btn.dataset.setting;
      const val = btn.dataset.value;
      btn.classList.toggle('is-active', String(s[key]) === String(val));
    });

    const copiesValEl = document.getElementById('mde-copies-val');
    if (copiesValEl) copiesValEl.textContent = String(s.copies);

    const { pricing, selectedCount, effectiveSheets, unitRate, total } = computePrintTotals();
    const metaEl = document.getElementById('mde-settings-summary-meta');
    const priceEl = document.getElementById('mde-settings-summary-price');
    const nupNote = s.pagesPerSheet > 1
      ? `${selectedCount} pages → ${effectiveSheets} sheet${effectiveSheets === 1 ? '' : 's'} (${s.pagesPerSheet}/sheet)`
      : `${selectedCount} ${selectedCount === 1 ? 'page' : 'pages'}`;
    const modeNote = `${s.color === 'color' ? 'Colour' : 'B&W'} · ${s.sides === 'double' ? 'Double-sided' : 'Single-sided'}`;

    if (metaEl) metaEl.textContent = `${nupNote} × ${s.copies} ${s.copies === 1 ? 'copy' : 'copies'} · ${modeNote} (${pricing.currency}${unitRate}/pg)`;
    if (priceEl) priceEl.textContent = `${pricing.currency}${total.toFixed(2)}`;
  }

  function formatSelectedPagesSummary() {
    const selectedPages = state.pages.filter(p => p.selected);
    const totalOrig = state.masterPages.length || state.pages.length;
    if (selectedPages.length === totalOrig && state.pages.every((p, idx) => p.origNum === idx + 1)) {
      return `All ${totalOrig} pages`;
    }
    if (selectedPages.length === 0) return 'None';
    const nums = selectedPages.map(p => p.origNum);
    const ranges = [];
    let start = nums[0], prev = nums[0];
    for (let i = 1; i < nums.length; i++) {
      if (nums[i] === prev + 1) {
        prev = nums[i];
      } else {
        ranges.push(start === prev ? `${start}` : `${start}–${prev}`);
        start = prev = nums[i];
      }
    }
    ranges.push(start === prev ? `${start}` : `${start}–${prev}`);
    return `Pages ${ranges.join(', ')} (${nums.length})`;
  }

  function renderFinalConfirmation() {
    const s = state.printSettings;
    const activePages = state.pages.filter(p => p.selected);
    const { pricing, selectedCount, effectiveSheets, total } = computePrintTotals();
    const docName = state.sourceFilesMeta.length === 1
      ? state.sourceFilesMeta[0].name
      : `${state.sourceFilesMeta[0].name} (+${state.sourceFilesMeta.length - 1} more)`;

    const stripEl = document.getElementById('mde-confirm-sheets-strip');
    const sheetsLabelEl = document.getElementById('mde-confirm-sheets-label');
    if (sheetsLabelEl) {
      sheetsLabelEl.textContent = `${effectiveSheets} ${effectiveSheets === 1 ? 'sheet' : 'sheets'} · ${s.paperSize} ${s.orientation === 'landscape' ? 'Landscape' : 'Portrait'}`;
    }
    if (stripEl) {
      renderSheetPreviewList(stripEl, activePages, {
        cardClass: 'mde-confirm-sheet-card',
        sheetPixelWidth: 300,
        showBadge: true,
        applyPrintColor: true,
      });
    }

    const tableBody = document.getElementById('mde-confirm-summary-body');
    if (tableBody) {
      const rows = [
        ['Document', docName],
        ['Selected Pages', formatSelectedPagesSummary()],
        ['Printed Pages', s.pagesPerSheet > 1 ? `${effectiveSheets} (${selectedCount} pages @ ${s.pagesPerSheet}/sheet)` : `${effectiveSheets}`],
        ['Paper Size', s.paperSize],
        ['Colour', s.color === 'color' ? 'Full Colour' : 'Black & White'],
        ['Sides', s.sides === 'double' ? 'Double-sided (Duplex)' : 'Single-sided'],
        ['Orientation', s.orientation === 'landscape' ? 'Landscape' : 'Portrait'],
        ['Paper Quality', s.quality === 'high' ? 'High' : 'Normal'],
        ['Copies', `${s.copies}`],
      ];
      tableBody.innerHTML = rows.map(([k, v]) => `<tr><th>${escapeHtml(k)}</th><td>${escapeHtml(v)}</td></tr>`).join('');
    }
    const priceEl = document.getElementById('mde-confirm-total-price');
    if (priceEl) priceEl.textContent = `${pricing.currency}${total.toFixed(2)}`;
  }

  // ---------- Real Export via pdf-lib & Canvas ----------
  function computePdfCropBounds(srcBox, srcRotDeg, userRotDeg, crop) {
    // Map normalized post-rotation screen crop {x,y,w,h} back to unrotated PDF box coordinates
    const totalRot = ((srcRotDeg + userRotDeg) % 360 + 360) % 360;
    const u0 = crop.x, v0 = crop.y;
    const u1 = crop.x + crop.w, v1 = crop.y + crop.h;

    let sx0, sy0, sx1, sy1;
    if (totalRot === 0) {
      sx0 = u0; sx1 = u1; sy0 = v0; sy1 = v1;
    } else if (totalRot === 90) {
      sx0 = v0; sx1 = v1; sy0 = 1 - u1; sy1 = 1 - u0;
    } else if (totalRot === 180) {
      sx0 = 1 - u1; sx1 = 1 - u0; sy0 = 1 - v1; sy1 = 1 - v0;
    } else {
      sx0 = 1 - v1; sx1 = 1 - v0; sy0 = u0; sy1 = u1;
    }

    const bx = srcBox.x || 0;
    const by = srcBox.y || 0;
    const bw = srcBox.width;
    const bh = srcBox.height;

    const left = bx + sx0 * bw;
    const right = bx + sx1 * bw;
    const top = by + (1 - sy0) * bh;
    const bottom = by + (1 - sy1) * bh;

    return {
      left: Math.min(left, right),
      bottom: Math.min(bottom, top),
      right: Math.max(left, right),
      top: Math.max(bottom, top),
    };
  }

  async function buildEditedPdfFile(onProgress) {
    if (!window.PDFLib) throw new Error('PDF editor library failed to load.');
    const { PDFDocument, degrees } = window.PDFLib;

    const selectedPages = state.pages.filter(p => p.selected);
    if (!selectedPages.length) throw new Error('No pages selected.');

    const s = state.printSettings;
    const nup = s.pagesPerSheet || 1;
    const basePaper = PAPER_DIMS[s.paperSize] || PAPER_DIMS.A4;
    const targetW = s.orientation === 'landscape' ? basePaper.h : basePaper.w;
    const targetH = s.orientation === 'landscape' ? basePaper.w : basePaper.h;

    // Preload source PDFDocuments for vector copying
    const loadedPdfLibDocs = new Map();
    for (let i = 0; i < state.sourceFilesMeta.length; i++) {
      const meta = state.sourceFilesMeta[i];
      if (meta.isPdf) {
        const buf = await meta.file.arrayBuffer();
        loadedPdfLibDocs.set(i, await PDFDocument.load(buf, { ignoreEncryption: true }));
      }
    }

    // Step 1: Build single-page normalized document preserving exact page order
    const intermediateDoc = await PDFDocument.create();

    for (let i = 0; i < selectedPages.length; i++) {
      if (onProgress) onProgress(Math.round(((i + 1) / selectedPages.length) * 65), `Processing page ${i + 1} of ${selectedPages.length}...`);
      const p = selectedPages[i];
      const meta = state.sourceFilesMeta[p.sourceIndex];
      const needsRaster = !meta.isPdf || (p.filter && p.filter !== 'original');

      if (!needsRaster) {
        const srcPdf = loadedPdfLibDocs.get(p.sourceIndex);
        const srcPage = srcPdf.getPage(p.sourcePageNum - 1);
        const srcRot = srcPage.getRotation().angle || 0;
        const totalRot = ((srcRot + p.rotation) % 360 + 360) % 360;

        if (!p.crop) {
          // Pure vector copy preserving original page content
          const [copied] = await intermediateDoc.copyPages(srcPdf, [p.sourcePageNum - 1]);
          copied.setRotation(degrees(totalRot));
          intermediateDoc.addPage(copied);
          continue;
        }

        // Vector embed with exact post-rotation crop box
        const cropBox = srcPage.getCropBox();
        const box = computePdfCropBounds(cropBox, srcRot, p.rotation, p.crop);
        const embedded = await intermediateDoc.embedPage(srcPage, box);
        const bw = Math.max(1, box.right - box.left);
        const bh = Math.max(1, box.top - box.bottom);
        const outW = (totalRot === 90 || totalRot === 270) ? bh : bw;
        const outH = (totalRot === 90 || totalRot === 270) ? bw : bh;
        const page = intermediateDoc.addPage([outW, outH]);

        if (totalRot === 0) {
          page.drawPage(embedded, { x: 0, y: 0, width: bw, height: bh });
        } else if (totalRot === 90) {
          page.drawPage(embedded, { x: 0, y: outH, width: bw, height: bh, rotate: degrees(-90) });
        } else if (totalRot === 180) {
          page.drawPage(embedded, { x: outW, y: outH, width: bw, height: bh, rotate: degrees(-180) });
        } else {
          page.drawPage(embedded, { x: outW, y: 0, width: bw, height: bh, rotate: degrees(-270) });
        }
      } else {
        // Rasterize with high print clarity (handles filters & uploaded images)
        const renderWidth = s.quality === 'high' ? 1850 : 1450;
        const canvas = await renderPageToCanvas(p, renderWidth, { includeCrop: true, includeFilter: true });
        const jpegQuality = s.quality === 'high' ? 0.92 : 0.85;
        const blob = await new Promise(res => canvas.toBlob(res, 'image/jpeg', jpegQuality));
        const jpgBytes = await blob.arrayBuffer();
        const jpgImg = await intermediateDoc.embedJpg(jpgBytes);
        const cw = canvas.width;
        const ch = canvas.height;
        canvas.width = 0;
        canvas.height = 0;

        // Fit rasterized page cleanly onto target paper proportions
        const scale = Math.min(targetW / cw, targetH / ch);
        const dw = cw * scale;
        const dh = ch * scale;
        const page = intermediateDoc.addPage([targetW, targetH]);
        page.drawImage(jpgImg, { x: (targetW - dw) / 2, y: (targetH - dh) / 2, width: dw, height: dh });
      }
    }

    const needsLayoutPass = nup > 1 || s.paperSize !== 'A4' || s.orientation !== 'portrait';
    if (!needsLayoutPass) {
      if (onProgress) onProgress(95, 'Finalizing PDF...');
      const pdfBytes = await intermediateDoc.save();
      const baseName = state.sourceFilesMeta[0].name.replace(/\.[^/.]+$/, '');
      return new File([pdfBytes], `${baseName}_edited.pdf`, { type: 'application/pdf', lastModified: Date.now() });
    }

    // Step 2: Apply Paper Size, Orientation & N-Up Pages Per Sheet
    const finalDoc = await PDFDocument.create();
    const gridMap = {
      1: [1, 1],
      2: s.orientation === 'landscape' ? [2, 1] : [1, 2],
      4: [2, 2],
      6: s.orientation === 'landscape' ? [3, 2] : [2, 3],
    };
    const [cols, rows] = gridMap[nup] || [1, 1];
    const perSheet = cols * rows;

    const interPages = intermediateDoc.getPages();
    const totalInter = interPages.length;
    const margin = nup > 1 ? 18 : 12;
    const cellW = (targetW - margin * (cols + 1)) / cols;
    const cellH = (targetH - margin * (rows + 1)) / rows;

    let sheetPage = null;
    for (let idx = 0; idx < totalInter; idx++) {
      if (onProgress) onProgress(65 + Math.round(((idx + 1) / totalInter) * 30), 'Formatting print layout...');
      const posInSheet = idx % perSheet;
      if (posInSheet === 0) {
        sheetPage = finalDoc.addPage([targetW, targetH]);
      }
      const embedded = await finalDoc.embedPage(interPages[idx]);
      const ew = embedded.width;
      const eh = embedded.height;
      const scale = Math.min(cellW / ew, cellH / eh);
      const dw = ew * scale;
      const dh = eh * scale;

      const col = posInSheet % cols;
      const rowFromTop = Math.floor(posInSheet / cols);
      const cellX = margin + col * (cellW + margin);
      const cellY = targetH - margin - (rowFromTop + 1) * cellH - rowFromTop * margin;

      sheetPage.drawPage(embedded, {
        x: cellX + (cellW - dw) / 2,
        y: cellY + (cellH - dh) / 2,
        width: dw,
        height: dh,
      });
    }

    const pdfBytes = await finalDoc.save();
    const baseName = state.sourceFilesMeta[0].name.replace(/\.[^/.]+$/, '');
    return new File([pdfBytes], `${baseName}_edited.pdf`, { type: 'application/pdf', lastModified: Date.now() });
  }

  // ---------- Save Edits / Confirm Order Integration ----------
  async function saveEditsToUploadCard() {
    const btn = document.getElementById('mde-btn-editor-done');
    const prevText = btn ? btn.textContent : 'Done ✓';
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Saving Edits...';
    }
    try {
      // Keep only active selected pages in editor state
      state.pages = state.pages.filter(p => p.selected).map(p => ({ ...p, selected: true }));
      if (hasPageEditsOrSelection()) {
        const editedPdf = await buildEditedPdfFile();
        state.editedFile = editedPdf;
        state.editedSummary = `${formatSelectedPagesSummary()} · Edited`;
      } else {
        state.editedFile = null;
        state.editedSummary = '';
      }
      state.dirty = false;
      state.preEditSnapshot = null;
      updateSaveStatusUI();
      renderUploadCard();
      document.getElementById('mde-dialog').close();
    } catch (err) {
      alert('Failed to save edited PDF: ' + err.message);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = prevText;
      }
    }
  }

  async function confirmPrintOrderFromEditor() {
    const confirmBtn = document.getElementById('mde-btn-confirm-order');
    if (confirmBtn) {
      confirmBtn.disabled = true;
      confirmBtn.textContent = 'Preparing Print PDF...';
    }

    const modal = document.getElementById('upload-modal');
    const stageTitle = document.getElementById('upload-stage-title');
    const stageSub = document.getElementById('upload-stage-sub');
    const progressFill = document.getElementById('upload-progress-fill');
    const statusDetail = document.getElementById('upload-status-detail');
    const percentageText = document.getElementById('upload-percentage');

    try {
      const editorDialog = document.getElementById('mde-dialog');
      if (modal) {
        modal.style.display = 'flex';
        stageTitle.textContent = 'Building Edited PDF...';
        stageSub.textContent = 'Applying page selection, crop, filters & print layout';
        progressFill.style.width = '5%';
        percentageText.textContent = '5%';
      }

      const finalPdf = await buildEditedPdfFile((pct, detail) => {
        if (modal) {
          const scaled = Math.round(pct * 0.45);
          progressFill.style.width = `${scaled}%`;
          percentageText.textContent = `${scaled}%`;
          statusDetail.textContent = detail;
        }
      });

      state.editedFile = finalPdf;
      state.dirty = false;
      if (editorDialog && editorDialog.open) editorDialog.close();

      // Upload through existing /upload endpoint with all Print Settings
      const s = state.printSettings;
      const fd = new FormData();
      fd.append('files', finalPdf, finalPdf.name);
      fd.append('color', s.color);
      fd.append('copies', String(s.copies));
      if (s.sides === 'double') fd.append('duplex', '1');
      fd.append('paper_size', s.paperSize);
      fd.append('orientation', s.orientation);
      fd.append('pages_per_sheet', String(s.pagesPerSheet));
      fd.append('paper_quality', s.quality);

      const notesParts = [
        `${s.paperSize} · ${s.orientation === 'landscape' ? 'Landscape' : 'Portrait'}`,
        s.pagesPerSheet > 1 ? `${s.pagesPerSheet} pages/sheet` : null,
        s.quality === 'high' ? 'High Quality' : null,
        formatSelectedPagesSummary(),
      ].filter(Boolean);
      fd.append('custom_notes', notesParts.join(' · '));

      if (modal) {
        stageTitle.textContent = 'Uploading to Cloud...';
        stageSub.textContent = 'Transferring customized document securely';
      }

      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/upload', true);
      xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');

      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && modal) {
          const pct = 45 + Math.round((e.loaded / e.total) * 50);
          progressFill.style.width = `${pct}%`;
          percentageText.textContent = `${pct}%`;
          statusDetail.textContent = `Uploading: ${formatBytes(e.loaded)} / ${formatBytes(e.total)}`;
        }
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 400) {
          if (modal) {
            progressFill.style.width = '100%';
            percentageText.textContent = '100%';
            statusDetail.textContent = 'Done! Opening checkout...';
          }
          try {
            const resData = JSON.parse(xhr.responseText);
            if (resData.redirect_url) {
              setTimeout(() => { window.location.href = resData.redirect_url; }, 300);
              return;
            }
          } catch (e) {}
          window.location.href = xhr.responseURL || '/queue';
        } else {
          let errMsg = 'Upload failed. Please try again.';
          try {
            const resData = JSON.parse(xhr.responseText);
            if (resData.error) errMsg = resData.error;
          } catch (e) {}
          if (modal) modal.style.display = 'none';
          alert(errMsg);
        }
      };

      xhr.onerror = () => {
        if (modal) modal.style.display = 'none';
        alert('Network error while uploading customized PDF.');
      };

      xhr.send(fd);
    } catch (err) {
      if (modal) modal.style.display = 'none';
      alert('Could not create edited PDF: ' + err.message);
    } finally {
      if (confirmBtn) {
        confirmBtn.disabled = false;
        confirmBtn.textContent = 'Confirm Print Order';
      }
    }
  }

  // ---------- Event Wiring ----------
  function initEditor() {
    const dlg = document.getElementById('mde-dialog');
    if (!dlg) return;

    document.querySelectorAll('dialog.mde-sheet-dialog').forEach(setupSheetLightDismiss);

    // Handle Esc / native back-gesture when unsaved edits exist
    dlg.addEventListener('cancel', async (e) => {
      if (state.activeScreen === 'editor' && state.dirty) {
        e.preventDefault();
        const leave = await showConfirm('Discard Unsaved Edits?', 'You have unsaved edits in your document. Leave without saving?', 'Discard', true);
        if (leave) {
          if (state.preEditSnapshot) {
            state.pages = state.preEditSnapshot.pages;
            state.masterPages = state.preEditSnapshot.masterPages;
            state.currentPageIdx = state.preEditSnapshot.currentPageIdx;
            state.preEditSnapshot = null;
          }
          state.dirty = false;
          dlg.close();
        }
      }
    });

    // Top bar Back
    document.getElementById('mde-btn-back')?.addEventListener('click', async () => {
      if (state.dirty) {
        const leave = await showConfirm('Discard Unsaved Edits?', 'Leave the editor without saving changes to your document?', 'Discard', true);
        if (!leave) return;
        if (state.preEditSnapshot) {
          state.pages = state.preEditSnapshot.pages;
          state.masterPages = state.preEditSnapshot.masterPages;
          state.currentPageIdx = state.preEditSnapshot.currentPageIdx;
          state.preEditSnapshot = null;
        }
        state.dirty = false;
      }
      dlg.close();
    });

    document.getElementById('mde-btn-undo')?.addEventListener('click', performUndo);
    document.getElementById('mde-btn-redo')?.addEventListener('click', performRedo);
    document.getElementById('mde-btn-top-more')?.addEventListener('click', openMoreSheet);

    // Page nav & Zoom
    document.getElementById('mde-btn-prev')?.addEventListener('click', () => goToPage(state.currentPageIdx - 1));
    document.getElementById('mde-btn-next')?.addEventListener('click', () => goToPage(state.currentPageIdx + 1));
    document.getElementById('mde-btn-zoom-in')?.addEventListener('click', () => {
      state.zoom = Math.min(2.6, Math.round((state.zoom + 0.25) * 100) / 100);
      renderMainPreview();
    });
    document.getElementById('mde-btn-zoom-out')?.addEventListener('click', () => {
      state.zoom = Math.max(0.6, Math.round((state.zoom - 0.25) * 100) / 100);
      renderMainPreview();
    });
    document.getElementById('mde-zoom-label')?.addEventListener('click', () => {
      state.zoom = 1.0;
      renderMainPreview();
    });

    // Select Mode & Pages to Print button
    document.getElementById('mde-btn-select-mode')?.addEventListener('click', () => {
      state.selectionMode = !state.selectionMode;
      updateSelectionModeBtnUI();
    });
    document.getElementById('mde-btn-pages-to-print')?.addEventListener('click', () => openPagesToPrintPanel('editor'));

    // Primary 4 Bottom Toolbar tools
    document.getElementById('mde-tool-crop')?.addEventListener('click', openCropTool);
    document.getElementById('mde-tool-filters')?.addEventListener('click', openFiltersSheet);
    document.getElementById('mde-tool-rotate')?.addEventListener('click', openRotateSheet);
    document.getElementById('mde-tool-more')?.addEventListener('click', openMoreSheet);

    // Done inside Edit Document -> Save & return to Upload Card
    document.getElementById('mde-btn-editor-done')?.addEventListener('click', saveEditsToUploadCard);

    // Preview & Print navigation
    document.getElementById('mde-btn-preview-back')?.addEventListener('click', () => dlg.close());
    document.getElementById('mde-btn-go-settings')?.addEventListener('click', () => switchEditorScreen('settings'));

    // Crop controls
    setupCropInteractions();
    document.getElementById('mde-crop-reset')?.addEventListener('click', () => {
      state.cropDraft = { x: 0, y: 0, w: 1, h: 1 };
      updateCropRectUI();
    });
    document.getElementById('mde-crop-cancel')?.addEventListener('click', () => document.getElementById('mde-crop-dialog').close());
    document.getElementById('mde-crop-apply-current')?.addEventListener('click', () => applyCrop('current'));
    document.getElementById('mde-crop-apply-selected')?.addEventListener('click', () => applyCrop('selected'));

    // Filter controls
    document.querySelectorAll('.mde-filter-card').forEach(btn => {
      btn.addEventListener('click', () => {
        state.filterDraft.filter = btn.dataset.filter;
        updateFilterCardsSelectionUI();
      });
    });
    document.getElementById('mde-filter-scope-current')?.addEventListener('click', () => {
      state.filterDraft.scope = 'current';
      updateFilterScopeUI();
    });
    document.getElementById('mde-filter-scope-selected')?.addEventListener('click', () => {
      state.filterDraft.scope = 'selected';
      updateFilterScopeUI();
    });
    document.getElementById('mde-filter-reset')?.addEventListener('click', () => applyFilterDraft(true));
    document.getElementById('mde-filter-apply')?.addEventListener('click', () => applyFilterDraft(false));
    document.getElementById('mde-filter-cancel')?.addEventListener('click', () => document.getElementById('mde-filter-dialog').close());

    // Rotate controls
    document.getElementById('mde-rotate-scope-current')?.addEventListener('click', () => {
      state.rotateScope = 'current';
      updateRotateScopeUI();
    });
    document.getElementById('mde-rotate-scope-selected')?.addEventListener('click', () => {
      state.rotateScope = 'selected';
      updateRotateScopeUI();
    });
    document.getElementById('mde-rot-ccw')?.addEventListener('click', () => applyRotate(-90));
    document.getElementById('mde-rot-cw')?.addEventListener('click', () => applyRotate(90));
    document.getElementById('mde-rot-180')?.addEventListener('click', () => applyRotate(180));
    document.getElementById('mde-rotate-done')?.addEventListener('click', () => document.getElementById('mde-rotate-dialog').close());

    // More Menu controls
    document.getElementById('mde-more-delete-current')?.addEventListener('click', deleteCurrentPage);
    document.getElementById('mde-more-reorder')?.addEventListener('click', openReorderSheet);
    document.getElementById('mde-more-duplicate')?.addEventListener('click', duplicateCurrentPage);
    document.getElementById('mde-more-reset-page')?.addEventListener('click', resetCurrentPage);
    document.getElementById('mde-more-reset-all')?.addEventListener('click', resetAllEdits);
    document.getElementById('mde-more-save-exit')?.addEventListener('click', () => {
      document.getElementById('mde-more-dialog').close();
      saveEditsToUploadCard();
    });
    document.getElementById('mde-more-close')?.addEventListener('click', () => document.getElementById('mde-more-dialog').close());
    document.getElementById('mde-reorder-done')?.addEventListener('click', () => document.getElementById('mde-reorder-dialog').close());

    // Pages to Print Panel controls
    document.querySelectorAll('#mde-pages-dialog .mde-mode-btn').forEach(btn => {
      btn.addEventListener('click', () => setPagesPanelMode(btn.dataset.mode));
    });
    document.getElementById('mde-custom-range-input')?.addEventListener('input', () => {
      if (state.pagesPanelDraft) {
        state.pagesPanelDraft.mode = 'custom';
        applyCustomRangeDraft();
        renderPagesPanelUI(false);
      }
    });
    document.getElementById('mde-exclude-range-input')?.addEventListener('input', () => {
      if (state.pagesPanelDraft) {
        state.pagesPanelDraft.mode = 'exclude';
        applyExcludeRangeDraft();
        renderPagesPanelUI(false);
      }
    });
    document.getElementById('mde-pages-clear')?.addEventListener('click', () => {
      if (!state.pagesPanelDraft) return;
      const panelPages = state.pagesPanelDraft.pages || state.pages;
      state.pagesPanelDraft.mode = 'visual';
      state.pagesPanelDraft.error = '';
      state.pagesPanelDraft.selectedFlags = panelPages.map(() => false);
      renderPagesPanelUI(false);
    });
    document.getElementById('mde-pages-invert')?.addEventListener('click', () => {
      if (!state.pagesPanelDraft) return;
      state.pagesPanelDraft.mode = 'visual';
      state.pagesPanelDraft.error = '';
      state.pagesPanelDraft.selectedFlags = state.pagesPanelDraft.selectedFlags.map(f => !f);
      renderPagesPanelUI(false);
    });
    document.getElementById('mde-pages-apply')?.addEventListener('click', applyPagesSelection);
    document.getElementById('mde-pages-close')?.addEventListener('click', () => document.getElementById('mde-pages-dialog').close());

    // Print Settings controls
    document.querySelectorAll('#mde-screen-settings [data-setting]').forEach(btn => {
      btn.addEventListener('click', () => {
        const key = btn.dataset.setting;
        const val = btn.dataset.value;
        state.printSettings[key] = (key === 'pagesPerSheet') ? parseInt(val, 10) : val;
        syncPrintSettingsUI();
      });
    });
    document.getElementById('mde-copies-minus')?.addEventListener('click', () => {
      state.printSettings.copies = Math.max(1, state.printSettings.copies - 1);
      syncPrintSettingsUI();
    });
    document.getElementById('mde-copies-plus')?.addEventListener('click', () => {
      state.printSettings.copies = Math.min(20, state.printSettings.copies + 1);
      syncPrintSettingsUI();
    });
    document.getElementById('mde-btn-settings-back')?.addEventListener('click', () => switchEditorScreen('preview'));
    document.getElementById('mde-btn-preview-confirm')?.addEventListener('click', () => switchEditorScreen('confirm'));

    // Final Confirmation screen controls
    document.getElementById('mde-btn-confirm-back')?.addEventListener('click', () => switchEditorScreen('settings'));
    document.getElementById('mde-btn-edit-settings')?.addEventListener('click', () => switchEditorScreen('settings'));
    document.getElementById('mde-btn-confirm-order')?.addEventListener('click', confirmPrintOrderFromEditor);

    setupPreviewGestures();
  }

  // Expose integration hooks for index() upload screen
  window.MDE = {
    inspectSelectedFiles,
    openDocumentEditor,
    openSelectPagesDirectly,
    openPreviewAndPrint,
    getEditedFile: () => state.editedFile,
    getPrintSettings: () => ({ ...state.printSettings }),
    clearEditedFile: () => { state.editedFile = null; state.editedSummary = ''; },
    parsePageRanges,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initEditor);
  } else {
    initEditor();
  }
})();
