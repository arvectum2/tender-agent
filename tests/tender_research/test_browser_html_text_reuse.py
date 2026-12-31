"""Offline behavior parity for the existing browser HTML text projection."""

import subprocess
import sys
from email.message import Message
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from src.tender_research.browser import playwright_fetcher, requests_fetcher

URL = "https://example.invalid/source"
HTML = (
    "<html><title>Заголовок</title><SCRIPT type='text/plain'>hidden\nraw</SCRIPT>"
    "<style>hidden css</style><p> Тендер\n на\t работы </p>"
    "<b>цена &amp; срок</b></html>"
)
TEXT = "Заголовок Тендер на работы цена &amp; срок"


class BrowserHTMLTextReuse(TestCase):
    def test_exact_same_existing_helper(self):
        self.assertIs(
            playwright_fetcher._extract_text_playwright,
            requests_fetcher._extract_text,
        )

    def test_retained_projection_outputs(self):
        for html, expected in (
            (HTML, TEXT),
            ("", ""),
            ("\n   \t", ""),
            ("<script>nothing</script><STYLE>nothing</STYLE>", ""),
            ("<p>a</p> \t <b>b</b>", "a b"),
            ("broken <tag", "broken <tag"),
            ("<p>" + "а" * 500_001 + "</p>", "а" * 500_000),
        ):
            with self.subTest(length=len(html)):
                self.assertEqual(requests_fetcher._extract_text(html), expected)
                self.assertEqual(
                    playwright_fetcher._extract_text_playwright(html), expected
                )
        for f in (
            requests_fetcher._extract_text,
            playwright_fetcher._extract_text_playwright,
        ):
            with self.assertRaises(TypeError):
                f(None)

    def test_default_and_browser_entry_keep_exact_projection(self):
        headers = Message()
        headers["Content-Type"] = "text/html; charset=utf-8"
        resp = MagicMock()
        resp.headers = headers
        resp.status = 200
        resp.url = URL
        resp.read.return_value = HTML.encode("utf-8")
        response_context = MagicMock()
        response_context.__enter__.return_value = resp
        with (
            patch.object(requests_fetcher, "is_private_url", return_value=False),
            patch.object(
                requests_fetcher.urllib.request,
                "urlopen",
                return_value=response_context,
            ) as fetch,
        ):
            default_result = requests_fetcher.RequestsFetcher().fetch(URL)
            fetch.assert_called_once()
        self.assertEqual(default_result.status, "fetched")
        self.assertEqual(default_result.extracted_text, TEXT)
        self.assertEqual(default_result.extracted_title, "Заголовок")
        self.assertEqual(default_result.html, HTML)

        page = Mock()
        page.goto.return_value = SimpleNamespace(status=200)
        page.content.return_value = HTML
        page.title.return_value = "Заголовок"
        page.url = URL
        browser = Mock()
        browser.new_context.return_value.new_page.return_value = page
        manager = MagicMock()
        manager.__enter__.return_value.chromium.launch.return_value = browser
        with (
            patch.dict(
                sys.modules,
                {
                    "playwright": SimpleNamespace(),
                    "playwright.sync_api": SimpleNamespace(
                        sync_playwright=lambda: manager
                    ),
                },
            ),
            patch.object(playwright_fetcher, "is_private_url", return_value=False),
        ):
            browser_result = playwright_fetcher.PlaywrightFetcher().fetch(URL)
        browser.close.assert_called_once()
        page.goto.assert_called_once()
        self.assertEqual(browser_result.status, "fetched")
        self.assertEqual(browser_result.extracted_text, default_result.extracted_text)
        self.assertEqual(browser_result.html, default_result.html)
        self.assertEqual(browser_result.normalized_url, default_result.normalized_url)
        self.assertEqual(browser_result.url_hash, default_result.url_hash)

    def test_playwright_remains_optional_when_not_installed(self):
        code = (
            "import sys; sys.modules['playwright'] = None; "
            "from src.tender_research.browser import playwright_fetcher as p, "
            "requests_fetcher as r; "
            "raise SystemExit(0 if p._extract_text_playwright is r._extract_text else 1)"
        )
        result = subprocess.run(
            [sys.executable, "-B", *(["-O"] if sys.flags.optimize else []), "-c", code],
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        with (
            patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}),
            patch.object(playwright_fetcher, "is_private_url", return_value=False),
        ):
            out = playwright_fetcher.PlaywrightFetcher().fetch(URL)
        self.assertEqual(out.status, "failed")
        self.assertEqual(out.error_message, "playwright not installed")

    def test_eis_challenge_blocks_before_reused_text_projection(self):
        url = "https://zakupki.gov.ru/epz/order/extendedsearch/results.html?fz44=on"
        page = Mock()
        page.goto.return_value = SimpleNamespace(status=200)
        page.content.return_value = (
            "<html><title>Anubis</title><h1>Проверяем, что вы не робот</h1></html>"
        )
        page.url = url
        browser = Mock()
        browser.new_context.return_value.new_page.return_value = page
        manager = MagicMock()
        manager.__enter__.return_value.chromium.launch.return_value = browser
        with (
            patch.dict(
                sys.modules,
                {
                    "playwright": SimpleNamespace(),
                    "playwright.sync_api": SimpleNamespace(
                        sync_playwright=lambda: manager
                    ),
                },
            ),
            patch.object(playwright_fetcher, "is_private_url", return_value=False),
            patch.object(playwright_fetcher, "_extract_text_playwright") as projection,
        ):
            out = playwright_fetcher.PlaywrightFetcher(save_screenshots=True).fetch(url)
        self.assertEqual(out.status, "blocked")
        self.assertIsNone(out.html)
        self.assertIsNone(out.extracted_text)
        projection.assert_not_called()
        page.screenshot.assert_not_called()
        browser.close.assert_called_once()
