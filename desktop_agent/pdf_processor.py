"""PDF preparation helpers for page-range jam recovery and N-up sheet imposition."""

import math
from pypdf import PdfReader, PdfWriter, PageObject, Transformation

# Standard points (72 pt = 1 inch)
PAPER_DIMENSIONS_PT = {
    "A4": (595.28, 841.89),
    "A3": (841.89, 1190.55),
    "Letter": (612.0, 792.0),
}


def prepare_printable_pdf(
    src_path,
    dest_path,
    start_page=1,
    end_page=None,
    pages_per_sheet=1,
    paper_size="A4",
    orientation="portrait",
):
    """Slices [start_page..end_page] (1-based) and applies N-up layout if pages_per_sheet > 1.

    Returns (final_pdf_path, logical_page_count).
    """
    reader = PdfReader(src_path)
    total = len(reader.pages)
    if total < 1:
        raise ValueError("Source PDF has 0 pages")

    start_idx = max(0, int(start_page or 1) - 1)
    end_idx = total - 1 if end_page is None else min(total - 1, max(start_idx, int(end_page) - 1))
    selected_pages = [reader.pages[i] for i in range(start_idx, end_idx + 1)]
    if not selected_pages:
        raise ValueError("Selected page range is empty")

    pps = int(pages_per_sheet or 1)
    if pps not in (1, 2, 4, 6):
        pps = 1

    # Fast path: full single-page layout without N-up
    if pps == 1 and start_idx == 0 and end_idx == total - 1 and orientation == "portrait" and paper_size == "A4":
        return src_path, len(selected_pages)

    writer = PdfWriter()
    if pps == 1:
        for pg in selected_pages:
            writer.add_page(pg)
    else:
        base_w, base_h = PAPER_DIMENSIONS_PT.get(paper_size, PAPER_DIMENSIONS_PT["A4"])
        if orientation == "landscape":
            sheet_w, sheet_h = max(base_w, base_h), min(base_w, base_h)
        else:
            sheet_w, sheet_h = min(base_w, base_h), max(base_w, base_h)

        # Grid columns x rows
        if pps == 2:
            cols, rows = (2, 1) if sheet_w > sheet_h else (1, 2)
        elif pps == 4:
            cols, rows = 2, 2
        else:  # 6
            cols, rows = (3, 2) if sheet_w > sheet_h else (2, 3)

        margin = 14.0
        cell_w = (sheet_w - margin * (cols + 1)) / cols
        cell_h = (sheet_h - margin * (rows + 1)) / rows

        for i in range(0, len(selected_pages), pps):
            chunk = selected_pages[i:i + pps]
            canvas = PageObject.create_blank_page(width=sheet_w, height=sheet_h)
            for idx, src_pg in enumerate(chunk):
                col = idx % cols
                row = idx // cols
                pw = float(src_pg.mediabox.width)
                ph = float(src_pg.mediabox.height)
                if pw <= 0 or ph <= 0:
                    continue
                scale = min(cell_w / pw, cell_h / ph)
                draw_w = pw * scale
                draw_h = ph * scale
                tx = margin + col * (cell_w + margin) + (cell_w - draw_w) / 2.0
                ty = sheet_h - margin - (row + 1) * cell_h - row * margin + (cell_h - draw_h) / 2.0
                transform = Transformation().scale(scale, scale).translate(tx, ty)
                canvas.merge_transformed_page(src_pg, transform)
            writer.add_page(canvas)

    with open(dest_path, "wb") as f:
        writer.write(f)
    return dest_path, len(selected_pages)
