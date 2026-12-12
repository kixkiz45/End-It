"""Offline tests for the data sources (no network). Run with:
    python3 -I -m unittest discover tests
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from sources import base, config  # noqa: E402
from sources.feeds import parse_date, parse_feed  # noqa: E402
from sources.nairaland import NairalandSource, parse_nairaland_date, parse_topics  # noqa: E402
from sources.reddit import RedditSource, search_url  # noqa: E402
from sources.reliefweb import ReliefWebSource, build_url, parse_reports  # noqa: E402
from sources.rss_news import RssNewsSource, google_news_url  # noqa: E402
from sources import telegram_live  # noqa: E402
from sources.telegram_live import TelegramLiveSource, api_channels, channel_list, parse_preview  # noqa: E402

RSS2 = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Daily Trust</title>
<item><title>Bandits kill 12 in Zamfara village</title>
<link>https://dailytrust.com/bandits-kill-12/</link>
<description><![CDATA[<p>Bandits attacked <b>Dansadau</b> on Monday night &amp; abducted 30.</p>]]></description>
<pubDate>Tue, 08 Dec 2026 09:30:00 +0100</pubDate></item>
<item><title>Senate passes budget</title><link>https://dailytrust.com/budget/</link>
<pubDate>Tue, 08 Dec 2026 10:00:00 +0000</pubDate></item>
</channel></rss>"""

GOOGLE = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Gunmen abduct 20 in Kaduna - Punch</title><link>https://news.google.com/rss/articles/abc</link>
<description>&lt;a href="x"&gt;Gunmen abduct 20 in Kaduna - Punch&lt;/a&gt;&amp;nbsp;&lt;font&gt;Punch&lt;/font&gt;</description>
<pubDate>Wed, 09 Dec 2026 07:00:00 GMT</pubDate></item></channel></rss>"""

ATOM_REDDIT = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>search results</title>
<entry><id>t3_1abcde</id><title>Boko Haram attack in Gwoza last night</title>
<link href="https://www.reddit.com/r/Nigeria/comments/1abcde/boko_haram_attack/"/>
<updated>2026-12-09T20:15:00+00:00</updated>
<content type="html">&lt;div&gt;Insurgents stormed the town, residents fled.&lt;/div&gt;</content></entry>
</feed>"""

RDF = """<?xml version="1.0" encoding="utf-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
 xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel rdf:about="https://allafrica.com/niger/"><title>allAfrica Niger</title></channel>
<item rdf:about="https://allafrica.com/stories/202612090001.html"><title>Niger: attaque contre une position militaire</title>
<description>Des hommes armés ont tué 7 soldats.</description><dc:date>2026-12-09T06:00:00Z</dc:date></item>
</rdf:RDF>""".encode("utf-8")

NAIRALAND = """<html><body><table summary="search results">
<tr><td class="w"><b><a href="/politics">Politics</a> / <a name="8561931"></a>
<a href="/8561931/bandits-sack-niger-state-communities">Bandits Sack Niger State Communities, Abduct Dozens</a></b>
<a href="/8561931/bandits-sack-niger-state-communities/1">(1)</a>
<span class="s">by <b><a href="/someone">someone</a></b>. 40 posts &amp; 2100 views. <b>1:05pm</b> On <b>Dec 08</b></span></td></tr>
<tr><td class="w"><b><a href="/crime">Crime</a> / <a href="/7000001/old-kidnapping-story-from-years-ago">Old Kidnapping Story From Years Ago</a></b>
<span class="s">by x. <b>3:00am</b> On <b>Jan 02, 2022</b></span></td></tr>
<tr><td class="w"><b><a href="https://www.nairaland.com/8562000/gunmen-kill-farmers-in-benue#137480770">Gunmen Kill Farmers In Benue Community</a></b>
<span class="s">by y. <b>9:15am</b></span></td></tr>
<tr><td><a href="/8561931/bandits-sack-niger-state-communities">Bandits Sack Niger State Communities, Abduct Dozens</a> <b>2:00pm</b></td></tr>
</table></body></html>"""

