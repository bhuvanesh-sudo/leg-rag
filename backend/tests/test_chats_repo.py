from legalrag.chats import add_exchange, create_chat, delete_chat, get_chat, recent_turns
from legalrag.schemas import Claim, Source, Verification


def test_exchange_roundtrip_and_title(db, ingested):
    with db.session() as c:
        chat = create_chat(c, [ingested.id])
        src = Source(
            n=1, chunk_id=1, doc_id=ingested.id, section_path="11.2", clause_ref="11.2",
            page_start=2, page_end=2, bboxes=[],
        )
        ver = Verification(
            claims=[Claim(text="Yes [1].", start=0, end=8, sources=[1], verdict="supported")],
            supported=1, total=1,
        )
        add_exchange(
            c, chat.id,
            "Can either party terminate for convenience at any time, and with how much notice?",
            "Yes [1].", rewritten_query=None, sources=[src], trace={"bm25": []},
            verification=ver, prompt_version="v",
        )
        detail = get_chat(c, chat.id)
    assert detail.title == "Can either party terminate for convenience at any time, and…"
    assert [m.role for m in detail.messages] == ["user", "assistant"]
    assert detail.messages[1].sources[0].clause_ref == "11.2"
    assert detail.messages[1].verification.supported == 1


def test_recent_turns_and_delete(db, ingested):
    with db.session() as c:
        chat = create_chat(c, [ingested.id])
        for i in range(5):
            add_exchange(
                c, chat.id, f"q{i}", f"a{i}", rewritten_query=None, sources=[], trace=None,
                verification=None, prompt_version="v",
            )
        turns = recent_turns(c, chat.id, 6)
        assert [t["content"] for t in turns] == ["q2", "a2", "q3", "a3", "q4", "a4"]
        assert delete_chat(c, chat.id) and get_chat(c, chat.id) is None
        assert c.execute("select count(*) from messages").fetchone()[0] == 0
