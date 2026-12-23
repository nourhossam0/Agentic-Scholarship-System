"""Offline HTML to Markdown. Never load referenced resources."""
import json
import re
from time import perf_counter
from urllib.parse import quote

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter
from pydantic import TypeAdapter, JsonValue

from .content_models import CleanResult
from .html_links import HEADING, PAGING, inventory, markers, resolve_link, warn_dynamic
from .models import FetchResult

NOISE = re.compile(
    r"(?:^|[\s_-])(?:cookie[-_]?(?:banner|consent|notice)|onetrust[-_]banner|"
    r"skip-link|chatbot|twoclick|\w*language-?redirect|advertisement|ad-slot|tracking-pixel|site-footer|global-nav|site-nav)(?:$|[\s_-])", re.I)
JSON = TypeAdapter(JsonValue)


class DocumentConverter(MarkdownConverter):
    convert_main = MarkdownConverter.convert_div
    convert_article = MarkdownConverter.convert_div

    def convert_span(self, el, text, parent_tags):
        # Separate sibling values displayed in adjacent layout cells.
        if getattr(el.next_sibling, "name", None) == "span" and text and not text[-1].isspace():
            following = el.next_sibling.get_text(strip=True)
            if following and following[0].isalnum() and not (
                    text[-1].isdigit() and following[0].isdigit()):
                return text + " "
        return text

    def convert_summary(self, el, text, parent_tags):
        return f"\n\n**{text.strip()}**\n\n"

    def convert_option(self, el, text, parent_tags):
        return f"\n- {text.strip()}\n"

    def convert_img(self, el, text, parent_tags):
        return el.get("alt", "")

    def convert_video(self, el, text, parent_tags):
        return text

    def convert_td(self, el, text, parent_tags):
        return super().convert_td(el, text.replace("|", r"\|"), parent_tags)

    convert_th = convert_td

    def convert_a(self, el, text, parent_tags):
        if not el.get("href"):
            return text
        target = quote(el["href"], safe=":/?#[]@!$&'*+,;=%~-._")
        leading = " " if text[:1].isspace() else ""
        trailing = " " if text[-1:].isspace() else ""
        return f"{leading}[{text.strip()}]({target}){trailing}"


def prepare_tables(soup, result):
    """Keep spans explicit instead of flattening merged rows into a shifted table."""
    for table in reversed(soup.find_all("table")):
        if not table.select_one("[rowspan], [colspan]"):
            continue
        for row in table.find_all("tr"):
            row.name = "div"
            for cell in row.find_all(["th", "td"]):
                spans = [f"{key}={cell[key]}" for key in ("rowspan", "colspan") if key in cell.attrs]
                cell.name = "span"
                if spans:
                    cell.insert(0, "(" + ", ".join(spans) + ") ")
                cell.insert_after(" | ")
            row.insert(0, "Row: ")
        table.name = "div"
        result.warnings.append("Merged table rendered as ordered rows with explicit cell spans.")


def prepare_tree(soup, links, result):
    main = soup.select_one("main, [role=main], article")
    for tag in list(soup.find_all(True)):
        if tag.attrs is None:
            continue
        if tag.name in ("head", "script", "style", "iframe", "object", "embed", "title"):
            tag.decompose()
            continue
        if tag.name == "img" and tag.get("width") == tag.get("height") == "1":
            tag.decompose()
            continue
        if tag.name == "svg":
            if tag.get("aria-label") and tag.get("aria-hidden") != "true":
                tag.replace_with(tag["aria-label"])
            else:
                tag.decompose()
            continue
        marker = markers(tag)
        region = tag.name in ("nav", "footer") or tag.get("role") in ("navigation", "contentinfo")
        if (main and tag.name == "header" and not tag.find_parent(attrs={"role": "main"})
                and not tag.find_parent(["article", "main"])):
            if not tag.find([HEADING, "main", "article"]) and not tag.select_one("[role=main]"):
                tag.decompose()
                continue
        if main and (marker.strip() == "search" or tag.get("role") == "search"):
            if not tag.find_parent(["main", "article"]) and not tag.find("select"):
                tag.decompose()
                continue
        if NOISE.search(marker) or (region and not PAGING.search(marker)
                                    and not tag.select_one('[rel~="next"], [rel~="prev"]')
                                    and not tag.find_parent("article")):
            tag.decompose()
            continue
        link = links.get(id(tag))
        if link:
            title = link.accessible_label or link.title or link.absolute_url
            if not link.absolute_url:
                tag.attrs.pop("href", None)
                if not link.text and title:
                    tag.append(title)
            elif tag.name != "a" or tag.find(["p", "div", "section", "article", HEADING]):
                # Markdown links cannot wrap multiple blocks. Keep the URL in the card.
                if tag.name == "a":
                    tag.name = "div"
                anchor = soup.new_tag("a", href=link.absolute_url)
                anchor.string = link.heading or link.text or title
                if not tag.find(HEADING):
                    tag.append(soup.new_tag("br"))
                tag.append(anchor)
            else:
                tag["href"] = link.absolute_url
                if not link.text:
                    tag.clear()
                    tag.append(link.accessible_label or link.title or link.heading or title)
        if tag.name in ("section", "details", "aside", "header", "footer"):
            tag.name = "div"
        if tag.name == "input" and tag.get("type") in ("button", "submit"):
            tag.replace_with(tag.get("value", ""))
    prepare_tables(soup, result)


