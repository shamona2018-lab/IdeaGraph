"""Free-plan exports and share pages carry "Made with IdeaGraph Free"."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import billing  # noqa: E402
import export  # noqa: E402
import sharing  # noqa: E402


def _drop_cached_conn(_db):
    if hasattr(_db, "_conn_local") and hasattr(_db._conn_local, "wrapped"):
        try:
            _db._conn_local.wrapped.raw.close()
        except Exception:
            pass
        del _db._conn_local.wrapped


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    import db as _db
    monkeypatch.setattr(_db, "_DB_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(_db, "_DB_PATH", str(tmp_path / "t.db"), raising=False)
    monkeypatch.delenv("IDEAGRAPH_ENFORCE_PLANS", raising=False)
    _drop_cached_conn(_db)
    _db.init_db()
    with _db._lock:
        conn = _db._get_conn()
        for uid in (42, 43):
            conn.execute("INSERT INTO users (id, username, password_hash, salt) "
                         "VALUES (?, ?, 'x', 'x')", (uid, f"user{uid}"))
        conn.commit()
    yield _db
    _drop_cached_conn(_db)


IDEAS = [{"title": "T", "motivation": "m", "method": "x", "quality_score": 0.5}]


def test_watermarked_by_plan(tmp_db, monkeypatch):
    monkeypatch.setenv("ADMIN_USER_IDS", "1")
    tmp_db.get_user_subscription(43)
    tmp_db.update_subscription(43, tier="pro")
    assert billing.watermarked(42) is True     # free
    assert billing.watermarked(None) is True   # signed out
    assert billing.watermarked(43) is False    # pro
    assert billing.watermarked(1) is False     # admin
    monkeypatch.setenv("IDEAGRAPH_ENFORCE_PLANS", "0")
    assert billing.watermarked(42) is False


def test_markdown_and_html_exports():
    assert export.WATERMARK_TEXT not in export.export_ideas_markdown(IDEAS, "t")
    assert export.WATERMARK_TEXT in export.export_ideas_markdown(IDEAS, "t", watermark=True)
    assert export.WATERMARK_TEXT in export.export_ideas_html(IDEAS, "t", watermark=True)
    paper = {"title": "P", "markdown": "# P\n\nbody"}
    assert export.WATERMARK_TEXT in export.export_paper_html(paper, "t", watermark=True)
    assert export.WATERMARK_TEXT not in export.export_paper_html(paper, "t")


def test_zip_export_marks_reports_and_paper():
    import io
    import zipfile
    data = export.export_full_zip(
        {"ideas": IDEAS, "final_paper": {"markdown": "# P"}}, "t", watermark=True)
    zf = zipfile.ZipFile(io.BytesIO(data))
    for name in ("ideas_report.md", "ideas_report.html", "paper.md"):
        assert export.WATERMARK_TEXT in zf.read(name).decode()


@pytest.mark.skipif(not export.HAS_REPORTLAB, reason="reportlab not installed")
def test_pdfs_draw_the_mark_only_when_asked(monkeypatch):
    calls = []
    real = export._draw_watermark
    monkeypatch.setattr(export, "_draw_watermark",
                        lambda c, d: (calls.append(1), real(c, d)))
    plain = export.generate_ideas_pdf(IDEAS, "t")
    assert plain.startswith(b"%PDF") and not calls
    marked = export.generate_ideas_pdf(IDEAS, "t", watermark=True)
    assert marked.startswith(b"%PDF") and calls
    n = len(calls)
    export.generate_paper_pdf({"title": "P", "markdown": "# P\n\ntext"}, "t", watermark=True)
    assert len(calls) > n


def test_share_page_follows_owner_plan(tmp_db):
    assert sharing.owner_watermarked(42) is True
    tmp_db.get_user_subscription(42)
    tmp_db.update_subscription(42, tier="team")
    assert sharing.owner_watermarked(42) is False  # upgrading clears old shares


def test_share_meta_is_escaped():
    meta = sharing.build_share_meta({"title": '"><script>x</script>'}, "t")
    assert "<script>" not in meta and "&quot;&gt;" in meta
