from ozymandias import db, ingest

FEED = """<?xml version="1.0"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><title>Test</title>
<item>
  <title>Markets &amp; rates: central bank holds</title>
  <link>https://Example.com/a/1/?utm_source=rss&amp;id=7#top</link>
  <description>&lt;p&gt;The bank  held rates.&lt;/p&gt;</description>
  <pubDate>Fri, 13 Nov 2026 10:00:00 GMT</pubDate>
  <media:thumbnail url="https://example.com/img.jpg"/>
</item>
<item>
  <title>Second story</title>
  <link>https://example.com/a/2</link>
</item>
<item><title></title><link>https://example.com/a/3</link></item>
</channel></rss>"""


def test_parse_feed_cleans_and_normalizes():
    articles = ingest.parse_feed(FEED, "Test")
    assert len(articles) == 2  # the untitled item is dropped
    first = articles[0]
    assert first["title"] == "Markets & rates: central bank holds"
    assert first["summary"] == "The bank held rates."
    assert first["url"] == "https://example.com/a/1?id=7"
    assert first["image"] == "https://example.com/img.jpg"
    assert first["published"].startswith("2026-11-13T10:00:00")


def test_store_dedupes_by_url():
    conn = db.connect(":memory:")
    articles = ingest.parse_feed(FEED, "Test")
    assert ingest.store_articles(conn, articles) == 2
    assert ingest.store_articles(conn, articles) == 0
    assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 2


def test_parse_gkg():
    def row(url, title):
        fields = [""] * 27
        fields[1], fields[3], fields[4] = "20261113101500", "news.example.org", url
        fields[26] = f"<PAGE_TITLE>{title}</PAGE_TITLE>" if title else ""
        return "\t".join(fields)

    text = "\n".join(
        [row("https://news.example.org/x", "Something &amp; happened"), row("https://e.org/y", ""), "short\trow"]
    )
    articles = ingest.parse_gkg(text)
    assert len(articles) == 1
    assert articles[0]["title"] == "Something & happened"
    assert articles[0]["source"] == "news.example.org"
    assert articles[0]["image"] is None
    assert articles[0]["published"].startswith("2026-11-13T10:15:00")
