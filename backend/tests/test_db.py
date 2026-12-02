import pytest
import sqlite_vec

from legalrag.config import Settings
from legalrag.db import Database, migrate


def test_migrate_creates_tables_and_is_idempotent(tmp_path):
    db = Database(tmp_path / "t.db")
    assert migrate(db) == ["001_core", "002_eval_runs", "003_chats", "004_analysis"]
    assert migrate(db) == []
    with db.session() as c:
        names = {r["name"] for r in c.execute("select name from sqlite_master")}
    assert {"documents", "chunks", "chunks_fts", "chunk_vecs", "eval_runs"} <= names


def test_fts5_and_vec0_are_usable(db):
    with db.session() as c:
        c.execute(
            "insert into documents(id,filename,sha256,status,created_at) "
            "values('d','f','h','ready','t')"
        )
        c.execute(
            "insert into chunks(id,doc_id,ord,text,section_path,page_start,page_end,bboxes_json) "
            "values(1,'d',0,'Either party may terminate','',1,1,'[]')"
        )
        c.execute(
            "insert into chunks_fts(rowid,text,section_path) "
            "values(1,'Either party may terminate','')"
        )
        c.execute(
            "insert into chunk_vecs(chunk_id,doc_id,embedding) values(1,'d',?)",
            [sqlite_vec.serialize_float32([0.1] * 384)],
        )
        row = c.execute("select rowid from chunks_fts where chunks_fts match 'terminate'").fetchone()
        assert row[0] == 1
        assert c.execute("select count(*) from chunk_vecs").fetchone()[0] == 1


def test_session_rolls_back_on_error(db):
    with pytest.raises(RuntimeError):
        with db.session() as c:
            c.execute(
                "insert into documents(id,filename,sha256,status,created_at) "
                "values('x','f','h2','ready','t')"
            )
            raise RuntimeError
    with db.session() as c:
        assert c.execute("select count(*) from documents").fetchone()[0] == 0


def test_settings_read_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_UPLOAD_MB", "5")
    s = Settings()
    assert s.db_path == tmp_path / "legalrag.db" and s.uploads_dir == tmp_path / "uploads"
    assert s.max_upload_mb == 5 and s.embed_model == "BAAI/bge-small-en-v1.5"
