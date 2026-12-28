from dayfold.models import UsageMode
from dayfold.pipeline.collect import apply_usage, normalize_url
from dayfold.settings import NewspaperSettings, Typography
from dayfold.sources.base import ScrapedItem, html_to_paragraphs, strip_author

BODY = "\n\n".join(f"Parágrafo {i} com bastante texto para a matéria de teste." for i in range(20))


def item():
    return ScrapedItem(url="https://x.org/a", title="Título", subtitle="Sub", body=BODY, image_url="https://x.org/i.jpg")


def test_metadata_only_keeps_no_text():
    d = apply_usage(item(), UsageMode.METADATA_ONLY, 30)
    assert d["body"] is None and d["excerpt"] is None and d["image_url"] is None


def test_excerpt_mode_drops_body_and_limits_words():
    d = apply_usage(item(), UsageMode.EXCERPT_AND_LINK, 30)
    assert d["body"] is None
    assert len(d["excerpt"].split()) <= 31
    assert d["image_url"] is None


def test_full_mode_keeps_body():
    d = apply_usage(item(), UsageMode.FULL_CONTENT_ALLOWED, 30)
    assert d["body"].startswith("Parágrafo 0")


def test_typography_is_clamped():
    t = Typography(body=9, headline=0.1)
    assert t.body == 1.25 and t.headline == 1.5


def test_closing_order_validation():
    import pytest

    with pytest.raises(ValueError):
        NewspaperSettings(closing_order=["news", "news", "games"])


def test_helpers():
    assert normalize_url("https://www.X.org/a/?utm_source=t&id=2") == "https://x.org/a?id=2"
    assert strip_author("noreply@blogger.com (Python Insider)") == "Python Insider"
    assert strip_author("Por da Agência Senado") == "Agência Senado"
    assert strip_author("courtney.groeneveld") == "Courtney Groeneveld"
    assert html_to_paragraphs("<p>Um</p><script>x</script><p>Dois</p>") == "Um\n\nDois"


def test_balanced_pool_takes_every_section_in_turn():
    from types import SimpleNamespace

    from dayfold.pipeline.curate import balanced_pool

    cands = [SimpleNamespace(section="tech", n=i) for i in range(10)] + [SimpleNamespace(section="world", n=99)]
    pool = balanced_pool(cands, 4)
    assert [c.section for c in pool] == ["tech", "world", "tech", "tech"]
    assert len(balanced_pool(cands, 50)) == 11


def test_ai_selection_is_capped_per_section(data_dir, monkeypatch):
    from sqlalchemy import select

    from dayfold.db import session_scope
    from dayfold.models import Topic
    from dayfold.pipeline import curate as cur_mod
    from dayfold.settings import get_section
    from tests.edition_helpers import add_article

    with session_scope() as s:
        for title in ("Rocket heads to the moon", "Telescope finds a cold planet", "Astronauts test new suits",
                      "Mars rover drills deeper rock", "Solar storm reaches Earth orbit"):
            add_article(s, "nasa", title)
    with session_scope() as s:
        nasa_section = cur_mod.candidates(s, get_section(s, "curation"), lambda _: None)[0].section
        s.scalar(select(Topic).where(Topic.slug == nasa_section)).max_articles = 3

    class FakeAI:
        label = "fake"

        def complete_json(self, prompt, model, **kw):
            ids = [int(line.split(" | ")[0]) for line in prompt.splitlines() if line.split(" | ")[0].isdigit()]
            return model(headline_id=ids[0], selected=[{"id": i, "section": nasa_section, "priority": 1} for i in ids])

    monkeypatch.setattr(cur_mod, "active_client", lambda s: FakeAI())
    with session_scope() as s:
        cands = cur_mod.candidates(s, get_section(s, "curation"), lambda _: None)
        picks = cur_mod.ai_select(s, cands, get_section(s, "newspaper"), get_section(s, "curation"), lambda _: None)
    assert picks is not None and len(picks) == 3  # the fake model picked all 5
