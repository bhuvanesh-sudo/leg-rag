from pathlib import Path

import pymupdf
import pytest

from legalrag.db import Database, migrate

LIABILITY_BODY = " ".join(
    f"Sentence {i} of the liability clause limits damages for category {i}." for i in range(1, 41)
)

CONTRACT_PAGES = [
    [
        ("MASTER SERVICES AGREEMENT", 16),
        ("ARTICLE 1 DEFINITIONS", 13),
        ("1.1 Services. Provider shall deliver the services described in Schedule A.", 10),
        ("1.2 Fees. Customer shall pay the fees in Schedule B within thirty (30) days.", 10),
        ("(a) Late payments accrue interest at 1.5% per month.", 10),
    ],
    [
        ("ARTICLE 11 TERM AND TERMINATION", 13),
        ("11.1 Term. This Agreement continues for thirty-six (36) months.", 10),
        (
            "11.2 Termination for Convenience. Either party may terminate this Agreement for any "
            "reason upon sixty (60) days' prior written notice.",
            10,
        ),
        ("11.3 Refunds. Upon termination under 11.2, Provider shall refund any prepaid Fees.", 10),
    ],
    [
        ("12.1 Limitation of Liability.", 10),
        (LIABILITY_BODY, 10),
    ],
]

LETTER_PAGES = [
    [
        ("Dear Ms. Rao, thank you for agreeing to help us redesign the shop website this spring.", 10),
        ("We will pay you a flat amount when the new pages go live, and you may show the work in your portfolio.", 10),
        ("Either of us can end this arrangement by email if plans change, and unpaid work will be settled fairly.", 10),
    ]
]


def make_pdf(path: Path, pages: list[list[tuple[str, float]]]) -> Path:
    doc = pymupdf.open()
    for paragraphs in pages:
        page = doc.new_page()
        y = 60.0
        for text, size in paragraphs:
            rect = pymupdf.Rect(60, y, 540, page.rect.height - 40)
            spare = page.insert_textbox(rect, text, fontsize=size, fontname="helv")
            assert spare >= 0, "paragraph did not fit"
            y += rect.height - spare + 18
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    migrate(database)
    return database


@pytest.fixture
def contract_pdf(tmp_path):
    return make_pdf(tmp_path / "contract.pdf", CONTRACT_PAGES)


@pytest.fixture
def plain_letter_pdf(tmp_path):
    return make_pdf(tmp_path / "letter.pdf", LETTER_PAGES)


@pytest.fixture
def encrypted_pdf(tmp_path):
    src = make_pdf(tmp_path / "plain.pdf", CONTRACT_PAGES[:1])
    doc = pymupdf.open(src)
    out = tmp_path / "encrypted.pdf"
    doc.save(out, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user", owner_pw="owner")
    doc.close()
    return out


@pytest.fixture
def blank_pdf(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(100, 100, 300, 300), color=(0, 0, 0))
    out = tmp_path / "blank.pdf"
    doc.save(out)
    doc.close()
    return out


@pytest.fixture
def partly_scanned_pdf(tmp_path):
    src = make_pdf(tmp_path / "p1.pdf", CONTRACT_PAGES[:1])
    doc = pymupdf.open(src)
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(100, 100, 300, 300), color=(0, 0, 0))
    out = tmp_path / "partly_scanned.pdf"
    doc.save(out)
    doc.close()
    return out


@pytest.fixture
def settings(tmp_path):
    from legalrag.config import Settings

    return Settings(data_dir=tmp_path)


@pytest.fixture
def embedder():
    from tests.fakes import HashEmbedder

    return HashEmbedder()


@pytest.fixture
def ingested(db, settings, embedder, contract_pdf):
    from legalrag.ingest.jobs import create_document, ingest_document

    doc, _ = create_document(db, settings, "msa.pdf", contract_pdf.read_bytes())
    done = ingest_document(db, settings, embedder, doc.id)
    assert done.status == "ready"
    return done


@pytest.fixture
def reranker():
    from tests.fakes import OverlapReranker

    return OverlapReranker()


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from legalrag.api.app import create_app
    from legalrag.config import Settings
    from tests.fakes import FakeLLM, HashEmbedder, OverlapReranker, scripted

    app = create_app(
        Settings(data_dir=tmp_path, abstain_threshold=0.0),
        HashEmbedder(),
        OverlapReranker(),
        FakeLLM(scripted()),
    )
    with TestClient(app) as c:
        yield c
