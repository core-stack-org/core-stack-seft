"""Prompt files and the languages they can be written in.

Bump a prompt's version on every change to it; each answer and opinion stores the version it used.
"""

from pathlib import Path

ANSWER_PROMPT_VERSION = "answer-6"  # system.md + answer.md (/diagnose)
OPINION_PROMPT_VERSION = "opinion-5"  # opinion.md (LLM opinion on a session)

# Session language code -> the name used in prompts. A new language needs a line here,
# one in OUT_OF_SCOPE, and its code added to `Language` in app/schemas/api.py.
LANGUAGES = {"en": "English", "hi": "Hindi"}

# The reply to an out-of-scope question. The server writes it, not the model, so an answer
# that a crafted question got out of the model is never shown by marking it out of scope.
OUT_OF_SCOPE = {
    "en": (
        "CoRE Stack can only answer questions about this place: its land, water, crops, "
        "people, and the works and schemes that suit it. You could ask, for example, why "
        "water is short here, or which works could help."
    ),
    "hi": (
        "CoRE Stack केवल इस जगह के बारे में सवालों के जवाब दे सकता है: यहाँ की ज़मीन, पानी, "
        "फ़सलें, लोग, और यहाँ के लिए उपयुक्त काम और योजनाएँ। उदाहरण के लिए, आप पूछ सकते हैं "
        "कि यहाँ पानी की कमी क्यों है, या कौन से काम मदद कर सकते हैं।"
    ),
}

_DIR = Path(__file__).parent


def load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8")


def fill(template: str, language: str) -> str:
    """Put the language's name in place of {language}."""
    return template.replace("{language}", LANGUAGES[language])
