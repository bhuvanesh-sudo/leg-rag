"""Render four CUAD contracts (public SEC EDGAR exhibits) to PDF for the hand-written Q&A set.

    python -m eval.datasets.make_samples
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from eval.datasets.cuad import download_cuad, load_cuad

SAMPLES: dict[str, str] = {
    "supply_agreement.pdf": "AgapeAtpCorp_20191202_10-KA_EX-10.1_11911128_EX-10.1_Supply Agreement",
    "web_hosting_agreement.pdf": "CENTRACKINTERNATIONALINC_10_29_1999-EX-10.3-WEB SITE HOSTING AGREEMENT",
    "master_services_agreement.pdf": "MERITLIFEINSURANCECO_06_19_2020-EX-10.(XIV)-MASTER SERVICES AGREEMENT",
    "non_compete_agreement.pdf": "Quaker Chemical Corporation - NON COMPETITION AND NON SOLICITATION AGREEMENT",
}

MARGIN = 60.0
WIDTH = 480.0
FONT_SIZE = 10.0
GAP = 12.0


def render_pdf(text: str, path: Path) -> Path:
    """Lay paragraphs (split on blank lines) top to bottom, continuing on new pages."""
    font = pymupdf.Font("helv")
    doc = pymupdf.open()
    page = doc.new_page()
    y = MARGIN
    paragraphs = [p.strip() for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    for para in paragraphs:
        pending = para
        while pending:
            bottom = page.rect.height - MARGIN
            if bottom - y < FONT_SIZE * 2:
                page, y = doc.new_page(), MARGIN
                continue
            rect = pymupdf.Rect(MARGIN, y, MARGIN + WIDTH, bottom)
            writer = pymupdf.TextWriter(page.rect)
            rest = writer.fill_textbox(rect, pending, font=font, fontsize=FONT_SIZE)
            writer.write_text(page)
            y = writer.last_point.y + GAP
            pending = " ".join(line for line, _ in rest).strip() if rest else ""
            if pending:
                page, y = doc.new_page(), MARGIN
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()
    return path


def main(cache_dir: Path = Path("eval/.cache"), out_dir: Path = Path("samples")) -> list[Path]:
    contracts = {c.title: c for c in load_cuad(download_cuad(cache_dir))}
    return [render_pdf(contracts[title].text, out_dir / name) for name, title in SAMPLES.items()]


if __name__ == "__main__":
    for p in main():
        print(p)
