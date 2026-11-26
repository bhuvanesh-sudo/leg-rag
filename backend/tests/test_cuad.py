import http.client
import io
import zipfile
import zlib
from pathlib import Path

import pytest

from eval.datasets.cuad import (
    CuadContract,
    CuadDownloadError,
    download_cuad,
    filter_titles,
    load_cuad,
    select_subset,
)

MINI = Path(__file__).parent / "fixtures" / "cuad_mini.json"


def test_load_parses_category_query_and_spans():
    contracts = load_cuad(MINI)
    assert len(contracts) == 2 and all(len(c.questions) == 41 for c in contracts)
    q = next(q for c in contracts for q in c.questions if q.answerable)
    c = next(c for c in contracts if q in c.questions)
    assert q.query.startswith(f"{q.category}. ") and "Details:" not in q.query
    s, e = q.answers[0]
    assert e > s and c.text[s:e].strip()


def test_subset_is_deterministic_and_sorted():
    contracts = [CuadContract(title=f"T{i:03d}", text="x", questions=[]) for i in range(100)]
    a, b = select_subset(contracts, 50, 42), select_subset(list(reversed(contracts)), 50, 42)
    assert a == b == sorted(a) and len(a) == 50


def test_filter_titles_reports_missing():
    contracts = load_cuad(MINI)
    with pytest.raises(ValueError, match="nope"):
        filter_titles(contracts, [contracts[0].title, "nope"])


def test_cached_file_skips_network(tmp_path, monkeypatch):
    (tmp_path / "test.json").write_text("{}")

    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert download_cuad(tmp_path) == tmp_path / "test.json"


def test_download_extracts_from_zip(tmp_path):
    src = tmp_path / "src.zip"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("test.json", MINI.read_text(encoding="utf-8"))
        z.writestr("CUADv1.json", "{}")
    cache = tmp_path / "cache"
    out = download_cuad(cache, url=src.as_uri())
    assert out.read_text(encoding="utf-8") == MINI.read_text(encoding="utf-8")
    assert sorted(p.name for p in cache.iterdir()) == ["test.json"]


def test_corrupt_archive_is_removed_and_reported(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    cache = tmp_path / "cache"
    with pytest.raises(CuadDownloadError, match="Could not read the CUAD archive"):
        download_cuad(cache, url=bad.as_uri())
    assert list(cache.iterdir()) == []


def test_failed_extraction_leaves_no_test_json(tmp_path, monkeypatch):
    src = tmp_path / "src.zip"
    with zipfile.ZipFile(src, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("test.json", MINI.read_text(encoding="utf-8"))

    def broken_read(self, *a, **k):
        raise zlib.error("Error -3 while decompressing data")

    monkeypatch.setattr(zipfile.ZipExtFile, "read", broken_read)
    cache = tmp_path / "cache"
    with pytest.raises(CuadDownloadError, match="Could not read the CUAD archive"):
        download_cuad(cache, url=src.as_uri())
    assert list(cache.iterdir()) == []


def test_truncated_download_is_reported(tmp_path, monkeypatch):
    class Truncated(io.BytesIO):
        def read(self, *a, **k):
            raise http.client.IncompleteRead(b"partial", 100)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Truncated())
    cache = tmp_path / "cache"
    with pytest.raises(CuadDownloadError, match="Could not download CUAD"):
        download_cuad(cache)
    assert list(cache.iterdir()) == []
