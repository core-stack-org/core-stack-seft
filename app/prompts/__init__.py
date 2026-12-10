"""Prompt files and the languages they can be written in.

Bump a prompt's version on every change to it; each answer and opinion stores the version it used.
"""

from pathlib import Path

ANSWER_PROMPT_VERSION = "answer-5"  # system.md + answer.md (/diagnose)
OPINION_PROMPT_VERSION = "opinion-5"  # opinion.md (LLM opinion on a session)

# Session language code -> the name used in prompts. A new language needs a line here
# and its code added to `Language` in app/schemas/api.py.
LANGUAGES = {"en": "English", "hi": "Hindi"}

_DIR = Path(__file__).parent


def load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8")


def fill(template: str, language: str) -> str:
    """Put the language's name in place of {language}."""
    return template.replace("{language}", LANGUAGES[language])
