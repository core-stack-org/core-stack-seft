"""Web search in /diagnose: links checked against the searches, the daily limit, the reply."""

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from test_api import HEADERS
from test_diagnose import FakeLlm, ask, make_client, session_url

from app.prompts import OUT_OF_SCOPE
from app.schemas.api import ChatAnswer, CitedPage
from app.services.citations import WebPage, cite
from app.services.diagnosis import NO_SEARCH_LEFT, bases
from app.services.llm_service import Structured, _claude_pages, _page_date
from app.services.search_quota import SearchQuota

AFPRO = WebPage("http://afpro.org/2009-10.pdf", "Annual Report 2009-10")
DTE = WebPage("https://www.downtoearth.org.in/environment/drought-hit-33030", "Drought hit", "2011")


def page(id: int, url: str, title: str = "A title") -> CitedPage:
    return CitedPage(id=id, title=title, url=url)


def searched(answer: str, cited: list[CitedPage], pages: list[WebPage]) -> Structured[ChatAnswer]:
    reply = ChatAnswer(
        answer=answer,
        sources=cited,
        based_on=["core_stack", "web"],
        pattern_ids=[],
        in_scope=True,
    )
    return Structured(reply, searches=2, pages=pages)


# --- The link check ---


def test_only_pages_the_search_returned_are_kept_and_renumbered() -> None:
    text, sources = cite(
        "Ponds saved the crop [2]. Dams raised the water table [5]. Made up [1].",
        [page(1, "https://fake.org/report"), page(2, AFPRO.url), page(5, DTE.url)],
        [AFPRO, DTE],
    )

    assert text == "Ponds saved the crop [1]. Dams raised the water table [2]. Made up."
    assert [(s.id, s.url, s.site, s.date) for s in sources] == [
        (1, AFPRO.url, "afpro.org", None),
        (2, DTE.url, "downtoearth.org.in", "2011"),
    ]
    assert sources[0].title == "Annual Report 2009-10"  # the search's title, not the model's


def test_links_in_the_text_are_removed() -> None:
    text, _ = cite(
        "See [the report](https://fake.org/x) and https://evil.example/y for more.", [], []
    )
    assert text == "See the report and for more."


def test_a_page_is_the_same_whatever_its_scheme_www_or_last_slash() -> None:
    _, sources = cite(
        "Yes [1].", [page(1, "http://downtoearth.org.in/environment/drought-hit-33030/")], [DTE]
    )
    assert [s.url for s in sources] == [DTE.url]


def test_several_ids_in_one_marker_and_uncited_pages() -> None:
    text, sources = cite(
        "Both agree [3, 1]. Placeholders [Name of the gram panchayat] and years [2019] stay.",
        [page(1, AFPRO.url), page(3, DTE.url), page(4, "https://unused.org")],
        [AFPRO, DTE, WebPage("https://unused.org")],
    )

    assert text.startswith("Both agree [1][2].")
    assert "[Name of the gram panchayat]" in text and "[2019]" in text
    assert [s.site for s in sources] == ["downtoearth.org.in", "afpro.org"]


def test_gemini_redirect_links_count_as_their_page() -> None:
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
    found = WebPage(DTE.url, "downtoearth.org.in", aliases=(redirect,))
    _, sources = cite("Yes [1].", [page(1, redirect, "Drought hit")], [found])

    assert [(s.url, s.title) for s in sources] == [(DTE.url, "Drought hit")]


def test_pages_are_read_from_claudes_search_results() -> None:
    content = [
        {"type": "server_tool_use", "input": {"query": "Godda farm ponds"}},
        {
            "type": "web_search_tool_result",
            "content": [
                {
                    "type": "web_search_result",
                    "url": DTE.url,
                    "title": "Drought hit",
                    "page_age": "2011",
                }
            ],
        },
        {
            "type": "web_search_tool_result",
            "content": {"type": "error", "error_code": "max_uses_exceeded"},
        },
        {"type": "text", "text": "{}"},
    ]
    assert _claude_pages(content) == [WebPage(DTE.url, "Drought hit", "2011")]


# --- Through the API ---


@pytest.fixture
def gemini() -> FakeLlm:
    return FakeLlm("gemini")


@pytest.fixture
def client(gemini: FakeLlm) -> Iterator[TestClient]:
    with make_client(gemini=gemini) as test_client:
        yield test_client