RELIEFWEB = json.dumps({"totalCount": 2, "data": [
    {"id": "4123456", "fields": {
        "title": "Nigeria: North-west Flash Update No. 3 - Attacks in Katsina",
        "body": "<p>On 6 December, armed bandits attacked three villages in Faskari LGA, killing 14 people.</p>",
        "url_alias": "https://reliefweb.int/report/nigeria/flash-update-3",
        "date": {"created": "2026-12-07T10:00:00+00:00", "original": "2026-12-07T00:00:00+00:00"},
        "source": [{"shortname": "OCHA"}], "primary_country": {"name": "Nigeria"}}},
    {"id": "4123457", "fields": {"title": "Burkina Faso: Situation Report", "url": "https://reliefweb.int/node/4123457",
                                 "date": {"created": "2026-12-08T10:00:00+00:00"}, "primary_country": {"name": "Burkina Faso"}}},
]}).encode()

TG_PREVIEW = """<html><body><section class="tgme_channel_history js-message_history">
<div class="tgme_widget_message_wrap js-widget_message_wrap">
<div class="tgme_widget_message text_not_supported_wrap js-widget_message" data-post="HumAngleMedia/810" data-view="x">
 <div class="tgme_widget_message_bubble">
  <div class="tgme_widget_message_reply"><div class="tgme_widget_message_text js-message_reply_text">quoted older post</div></div>
  <div class="tgme_widget_message_text js-message_text" dir="auto">Terrorists Kill Over 50 Farmers In Northwest Nigeria<br/>Gunmen stormed <b>Zurmi</b> farms.<div class="inner">More detail</div></div>
  <div class="tgme_widget_message_footer"><a class="tgme_widget_message_date" href="https://t.me/HumAngleMedia/810"><time datetime="2026-12-09T08:30:00+00:00" class="time">08:30</time></a></div>
 </div></div></div>
<div class="tgme_widget_message_wrap js-widget_message_wrap">
<div class="tgme_widget_message js-widget_message" data-post="HumAngleMedia/811">
 <div class="tgme_widget_message_bubble"><a class="tgme_widget_message_photo_wrap"></a>
 <div class="tgme_widget_message_footer"><time datetime="2026-12-09T09:00:00+00:00">09:00</time></div></div></div></div>
<div class="tgme_widget_message_wrap js-widget_message_wrap">
<div class="tgme_widget_message js-widget_message" data-post="HumAngleMedia/812">
 <div class="tgme_widget_message_text js-message_text" dir="auto">ISWAP attack repelled in Borno</div>
 <time datetime="2026-12-09T10:00:00+00:00">10:00</time></div></div>
</section></body></html>"""


