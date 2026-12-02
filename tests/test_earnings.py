import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from src.fetcher.earnings import _growth_excerpt, earnings_period
from src.fetcher.rss_fetcher import fetch_source


class EarningsTests(unittest.IsolatedAsyncioTestCase):
    def test_results_title_fiscal_period(self):
        self.assertEqual(earnings_period("Meta Reports Third Quarter 2026 Results"), (2026, 3))
        self.assertEqual(
            earnings_period("AppLovin Announces Fourth Quarter and Full Year 2025 Financial Results"),
            (2025, 4),
        )
        self.assertIsNone(earnings_period("AppLovin to Announce Third Quarter 2026 Results"))
        self.assertIsNone(earnings_period("Meta Announces Quarterly Cash Dividend"))

    def test_growth_passages_are_prioritized_with_actual_page_number(self):
        self.assertTrue(_growth_excerpt([
            "Cash and balance sheet.",
            "",
            "Advertiser onboarding improved ad conversion and retention.",
        ]).startswith("[Page 3]"))

    async def test_feed_only_enriches_published_results_and_preserves_attachment(self):
        source = {"name": "Meta IR", "url": "https://example.com/feed",
                  "category": "earnings", "earnings_company": "meta"}
        rss = b"""<rss version="2.0"><channel>
        <item><title>Meta to Announce Third Quarter 2026 Results</title>
        <pubDate>Wed, 21 Oct 2026 20:00:00 GMT</pubDate></item>
        <item><title>Meta Reports Third Quarter 2026 Results</title>
        <link>https://example.com/release</link>
        <pubDate>Wed, 21 Oct 2026 20:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with (
            patch("src.fetcher.rss_fetcher._fetch_feed_raw", AsyncMock(return_value=rss)),
            patch("src.fetcher.rss_fetcher.fetch_earnings_documents", AsyncMock(
                return_value=("https://example.com/transcript.pdf", "Growth evidence. " * 100)
            )) as documents,
        ):
            rows = await fetch_source(
                None, source, datetime(2026, 10, 21, tzinfo=timezone.utc), None, 3000
            )
        documents.assert_awaited_once_with(None, "meta", (2026, 3))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "https://example.com/transcript.pdf")
        self.assertEqual(rows[0]["category"], "earnings")
