from PIL import Image

import q  # noqa: F401  (collects every command)
from bot.charts import groupcard
from bot.chat import admin
from bot.commands import guide, registry
from bot.core import markup

STATS = dict(total=15, listed=15, admins=6, bots=9, members=0, deleted=0)


def test_ginfo_card_links_name_and_boxes_stats():
    text, entities = markup.parse(admin.ginfo_card('A <b> group', -100123, 'https://t.me/x', STATS))
    assert 'A <b> group' in text and 'ᴀᴅᴍɪɴꜱ: 06' in text
    kinds = [type(e).__name__ for e in entities]
    assert 'MessageEntityTextUrl' in kinds and 'MessageEntityPre' in kinds


def test_every_help_command_is_mono():
    entities = markup.parse(guide.build())[1]
    assert sum(type(e).__name__ == 'MessageEntityCode' for e in entities) == len(registry.ALL)
    assert len(entities) <= 100


def test_group_card_renders_small_and_huge_groups(tmp_path):
    for stats in (STATS, dict(total=50000, listed=10000, admins=5, bots=3, members=9980, deleted=12)):
        path = groupcard.render('Group 😀', -100123, stats, None, str(tmp_path / 'g.jpg'))
        assert Image.open(path).size == (groupcard.W, groupcard.H)
    assert sum(groupcard.shares([5, 3, 9980, 12], groupcard.CELLS)) == groupcard.CELLS