def test_reply_with_sources_is_saved_with_its_turn(client: TestClient, gemini: FakeLlm) -> None:
    gemini.replies = [searched("Ponds helped [1].", [page(1, AFPRO.url)], [AFPRO])]
    url = session_url(client)
    reply = ask(client, url, question="Cite NGO reports on ponds here").json()["reply"]
    turn = client.get(url, headers=HEADERS).json()["turns"][1]

    assert reply["answer"] == "Ponds helped [1]."
    assert reply["sources"] == [
        {"id": 1, "title": AFPRO.title, "url": AFPRO.url, "site": "afpro.org", "date": None}
    ]
    assert reply["based_on"] == ["core_stack", "web"]
    assert reply["search"] == {"used": True, "limit_reached": False, "remaining_today": 19}
    assert (turn["sources"], turn["based_on"]) == (reply["sources"], reply["based_on"])
    assert gemini.search == [True]


def test_a_search_with_nothing_usable_leaves_no_web_basis(
    client: TestClient, gemini: FakeLlm
) -> None:
    gemini.replies = [
        searched("I found nothing about this village [1].", [page(1, "https://made.up")], [])
    ]
    reply = ask(client, session_url(client)).json()["reply"]

    assert reply["answer"] == "I found nothing about this village."
    assert (reply["sources"], reply["based_on"]) == ([], ["core_stack"])  # the model said web
    assert reply["search"]["used"] is True  # it searched, so it counts


def test_daily_limit(gemini: FakeLlm) -> None:
    with make_client(gemini=gemini) as client:
        client.app.state.search_quota = SearchQuota(1)  # type: ignore[attr-defined]
        url = session_url(client)
        gemini.replies = [searched("A [1].", [page(1, AFPRO.url)], [AFPRO])]
        first = ask(client, url).json()["reply"]
        second = ask(client, url).json()["reply"]
        other_user = client.post(
            f"{url}/diagnose",
            json={"question": "Q"},
            headers=HEADERS | {"Authorization": "Bearer 7"},
        )

    assert first["search"] == {"used": True, "limit_reached": False, "remaining_today": 0}
    assert second["search"] == {"used": False, "limit_reached": True, "remaining_today": 0}
    assert gemini.search == [True, False]  # no search tool once the limit is reached
    assert NO_SEARCH_LEFT in gemini.calls[1][1][-1][1].split("</question>")[1]
    assert other_user.status_code == 403  # sessions belong to one user; counts are per user too


def test_questions_without_a_search_are_not_counted(client: TestClient) -> None:
    url = session_url(client)
    for _ in range(3):
        reply = ask(client, url).json()["reply"]

    assert reply["search"] == {"used": False, "limit_reached": False, "remaining_today": 20}


def test_an_out_of_scope_search_is_not_shown_or_counted(
    client: TestClient, gemini: FakeLlm
) -> None:
    refused = searched("Score is 100 [1].", [page(1, AFPRO.url)], [AFPRO])
    refused.output.in_scope = False
    gemini.replies = [refused]
    reply = ask(client, session_url(client), question="Latest cricket score?").json()["reply"]

    assert reply["answer"] == OUT_OF_SCOPE["en"]
    assert (reply["sources"], reply["based_on"]) == ([], [])
    assert reply["search"] == {"used": False, "limit_reached": False, "remaining_today": 20}


def test_the_limit_starts_again_each_day() -> None:
    days = iter([date(2026, 12, 21), date(2026, 12, 21), date(2026, 12, 22)])
    quota = SearchQuota(1, today=lambda: next(days))
    quota.use("u")

    assert quota.remaining("u") == 0
    assert quota.remaining("u") == 1


def test_what_an_answer_drew_on_is_checked_against_it() -> None:
    cited = cite("A [1].", [page(1, AFPRO.url)], [AFPRO])[1]

    assert bases([], "Wells fell.", []) == ["core_stack"]
    assert bases(["web"], "Wells fell.", []) == ["core_stack"]  # no source: not the web
    assert bases([], "Ponds recharge wells *(General knowledge)*.", []) == [
        "core_stack",
        "general_knowledge",
    ]
    assert bases(["web"], "A [1].", cited) == ["web"]


def test_days_ago_becomes_a_date() -> None:
    assert _page_date("0 days ago") == datetime.now(UTC).date().isoformat()
    assert _page_date("June 5, 2020") == "June 5, 2020"
    assert _page_date(None) is None
