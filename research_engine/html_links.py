"""Inventory static destinations before modifying the parsed tree."""
import re
from urllib.parse import urljoin, urlsplit

from .content_models import ExtractedLink
from .exceptions import FetchError
from .validation import parse_url

HEADING = re.compile(r"^h[1-6]$")
CARD = re.compile(r"(?:^|[-_ ])(?:card|teaser|tile|result|program|programme)(?:$|[-_ ])", re.I)
TITLE = re.compile(r"(?:^|[-_ ])(?:title|heading|headline)$", re.I)
PAGING = re.compile(r"pagin|pager|page navigation", re.I)
DOWNLOADS = (".pdf", ".doc", ".docx", ".xlsx", ".xls", ".zip", ".csv", ".pptx", ".odt")


def resolve_link(base, href):
    """Syntax checks only. Never call DNS or strip catalog fragments."""
    try:
        value = href.strip()
        if "\\" in value or any(ord(c) < 32 for c in value):
            return None
        if urlsplit(value).scheme and not urlsplit(value).netloc:
            return None
        url = urljoin(base, value)
        parse_url(url)
        return url
    except (ValueError, FetchError):
        return None


def label(node, limit=320):
    parts = []
    for part in node.stripped_strings:
        parts.append(part[:limit])
        limit -= len(part) + 1
        if limit <= 0:
            break
    return " ".join(" ".join(parts).split())


def markers(tag):
    return " ".join([tag.get("id", ""), *tag.get("class", []), tag.get("aria-label", "")]).strip()


def region_of(tag):
    if tag.get("role") in ("main", "navigation", "contentinfo"):
        return {"contentinfo": "footer"}.get(tag["role"], tag["role"])
    return {"nav": "navigation", "main": "main", "footer": "footer",
            "header": "header", "aside": "aside"}.get(tag.name)


def inventory(soup, result):
    """Return an identity lookup for Markdown conversion of the same tree."""
    ids = {tag["id"]: tag for tag in soup.find_all(id=True)}
    by_node = {}
    headings = {}
    contexts = {}
    card_titles = {}
    for tag in soup.find_all(True):
        if HEADING.match(tag.name) or tag.get("role") == "heading" or TITLE.search(markers(tag)):
            # University templates often wrap the heading in a sibling header.
            title = label(tag)
            for container in tag.parents:
                if title:
                    headings[id(container)] = title
                if (container.name in ("section", "article", "main", "nav", "aside", "footer", "body")
                        or container.get("role") in ("main", "navigation")
                        or CARD.search(markers(container))):
                    break
        if (tag.name == "button" and not tag.has_attr("data-href")
                and not tag.has_attr("data-url") and not tag.find_parent("form")
                and not tag.has_attr("aria-expanded")):
            warn_dynamic(result)
        if tag.name in ("a", "area") and tag.has_attr("href"):
            attr = "href"
        elif tag.name == "link" and set(tag.get("rel", [])) & {"next", "prev", "alternate"}:
            attr = "href"
        elif tag.has_attr("data-href"):
            attr = "data-href"
        elif tag.has_attr("data-url") and (tag.name == "button" or tag.get("role") == "link"
                                           or CARD.search(markers(tag))):
            attr = "data-url"
        else:
            if tag.has_attr("onclick") or tag.get("role") == "link":
                warn_dynamic(result)
            continue
        href = tag.get(attr, "")
        url = resolve_link(result.base_url, href) if href.strip() else None
        if not href.strip() or href.lower().lstrip().startswith("javascript:") or (
                href.strip() == "#" and tag.has_attr("onclick")):
            warn_dynamic(result)
        heading = region = scope = None
        paging = bool(set(tag.get("rel", [])) & {"next", "prev"})
        card = None
        for parent in tag.parents:
            heading = heading or headings.get(id(parent))
            # A card footer is part of its article, not site-wide navigation.
            if parent.name in ("header", "footer") and parent.find_parent("article"):
                continue
            region = region or region_of(parent)
            marker = markers(parent)
            paging = paging or bool(PAGING.search(marker))
            if scope is None and parent.name in ("p", "li", "tr", "div", "section", "article", "dd"):
                scope = parent
            if card is None and (parent.name == "article" or CARD.search(marker)):
                card = parent
                scope = parent
            if region in ("navigation", "footer", "main", "aside"):
                break
        if region == "header" and tag.find_parent(["main", "article"]):
            region = "main"
        region = region or "body"
        nested = tag.find(HEADING) or tag.find(class_=TITLE)
        scope = tag if nested else scope or tag
        if id(scope) not in contexts:
            contexts[id(scope)] = label(scope)
        nested = nested or tag.find_parent(HEADING)
        if nested:
            heading = label(nested)
        elif card:
            if id(card) not in card_titles:
                title = card.find(HEADING) or card.find(class_=TITLE)
                card_titles[id(card)] = label(title) if title else None
            heading = card_titles[id(card)] or heading
        image = tag.find("img", alt=True)
        if not image and not tag.get_text(strip=True) and tag.find("svg"):
            image = tag.find("svg").find("title")
        accessible = (tag.get("aria-label") or
                      " ".join(label(ids[key]) for key in tag.get("aria-labelledby", "").split()
                               if key in ids) or tag.get("alt") or (image and (image.get("alt") or label(image))))
        path = urlsplit(url).path.lower() if url else ""
        link = ExtractedLink(
            source_url=result.source_url, href=href, absolute_url=url, attribute=attr,
            text=" ".join(tag.stripped_strings), title=tag.get("title"),
            accessible_label=accessible, heading=heading, region=region,
            context=contexts[id(scope)], is_pagination=paging or bool(PAGING.search(markers(tag))),
            is_pdf=path.endswith(".pdf") or tag.get("type") == "application/pdf",
            is_download=tag.has_attr("download") or path.endswith(DOWNLOADS)
                        or tag.get("type") == "application/pdf",
        )
        result.links.append(link)
        by_node[id(tag)] = link
    return by_node


def warn_dynamic(result):
    message = "Some controls or content may require JavaScript. Only static HTML is available."
    if message not in result.warnings:
        result.warnings.append(message)
