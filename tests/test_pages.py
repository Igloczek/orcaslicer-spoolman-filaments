"""The Spoolman tab's page."""

import unittest

from spoolman_for_orcaslicer.pages import spoolman_tab_html


class SpoolmanTab(unittest.TestCase):
    def test_embeds_the_address(self):
        html = spoolman_tab_html("http://spoolman.test:7912")
        self.assertIn('src="http://spoolman.test:7912"', html)
        self.assertNotIn("password", html)

    def test_credentials_stay_out_of_the_page(self):
        # OrcaSlicer loads the tab with wxWebView::SetPage; Chromium (WebView2) blocks a frame whose URL
        # holds user:password, and the page source would carry them. The tab loads the bare address and
        # says how to sign in instead.
        html = spoolman_tab_html("https://me:s3cret@spoolman.test:7912/base")
        self.assertNotIn("s3cret", html)
        self.assertNotIn("me:", html)
        self.assertIn('src="https://spoolman.test:7912/base"', html)
        self.assertIn("user name and password", html)

    def test_hint_without_an_address(self):
        self.assertNotIn("<iframe", spoolman_tab_html(""))


if __name__ == "__main__":
    unittest.main()