def metadata(soup, result):
    if soup.title:
        result.title = soup.title.get_text(" ", strip=True)
    # Ordinary menus, scripts and short pages alone do not warrant rendering.
    result.access_restricted = bool(
        soup.select_one('input[type=password], #challenge-form, [data-sitekey], '
                        '.g-recaptcha, .h-captcha, #paywall, .paywall, iframe[src*="captcha"]')
        or re.search(r"access denied|forbidden|captcha|just a moment|sign in|log in|"
                     r"verify you are human|making sure you.re not a bot|too many requests|authentication required",
                     result.title or "", re.I))
    result.dynamic_shell = bool(
        soup.select_one("#root:empty, #app:empty, #__next:empty")
        and soup.select_one('script[src], script[type=module]'))
    if soup.html:
        result.language = soup.html.get("lang")
    base = soup.find("base", href=True)
    result.base_url = result.source_url
    if base:
        resolved = resolve_link(result.source_url, base["href"])
        if resolved:
            result.base_url = resolved
        else:
            result.warnings.append("Invalid base URL ignored.")
    for script in soup.find_all("script", type=re.compile(r"^application/ld\+json\b", re.I)):
        try:
            value = json.loads(script.string or "")
            json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
            result.json_ld.append(JSON.validate_python(value))
        except (ValueError, RecursionError, OverflowError):
            result.warnings.append("Invalid or too deeply nested JSON-LD ignored.")
    if soup.find("button", string=re.compile("load more|show more", re.I)):
        warn_dynamic(result)
    if soup.select_one("iframe, [aria-busy=true], [hx-get], [data-load-more], "
                       "button[onclick], #root:empty, #app:empty, #__next:empty"):
        warn_dynamic(result)


def clean_html(content: bytes | FetchResult, source_url: str | None = None) -> CleanResult:
    """Extract one static document. A successful fetch supplies its final URL."""
    start = perf_counter()
    encoding = None
    if isinstance(content, FetchResult):
        source_url = content.final_url or source_url or content.requested_url
        if not content.success or content.category != "html":
            return CleanResult(source_url=source_url, error="expected_successful_html")
        encoding = content.encoding
        content = content.content
    result = CleanResult(source_url=source_url or "", original_size_bytes=len(content))
    try:
        if not source_url or not resolve_link("", source_url):
            result.error = "invalid_source_url"
        elif not content.strip():
            result.error = "empty_html"
        else:
            if not encoding and not re.search(rb"charset\s*=", content[:1024], re.I):
                try:
                    content.decode("utf-8")
                    encoding = "utf-8"
                except UnicodeDecodeError:
                    pass
            soup = BeautifulSoup(content, "html.parser", from_encoding=encoding)
            result.encoding = soup.original_encoding
            if soup.contains_replacement_characters:
                result.warnings.append("Some characters could not be decoded.")
            metadata(soup, result)
            links = inventory(soup, result)
            prepare_tree(soup, links, result)
            converter = DocumentConverter(heading_style="ATX", bullets="-", escape_underscores=False)
            result.markdown = converter.convert_soup(soup).strip()
            if not result.markdown:
                result.error = "no_static_content"
                warn_dynamic(result)
    except (ValueError, RecursionError, OverflowError, AssertionError) as exc:
        result.error = "invalid_html"
        result.warnings.append(f"Conversion stopped ({type(exc).__name__}).")
    finally:
        result.duration_seconds = perf_counter() - start
    return result