class _TempState(unittest.TestCase):
    """Cursors go to a temp dir; network is replaced by self.pages."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pages, self.calls = {}, []
        patches = [mock.patch.object(base, "STATE_DIR", Path(self.tmp.name)),
                   mock.patch.object(base, "_download", self._fake_download),
                   mock.patch.object(base, "MIN_INTERVAL", 0)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        base.set_deadline(None)

    def _fake_download(self, url, data=None, timeout=20):
        self.calls.append(url)
        for key, body in self.pages.items():
            if key in url:
                if isinstance(body, Exception):
                    raise body
                return body
        raise RuntimeError(f"could not download {url}: <urlopen error [Errno -2] Name or service not known>")


class TestFeedParsing(unittest.TestCase):
    def test_rss2(self):
        posts = parse_feed(RSS2, "news:dailytrust.com")
        self.assertEqual(len(posts), 2)
        p = posts[0]
        self.assertEqual(p["url"], "https://dailytrust.com/bandits-kill-12/")
        self.assertEqual(p["date"], "2026-12-08T08:30:00")        # converted to UTC
        self.assertIn("Dansadau", p["text"])
        self.assertIn("& abducted 30", p["text"])                   # entities decoded, tags stripped
        self.assertNotIn("<", p["text"])
        self.assertEqual(posts[1]["text"], "Senate passes budget")

    def test_google_news_duplicate_title_removed(self):
        p = parse_feed(GOOGLE, "news:google")[0]
        self.assertEqual(p["text"].count("Gunmen abduct 20"), 1)

    def test_atom(self):
        p = parse_feed(ATOM_REDDIT, "reddit:r/Nigeria")[0]
        self.assertEqual(p["url"], "https://www.reddit.com/r/Nigeria/comments/1abcde/boko_haram_attack/")
        self.assertEqual(p["date"], "2026-12-09T20:15:00")
        self.assertIn("residents fled", p["text"])

    def test_rdf_and_lang(self):
        p = parse_feed(RDF, "news:allafrica.com", lang="fr")[0]
        self.assertEqual(p["url"], "https://allafrica.com/stories/202612090001.html")
        self.assertEqual(p["date"], "2026-12-09T06:00:00")
        self.assertEqual(p["lang"], "fr")

    def test_bad_xml_raises_valueerror(self):
        with self.assertRaises(ValueError):
            parse_feed(b"<html><body>Cloudflare</body>", "x")

    def test_parse_date(self):
        self.assertEqual(parse_date("2026-12-09T10:00:00Z"), datetime(2026, 12, 9, 10))
        self.assertIsNone(parse_date("yesterday"))


class TestGloss(unittest.TestCase):
    def test_french_report_becomes_classifiable(self):
        import classify
        txt = "Burkina: une attaque jihadiste fait 12 morts dans un village du Sahel, plusieurs personnes enlevées"
        self.assertEqual(base.guess_lang(txt), "fr")
        g = base.english_gloss(txt, "fr")
        self.assertIn("attack", g)
        self.assertIn("12 killed", g)
        c = classify.classify(f"{txt} {g}")
        self.assertEqual(c["category"], "security")
        self.assertEqual(c["killed"], 12)

    def test_english_has_no_gloss(self):
        self.assertEqual(base.english_gloss("Bandits attacked the village", "en"), "")
        self.assertEqual(base.guess_lang("Bandits attacked the village in Zamfara"), "en")

    def test_hausa(self):
        self.assertIn("bandits", base.english_gloss("'Yan bindiga sun kai hari kauye", "ha"))


class TestRssSource(_TempState):
    CFG = {"settings": {}, "rss_feeds": [{"name": "DT", "url": "https://dailytrust.com/feed/"},
                                         {"name": "Off", "url": "https://off.example/feed", "enabled": False}],
           "google_news": {"enabled": True, "when": "7d",
                           "editions": {"en": {"hl": "en-NG", "gl": "NG", "ceid": "NG:en"},
                                        "fr": {"hl": "fr", "gl": "FR", "ceid": "FR:fr"}},
                           "queries": [{"q": "bandits Zamfara", "lang": "en"}, {"q": "enlèvement Niger", "lang": "fr"}]}}

    def test_reads_config_and_dedups_across_runs(self):
        self.pages = {"dailytrust.com": RSS2, "news.google.com": GOOGLE}
        src = RssNewsSource(self.CFG)
        spec = src.jobs_spec()
        self.assertEqual(len(spec), 3)                               # disabled feed left out
        self.assertIn("ceid=FR%3Afr", spec[1][0])
        self.assertEqual(spec[1][2], "fr")
        posts = src.fetch()
        self.assertEqual({p["source"] for p in posts}, {"news:dailytrust.com", "news:google"})
        self.assertEqual(len(posts), 3)                              # Google item seen twice -> once
        self.assertEqual(RssNewsSource(self.CFG).fetch(), [])        # cursor remembers
        self.assertIn("3/3 requests ok", src.summary())

    def test_one_dead_feed_does_not_stop_others(self):
        self.pages = {"dailytrust.com": b"not xml at all", "news.google.com": GOOGLE}
        posts = RssNewsSource(self.CFG).fetch()
        self.assertEqual(len(posts), 1)

    def test_offline_stops_early(self):
        cfg = dict(self.CFG, google_news={"enabled": False},
                   rss_feeds=[{"url": f"https://site{i}.example/feed"} for i in range(10)])
        src = RssNewsSource(cfg)
        self.assertEqual(src.fetch(), [])
        self.assertEqual(src.stats["stopped"], "looks offline")
        self.assertLess(len(self.calls), 10)

    def test_time_budget(self):
        self.pages = {"dailytrust.com": RSS2}
        base.set_deadline(0)
        try:
            src = RssNewsSource(self.CFG)
            self.assertEqual(src.fetch(), [])
            self.assertEqual(src.stats["stopped"], "time budget")
            self.assertEqual(self.calls, [])
        finally:
            base.set_deadline(None)

    def test_google_news_url(self):
        u = google_news_url("Lakurawa attack", {"hl": "en-NG", "gl": "NG", "ceid": "NG:en"})
        self.assertTrue(u.startswith("https://news.google.com/rss/search?q=Lakurawa+attack+when%3A7d"))


class TestReddit(_TempState):
    def test_disabled_by_default(self):
        src = RedditSource({"reddit": {"enabled": False, "subreddits": ["Nigeria"]}})
        self.assertEqual(src.fetch(), [])
        self.assertIn("disabled", src.summary())

    def test_search_feed(self):
        self.pages = {"reddit.com/r/Nigeria": ATOM_REDDIT}
        src = RedditSource({"reddit": {"enabled": True, "subreddits": ["Nigeria"], "queries": ["Boko Haram"]}})
        posts = src.fetch()
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["source"], "reddit:r/Nigeria")
        self.assertIn("restrict_sr=on", search_url("Nigeria", "x"))


class TestNairaland(_TempState):
    NOW = datetime(2026, 12, 9, 12, 0)

    def test_parse_topics(self):
        topics = parse_topics(NAIRALAND, now=self.NOW)
        self.assertEqual([t["id"] for t in topics], ["8561931", "7000001", "8562000"])
        t = topics[0]
        self.assertEqual(t["title"], "Bandits Sack Niger State Communities, Abduct Dozens")
        self.assertEqual(t["url"], "https://www.nairaland.com/8561931/bandits-sack-niger-state-communities")
        self.assertEqual(t["date"], datetime(2026, 12, 8, 12, 5))       # 1:05pm WAT = 12:05 UTC
        self.assertEqual(topics[1]["date"].year, 2022)
        self.assertEqual(topics[2]["date"], datetime(2026, 12, 9, 8, 15))  # time only = today

    def test_date_parser(self):
        self.assertIsNone(parse_nairaland_date("no date here"))
        # "Dec 31" seen on Jan 1 means last year
        self.assertEqual(parse_nairaland_date("1:00am On Dec 31", now=datetime(2027, 1, 1, 6)).year, 2026)

    def test_source_skips_old_topics(self):
        self.pages = {"nairaland.com/search": NAIRALAND.encode()}
        cfg = {"nairaland": {"enabled": True, "searches": ["bandits"], "boards": [], "days_back": 7}}
        with mock.patch("sources.nairaland.datetime") as dt:
            dt.now.return_value = self.NOW.replace(tzinfo=None)
            dt.side_effect = lambda *a, **k: datetime(*a, **k)
            posts = NairalandSource(cfg).fetch()
        ids = [p["id"] for p in posts]
        self.assertIn("nairaland:8561931", ids)
        self.assertNotIn("nairaland:7000001", ids)                    # 2022 topic dropped
        self.assertTrue(all(p["source"] == "nairaland" for p in posts))


class TestReliefWeb(_TempState):
    def test_parse(self):
        posts = parse_reports(RELIEFWEB)
        self.assertEqual(len(posts), 2)
        p = posts[0]
        self.assertEqual(p["source"], "reliefweb")
        self.assertEqual(p["url"], "https://reliefweb.int/report/nigeria/flash-update-3")
        self.assertEqual(p["hint_country"], "Nigeria")
        self.assertIn("Faskari LGA", p["text"])
        self.assertIn("(via OCHA)", p["text"])
        self.assertEqual(p["date"], "2026-12-07T00:00:00")
        self.assertEqual(posts[1]["url"], "https://reliefweb.int/node/4123457")

    def test_url_has_appname_and_countries(self):
        u = build_url("endit-test", ["Nigeria", "Mali"], "2026-12-01T00:00:00+00:00")
        self.assertIn("appname=endit-test", u)
        self.assertIn("Nigeria", u)
        self.assertIn("Mali", u)

    def test_needs_appname(self):
        with mock.patch.dict(os.environ, {"RELIEFWEB_APPNAME": ""}):
            src = ReliefWebSource({"reliefweb": {"enabled": True, "appname": ""}})
            self.assertEqual(src.fetch(), [])
            self.assertIn("appname", src.summary())
            self.assertEqual(self.calls, [])

    def test_fetch(self):
        self.pages = {"api.reliefweb.int": RELIEFWEB}
        src = ReliefWebSource({"reliefweb": {"enabled": True, "appname": "x"}})
        self.assertEqual(len(src.fetch()), 2)
        self.assertEqual(ReliefWebSource({"reliefweb": {"enabled": True, "appname": "x"}}).fetch(), [])


class TestTelegram(_TempState):
    CFG = {"telegram_web_preview": {"enabled": True},
           "telegram_channels": [{"username": "HumAngleMedia"}, {"username": "@zagazola", "enabled": False},
                                 {"username": "", "name": "unknown"}, "t.me/SomeChannel"]}

    def test_channel_list_from_config(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_CHANNELS": ""}):
            self.assertEqual(channel_list(self.CFG), ["HumAngleMedia", "SomeChannel"])
        with mock.patch.dict(os.environ, {"TELEGRAM_CHANNELS": "a_channel, @other_one"}):
            self.assertEqual(channel_list(self.CFG), ["a_channel", "other_one"])

    def test_parse_preview(self):
        posts = parse_preview(TG_PREVIEW)
        self.assertEqual([p["id"] for p in posts], ["HumAngleMedia/810", "HumAngleMedia/812"])  # photo-only skipped
        p = posts[0]
        self.assertTrue(p["text"].startswith("Terrorists Kill Over 50 Farmers In Northwest Nigeria\nGunmen stormed Zurmi farms."))
        self.assertIn("More detail", p["text"])
        self.assertNotIn("quoted older post", p["text"])
        self.assertEqual(p["date"], "2026-12-09T08:30:00")
        self.assertEqual(p["url"], "https://t.me/HumAngleMedia/810")
        self.assertEqual(p["source"], "telegram:HumAngleMedia")
        self.assertEqual(len(parse_preview(TG_PREVIEW, min_id=810)), 1)

    def test_live_source_falls_back_to_web_preview(self):
        self.pages = {"t.me/s/HumAngleMedia": TG_PREVIEW.encode(), "t.me/s/SomeChannel": b"<html>no such channel</html>"}
        env = {"TELEGRAM_CHANNELS": "", "TELEGRAM_API_ID": "", "TELEGRAM_API_HASH": ""}
        with mock.patch.dict(os.environ, env):
            src = TelegramLiveSource(self.CFG)
            posts = src.fetch()
            self.assertEqual(src.mode, "web")
            self.assertEqual(len(posts), 2)
            self.assertNotIn("msg_id", posts[0])
            self.assertEqual(TelegramLiveSource(self.CFG).fetch(), [])   # cursor per channel



class _FakeMsg:
    def __init__(self, mid, text):
        self.id, self.message = mid, text
        self.date = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)


class _FakeDialog:
    def __init__(self, name, entity, is_channel=True):
        self.name, self.entity, self.is_channel = name, entity, is_channel


def fake_telethon(authorized=True, history=None):
    """A stand-in for telethon.sync: channel -> list of message ids (newest first, like Telegram)."""
    history = history or {}

    class Client:
        calls = []

        def __init__(self, session, api_id, api_hash):
            self.session = session

        def connect(self):
            pass

        def disconnect(self):
            pass

        def is_user_authorized(self):
            return authorized

        def iter_dialogs(self):
            return [_FakeDialog("Some Chat", "chat", is_channel=False), _FakeDialog("My Source Channel ", "src")]

        def iter_messages(self, peer, min_id=0, limit=None):
            Client.calls.append((peer, min_id, limit))
            return [_FakeMsg(i, f"gunmen attacked village {i}") for i in history.get(peer, []) if i > min_id]

    return mock.patch.dict(sys.modules, {"telethon": mock.MagicMock(), "telethon.sync": mock.MagicMock(TelegramClient=Client)}), Client


class TestTelegramApi(_TempState):
    CFG = {"telegram_web_preview": {"enabled": True},
           "telegram_channels": [{"username": "HumAngleMedia"},
                                 {"key": "source-channel", "title_from_export": True, "api_only": True, "source": "telegram:source-channel",
                                  "link_posts": False, "start_after_id": 9334}]}
    KEYS = {"TELEGRAM_CHANNELS": "", "TELEGRAM_API_ID": "123", "TELEGRAM_API_HASH": "abc"}

    def setUp(self):
        super().setUp()
        (Path(self.tmp.name) / "ChatExport_my source channel").mkdir()
        for p in (mock.patch.object(telegram_live, "KEYS_FILE", Path(self.tmp.name) / "none.env"),
                  mock.patch.object(telegram_live, "ROOT", Path(self.tmp.name))):
            p.start()
            self.addCleanup(p.stop)

    def test_api_only_channels_are_not_read_from_the_web(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_CHANNELS": ""}):
            self.assertEqual(channel_list(self.CFG), ["HumAngleMedia"])
            self.assertEqual([c["key"] for c in api_channels(self.CFG)], ["HumAngleMedia", "source-channel"])
            self.assertEqual(api_channels(self.CFG)[1]["title"], "my source channel")

    def test_catches_up_after_the_export_then_only_new_posts(self):
        patch, client = fake_telethon(history={"HumAngleMedia": [811, 810], "src": [9336, 9335, 9334, 9000]})
        with patch, mock.patch.dict(os.environ, self.KEYS):
            src = TelegramLiveSource(self.CFG)
            posts = src.fetch()
            self.assertEqual(src.mode, "api")
            own = [p for p in posts if p["source"] == "telegram:source-channel"]
            self.assertEqual(sorted(p["id"] for p in own), ["source-channel/9335", "source-channel/9336"])
            self.assertTrue(all("url" not in p for p in own))       # adverts channel: never linked
            self.assertEqual(posts[0]["url"], "https://t.me/HumAngleMedia/811")
            self.assertIn(("src", 9334, None), client.calls)
            self.assertEqual(TelegramLiveSource(self.CFG).fetch(), [])   # cursor saved per channel
            self.assertIn(("src", 9336, None), client.calls)

    def test_not_logged_in_falls_back_to_web_without_prompting(self):
        self.pages = {"t.me/s/HumAngleMedia": TG_PREVIEW.encode()}
        patch, _ = fake_telethon(authorized=False)
        with patch, mock.patch.dict(os.environ, self.KEYS):
            src = TelegramLiveSource(self.CFG)
            self.assertEqual(len(src.fetch()), 2)
            self.assertEqual(src.mode, "web")
            self.assertIn("Connect Telegram", src.summary())

    def test_keys_file(self):
        f = Path(self.tmp.name) / "telegram.env"
        f.write_text("# comment\nTELEGRAM_API_ID=42\nTELEGRAM_API_HASH='beef'\n")
        with mock.patch.dict(os.environ, {"TELEGRAM_API_ID": "", "TELEGRAM_API_HASH": ""}):
            del os.environ["TELEGRAM_API_ID"], os.environ["TELEGRAM_API_HASH"]
            self.assertEqual(telegram_live.load_keys(f), ("42", "beef"))

class TestConfigFile(unittest.TestCase):
    def test_shipped_sources_json_is_valid(self):
        cfg = config.load(ROOT / "data" / "sources.json")
        self.assertGreater(len(cfg["rss_feeds"]), 20)
        for f in cfg["rss_feeds"]:
            self.assertTrue(f["url"].startswith("https://"), f)
            self.assertIn("verified", f)
        langs = {q["lang"] for q in cfg["google_news"]["queries"]}
        self.assertEqual(langs, {"en", "fr"})
        self.assertIn("telegram_channels", cfg)

    def test_missing_file_falls_back(self):
        with contextlib.redirect_stdout(io.StringIO()):
            cfg = config.load("/nonexistent/sources.json")
        self.assertIn("rss_feeds", cfg)


class _FakeSource:
    def __init__(self, posts):
        self.posts, self.name = posts, "fake"

    def fetch(self):
        return [dict(p) for p in self.posts]

    def summary(self):
        return "fake ok"


class TestNewsAgent(unittest.TestCase):
    def test_dedup_filter_and_gloss(self):
        from agents import news_agent
        story = {"id": "a1", "date": "2026-12-09T10:00:00", "source": "news:dailytrust.com", "url": "u1",
                 "text": "Bandits kill 12 villagers in Zamfara, abduct 30"}
        same_story_other_site = dict(story, id="b1", source="news:punchng.com", url="u2")
        sources = [
            ("news", _FakeSource([story, same_story_other_site,
                                  {"id": "a2", "date": "2026-12-09T10:00:00", "source": "news:x", "url": None,
                                   "text": "Senate passes 2027 budget"}])),
            ("telegram", _FakeSource([dict(story, id="HumAngle/1", source="telegram:HumAngle")])),
            ("news2", _FakeSource([{"id": "f1", "date": "2026-12-09T10:00:00", "source": "news:lefaso.net", "url": "u3",
                                    "lang": "fr", "text": "Une attaque terroriste fait 9 morts dans la province du Soum"}])),
        ]

        class Broken:
            def fetch(self):
                raise RuntimeError("boom")

        sources.append(("broken", Broken()))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "external_reports.json"
            log = io.StringIO()
            with mock.patch.object(news_agent.llm_extract, "available", lambda: False), contextlib.redirect_stdout(log):
                added = news_agent.run(use_llm=False, max_seconds=30, sources=sources, out=out)
                self.assertEqual(added, 2)
                saved = json.loads(out.read_text())
                self.assertEqual([p["id"] for p in saved], ["a1", "f1"])
                self.assertIn("[EN:", saved[1]["text"])
                # second run: everything already known
                self.assertEqual(news_agent.run(use_llm=False, max_seconds=30, sources=sources, out=out), 0)
                # --only filter
                self.assertEqual(news_agent.run(use_llm=False, sources=sources, out=out, only={"telegram"}), 0)
        self.assertIn("failed: boom", log.getvalue())       # per-source summary line
        self.assertIsNone(base.time_left())   # deadline cleared after the run


if __name__ == "__main__":
    unittest.main()
