import hashlib
import datetime as dt
import struct
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_site as site
from ipe_web_kit import journal, languages


class Page(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.elements = []
        self.feed(content.decode())

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def tags(self, tag):
        return [attrs for name, attrs in self.elements if name == tag]


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = site.expected_files()

    def test_every_locale_has_copy_and_five_localized_pages(self):
        translations = {file.stem for file in (site.ROOT / "content").glob("*.json")}
        self.assertEqual(translations, set(languages.SUPPORTED))
        for lang in languages.SUPPORTED:
            copy = site.read_json(site.ROOT / "content" / f"{lang}.json")
            self.assertEqual(len(copy["home"]["rules"]), 3)
            for section in site.PAGES:
                with self.subTest(lang=lang, section=section):
                    path = site.route(lang, section)
                    content = self.files[path[1:] + "index.html"]
                    page = Page(content)
                    self.assertEqual(page.tags("html")[0]["lang"], lang)
                    self.assertEqual(len(page.tags("h1")), 1)
                    self.assertEqual(len(page.tags("main")), 1)
                    self.assertEqual(
                        {a["hreflang"]: a["href"] for a in page.tags("link") if a["rel"] == "alternate"},
                        {**site.variants(section), "x-default": site.BASE + site.route("en", section)},
                    )
                    self.assertEqual(
                        [a["href"] for a in page.tags("link") if a["rel"] == "canonical"],
                        [site.BASE + path],
                    )
                    self.assertEqual(
                        {a["lang"]: a["value"] for a in page.tags("option")},
                        {code: site.route(code, section) for code in languages.SUPPORTED},
                    )
                    for link in page.tags("a"):
                        href = link.get("href", "")
                        if href.startswith("/") and not href.startswith("//"):
                            self.assertIn(urlsplit(href).path[1:] + "index.html", self.files)
                    if section in ("", "play"):
                        self.assertEqual(content.decode().count(copy["coming"]), 2 if section == "" else 3)

    def test_privacy_describes_platform_services_and_hosting(self):
        for lang in languages.SUPPORTED:
            with self.subTest(lang=lang):
                content = self.files[site.route(lang, "privacy")[1:] + "index.html"].decode()
                for provider in ("iCloud", "Game Center", "Google Play", "App Store", "GitHub Pages"):
                    self.assertIn(provider, content)
                self.assertIn("IP", content)
                self.assertIn("mailto:" + site.CONTACT, content)

    def test_embedded_assets_are_versioned(self):
        page = Page(self.files["index.html"])
        assets = [a["href"] for a in page.tags("link") if a["rel"] in ("stylesheet", "icon")]
        assets.extend(a["src"] for a in page.tags("script"))
        for asset in assets:
            with self.subTest(asset=asset):
                parts = urlsplit(asset)
                digest = hashlib.sha256(self.files[parts.path[1:]]).hexdigest()[:12]
                self.assertEqual(parse_qs(parts.query), {"v": [digest]})

    def test_sitemap_matches_public_pages(self):
        document = ElementTree.fromstring(self.files["sitemap.xml"])
        urls = {el.text for el in document.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
        paths = [name[:-len("index.html")] for name in self.files if name.endswith("index.html")]
        self.assertEqual(urls, {f"{site.BASE}/{path}" for path in paths})

    def test_journal_editions_and_review_gate(self):
        for path in (site.ROOT / "content/journal").glob("*.json"):
            with self.subTest(post=path.stem):
                post = site.read_json(path)
                self.assertEqual(set(post["editions"]), set(languages.SUPPORTED))
                image = post.get("image")
                self.assertTrue(image is None or (site.ROOT / "assets" / image).is_file())
                for edition in post["editions"].values():
                    self.assertTrue(all(edition[key] for key in ("title", "summary", "body")))
                    self.assertTrue(edition.get("alt") or image is None)
                ready = journal.is_publishable(site.post_editions(path.stem, post))
                dated = post.get("date")
                public = not dated or site.parse_date(dated) <= dt.datetime.now(site.KST).date()
                for lang in languages.SUPPORTED:
                    self.assertEqual(
                        site.route(lang, "journal/" + path.stem)[1:] + "index.html" in self.files,
                        ready and public,
                    )

    def test_approved_article_builds_with_image_and_localized_navigation(self):
        path = site.ROOT / "content/journal/lotus-path.json"
        read_json = site.read_json

        def approved_copy(source):
            data = read_json(source)
            if source == path:
                for edition in data["editions"].values():
                    edition.update(copy_review="iris", copy_review_date="2026-12-12")
            return data

        with patch.object(site, "read_json", side_effect=approved_copy):
            files = site.expected_files()
        article = "ko/journal/lotus-path/index.html"
        page = Page(files[article])
        self.assertIn(b"/ko/journal/lotus-path/", files["ko/journal/index.html"])
        self.assertIn(b"/ko/journal/lotus-path/", files["sitemap.xml"])
        figures = [img for img in page.tags("img") if img.get("alt")]
        self.assertTrue(figures[0]["alt"])
        self.assertIn(urlsplit(figures[0]["src"]).path[1:], files)

    def _journal_assets(self, slug):
        return [
            name for name in self.files
            if name.endswith("index.html") and f"journal/{slug}/" in name
        ]

    def test_as_of_defaults_to_kst_today(self):
        env = dict(site.os.environ)
        env.pop(site.AS_OF_ENV, None)
        with patch.dict(site.os.environ, env, clear=True):
            self.assertEqual(site.as_of(), dt.datetime.now(site.KST).date())
            self.assertEqual(site.as_of("2026-12-15"), dt.date(2026, 12, 15))
        with patch.dict(site.os.environ, {site.AS_OF_ENV: "2026-12-14"}):
            self.assertEqual(site.as_of(), dt.date(2026, 12, 14))
            self.assertEqual(site.as_of("2026-12-13"), dt.date(2026, 12, 13))
        with self.assertRaises(ValueError):
            site.as_of("2026/12/13")

    def test_future_dated_posts_are_withheld_and_released_on_their_date(self):
        # 예약 발행: 검수(copy_review=iris)를 통과해도 date 가 아직 안 온 글은 공개하지 않는다.
        posts = {
            path.stem: site.read_json(path)
            for path in sorted((site.ROOT / "content/journal").glob("*.json"))
        }
        editions = {slug: site.post_editions(slug, post) for slug, post in posts.items()}
        dated = {slug: post["date"] for slug, post in posts.items() if post.get("date")}
        self.assertTrue(dated, "예약 발행을 확인할 date 있는 글이 있어야 한다")

        day = min(site.parse_date(value) for value in dated.values()) - dt.timedelta(days=1)
        before = set(site.scheduled(posts, editions, day))
        for value in sorted({site.parse_date(v) for v in dated.values()}):
            after = set(site.scheduled(posts, editions, value))
            releases = after - before
            with self.subTest(date=value.isoformat()):
                self.assertTrue(releases, "%s 에 공개되는 글이 있어야 한다" % value.isoformat())
                for slug in releases:
                    self.assertEqual(site.parse_date(posts[slug]["date"]), value)
            before = after

    def test_build_respects_as_of_for_missing_dated_and_every_language(self):
        posts = {
            path.stem: site.read_json(path)
            for path in sorted((site.ROOT / "content/journal").glob("*.json"))
        }
        dated = {slug: site.parse_date(post["date"]) for slug, post in posts.items() if post.get("date")}
        undated = {slug for slug, post in posts.items() if not post.get("date")}
        self.assertTrue(dated and undated)

        today = dt.datetime.now(site.KST).date()
        before = site.expected_files(today)
        for slug in dated:
            if dated[slug] > today:
                with self.subTest(slug=slug):
                    self.assertEqual(
                        [name for name in before if f"journal/{slug}/" in name], [],
                        "미래 글 %s 는 public/ 에 없어야 한다" % slug,
                    )
        for slug in undated:
            with self.subTest(slug=slug):
                self.assertIn("ko/journal/%s/index.html" % slug, before)

        for slug, value in dated.items():
            files = site.expected_files(value)
            for lang in languages.SUPPORTED:
                with self.subTest(slug=slug, lang=lang):
                    page = site.route(lang, "journal/" + slug)[1:] + "index.html"
                    self.assertIn(page, files)

    def test_missing_dated_posts_absent_from_journal_index_and_sitemap(self):
        today = dt.datetime.now(site.KST).date()
        files = site.expected_files(today)
        sitemap = files["sitemap.xml"].decode()
        posts = {
            path.stem: site.read_json(path)
            for path in sorted((site.ROOT / "content/journal").glob("*.json"))
        }
        for slug, post in posts.items():
            if post.get("date") and site.parse_date(post["date"]) > today:
                with self.subTest(slug=slug):
                    self.assertNotIn(f"journal/{slug}/", sitemap)
                    self.assertNotIn(
                        f"journal/{slug}/".encode(),
                        files["ko/journal/index.html"],
                    )

    def test_every_page_has_absolute_og_image_and_twitter_card(self):
        # 모든 색인 대상 페이지(12개 언어 · 첫 화면·play·privacy·terms·저널 색인·저널 글)에
        # og:image(절대 https) · width · height · alt 와 twitter:card=summary_large_image 가 있어야 한다.
        for name, content in sorted(self.files.items()):
            if not name.endswith("index.html") or name == "404.html":
                continue
            with self.subTest(page=name):
                page = Page(content)
                meta = {a.get("property") or a.get("name"): a.get("content") for a in page.tags("meta")}
                image = meta.get("og:image", "")
                self.assertTrue(image.startswith("https://"), "og:image 는 절대 주소여야 함: %r" % image)
                self.assertEqual(meta.get("og:image:width"), "1200")
                self.assertEqual(meta.get("og:image:height"), "630")
                self.assertTrue(meta.get("og:image:alt"))
                self.assertEqual(meta.get("twitter:card"), "summary_large_image")

    def test_og_image_file_is_actually_deployed(self):
        # og:image 가 가리키는 파일이 실제 배포 산출물에 들어 있어야 한다(주소만 있고 파일이 없으면 404).
        self.assertTrue(self.files["assets/" + site.OG_IMAGE])
        for name, content in self.files.items():
            if name.endswith("index.html"):
                with self.subTest(page=name):
                    page = Page(content)
                    meta = {a.get("property") or a.get("name"): a.get("content") for a in page.tags("meta")}
                    # og:image 는 우리가 배포하는 실제 파일을 가리킨다.
                    parts = urlsplit(meta["og:image"])
                    self.assertIn(parts.path.lstrip("/"), self.files)

    def test_404_page_shape(self):
        content = self.files["404.html"]
        page = Page(content)
        meta = {a.get("property") or a.get("name"): a.get("content") for a in page.tags("meta")}
        self.assertIn("noindex", meta.get("robots", "").lower())
        self.assertTrue(meta.get("og:image", "").startswith("https://"))
        self.assertEqual(meta.get("twitter:card"), "summary_large_image")
        self.assertEqual(len(page.tags("h1")), 1)
        # 첫 화면으로 돌아가는 링크가 있어야 한다.
        hrefs = [a.get("href", "") for a in page.tags("a")]
        self.assertIn(site.route("en"), hrefs)
        # 사이트와 같은 모양 — 같은 CSS·아이콘을 싣는다.
        links = {a["rel"]: a["href"] for a in page.tags("link") if a.get("rel")}
        for rel in ("stylesheet", "icon"):
            self.assertIn(rel, links)
            self.assertIn(urlsplit(links[rel]).path.lstrip("/"), self.files)

    def test_404_assets_are_root_absolute(self):
        page = Page(self.files["404.html"])
        links = {a["rel"]: a["href"] for a in page.tags("link") if a.get("rel")}
        for rel in ("stylesheet", "icon"):
            with self.subTest(asset=rel):
                self.assertTrue(links[rel].startswith("/"), links[rel])
        self.assertEqual(page.tags("script"), [])

    def test_og_image_uses_canonical_host_and_version(self):
        digest = hashlib.sha256(self.files["assets/" + site.OG_IMAGE]).hexdigest()[:12]
        for name, content in sorted(self.files.items()):
            if not name.endswith(".html"):
                continue
            with self.subTest(page=name):
                page = Page(content)
                meta = {a.get("property") or a.get("name"): a.get("content") for a in page.tags("meta")}
                parts = urlsplit(meta["og:image"])
                self.assertEqual(f"{parts.scheme}://{parts.netloc}", "https://pongdang.ipe.rest")
                self.assertEqual(parse_qs(parts.query), {"v": [digest]})

    def test_og_image_png_dimensions(self):
        data = self.files["assets/" + site.OG_IMAGE]
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (1200, 630))

    def test_404_h1_names_the_error(self):
        self.assertIn("<h1>Page not found</h1>", self.files["404.html"].decode())

    def test_twitter_image_matches_og_image(self):
        for name, content in sorted(self.files.items()):
            if not name.endswith(".html"):
                continue
            with self.subTest(page=name):
                page = Page(content)
                meta = {a.get("property") or a.get("name"): a.get("content") for a in page.tags("meta")}
                self.assertTrue(meta.get("twitter:image"))
                self.assertEqual(meta.get("twitter:image"), meta.get("og:image"))

    def test_404_not_in_sitemap_and_robots(self):
        sitemap = self.files["sitemap.xml"].decode()
        self.assertNotIn("404", sitemap)
        self.assertNotIn(b"404", self.files["robots.txt"])


if __name__ == "__main__":
    unittest.main()
