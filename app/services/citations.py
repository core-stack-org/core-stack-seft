"""Checks the web pages an answer cites against the pages its searches really returned."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.schemas.api import CitedPage, Source


@dataclass
class WebPage:
    """A page a web search returned."""

    url: str
    title: str | None = None
    date: str | None = None  # as the search engine gives it
    aliases: tuple[str, ...] = ()  # other links to it, e.g. the search engine's redirect link


# A markdown link [text](url) keeps its text; a bare link is removed: links reach the reader
# only through the sources list, never from the model's text
_LINK = re.compile(r"\[([^\]\n]+)\]\(\s*(?:https?://|www\.)[^)\s]*\s*\)")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]]+")
# [1] or [1, 2]; one or two digits, so "[2019]" and "[Name of the village]" are left alone
_MARKER = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")


def _key(url: str) -> str:
    """The same page whatever its scheme, "www." or last slash."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{parts.path.rstrip('/')}{query}"


def site(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def cite(answer: str, cited: list[CitedPage], pages: list[WebPage]) -> tuple[str, list[Source]]:
    """The answer with only markers that point to a page its searches returned, numbered 1, 2,
    ... in the order first cited, and those pages. A page no marker cites is dropped."""
    found: dict[str, WebPage] = {}
    for page in pages:
        for url in (page.url, *page.aliases):
            found[_key(url)] = page
    valid = {c.id: (found[_key(c.url)], c.title) for c in cited if _key(c.url) in found}

    sources: list[Source] = []
    numbers: dict[str, int] = {}  # page -> its number; two ids for one page get one number

    def renumber(match: re.Match[str]) -> str:
        out: list[int] = []
        for n in (int(x) for x in match.group(1).split(",")):
            if n not in valid:
                continue
            page, title = valid[n]
            key = _key(page.url)
            if key not in numbers:
                numbers[key] = len(sources) + 1
                # Gemini gives the site's name as the title; the model's is better then
                name = page.title if page.title and page.title != site(page.url) else title
                sources.append(
                    Source(
                        id=numbers[key],
                        title=name.strip() or site(page.url),
                        url=page.url,
                        site=site(page.url),
                        date=page.date,
                    )
                )
            if numbers[key] not in out:
                out.append(numbers[key])
        return "".join(f"[{n}]" for n in out)

    text = _URL.sub("", _LINK.sub(r"\1", answer))
    text = _MARKER.sub(renumber, text)
    if text == answer:
        return answer, sources
    # Tidy only where something was removed; two spaces at a line's end are a markdown break
    text = re.sub(r"\(\s*\)", "", text)  # brackets left empty by a removed link
    text = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)
    text = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", text)
    return text.strip(), sources
