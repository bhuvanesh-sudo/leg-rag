"""CUAD (Contract Understanding Atticus Dataset): download, parse and pick the fixed subset.

CUAD v1 is licensed CC BY 4.0 by The Atticus Project: https://www.atticusprojectai.org/cuad
"""

from __future__ import annotations

import http.client
import json
import random
import re
import shutil
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

CUAD_URL = "https://github.com/TheAtticusProject/cuad/raw/main/data.zip"
_CATEGORY = re.compile(r'related to "(.*?)"')
_CORRUPT = "Could not read the CUAD archive; delete backend/eval/.cache and retry."


class CuadDownloadError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class CuadQuestion:
    id: str
    category: str
    query: str
    answers: list[tuple[int, int]] = field(default_factory=list)

    @property
    def answerable(self) -> bool:
        return bool(self.answers)


@dataclass
class CuadContract:
    title: str
    text: str
    questions: list[CuadQuestion]


def download_cuad(cache_dir: Path, url: str = CUAD_URL) -> Path:
    """Return the path to CUAD's test.json, downloading and extracting it on first use."""
    cache_dir = Path(cache_dir)
    target = cache_dir / "test.json"
    if target.exists():
        return target
    cache_dir.mkdir(parents=True, exist_ok=True)
    part, archive = cache_dir / "data.zip.part", cache_dir / "data.zip"
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, open(part, "wb") as out:
            shutil.copyfileobj(resp, out)
    except (OSError, http.client.HTTPException) as exc:
        part.unlink(missing_ok=True)
        reason = getattr(exc, "reason", exc)
        raise CuadDownloadError(f"Could not download CUAD from {url}: {reason}") from exc
    part.replace(archive)
    extracted = cache_dir / "test.json.part"
    try:
        with zipfile.ZipFile(archive) as z:
            name = next((n for n in z.namelist() if Path(n).name == "test.json"), None)
            if name is None:
                raise CuadDownloadError(_CORRUPT)
            with z.open(name) as src, open(extracted, "wb") as dst:
                shutil.copyfileobj(src, dst)
        json.loads(extracted.read_text(encoding="utf-8"))
        extracted.replace(target)
    except CuadDownloadError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError) as exc:
        raise CuadDownloadError(_CORRUPT) from exc
    finally:
        extracted.unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
    return target


def _question(qa: dict) -> CuadQuestion:
    text = qa["question"]
    m = _CATEGORY.search(text)
    category = m.group(1) if m else qa["id"].split("__")[-1]
    details = text.split("Details:", 1)[1].strip() if "Details:" in text else ""
    spans = sorted({(a["answer_start"], a["answer_start"] + len(a["text"])) for a in qa["answers"]})
    return CuadQuestion(
        id=qa["id"],
        category=category,
        query=f"{category}. {details}" if details else category,
        answers=spans,
    )


def load_cuad(path: Path) -> list[CuadContract]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))["data"]
    contracts = []
    for entry in data:
        para = entry["paragraphs"][0]
        contracts.append(
            CuadContract(
                title=entry["title"],
                text=para["context"],
                questions=[_question(qa) for qa in para["qas"]],
            )
        )
    return contracts


def select_subset(contracts: list[CuadContract], n: int = 50, seed: int = 42) -> list[str]:
    titles = sorted(c.title for c in contracts)
    return sorted(random.Random(seed).sample(titles, min(n, len(titles))))


def filter_titles(contracts: list[CuadContract], titles: list[str]) -> list[CuadContract]:
    by_title = {c.title: c for c in contracts}
    missing = [t for t in titles if t not in by_title]
    if missing:
        raise ValueError(f"Titles not found in CUAD data: {', '.join(missing)}")
    return [by_title[t] for t in titles]
