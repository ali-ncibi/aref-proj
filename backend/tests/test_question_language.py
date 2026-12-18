from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.graph import _agent_node
from app.agents.language import detect_language, language_rule
from app.agents.prompt import organization_block, prompt_for

BASE = (
    "You are the Northwind Coffee Roasters support assistant. "
    "Answer only from the knowledge base."
)


def test_english_question_with_a_foreign_place_is_english() -> None:
    question = (
        "I live in France. For an order of 30 euros, what do I pay for shipping, "
        "how long does delivery take, and can I return the bag if it is unopened?"
    )
    assert detect_language(question) == "en"


def test_french_question_is_french() -> None:
    assert detect_language("Quels sont les horaires du service client ?") == "fr"


def test_accented_text_without_common_words_is_french() -> None:
    assert detect_language("Délai été") == "fr"


def test_empty_or_symbols_fall_back_to_english() -> None:
    assert detect_language("") == "en"
    assert detect_language("12345 ?") == "en"


def test_prompt_keeps_the_agent_prompt_and_ends_with_the_language_rule() -> None:
    prompt = prompt_for(BASE, "How much do I pay for shipping to France?")
    assert prompt.startswith(BASE)
    assert prompt.rstrip().endswith("names a country or a foreign word.")


def test_empty_prompt_gets_the_default_and_the_language_rule() -> None:
    prompt = prompt_for("", "What is 2+2?")
    assert "helpful assistant for this company" in prompt
    assert prompt.count("The user's question is in English") == 1


def test_organization_block_skips_empty_parts() -> None:
    assert organization_block("Acme", "") == "Organization: Acme"
    assert organization_block("", "Makes widgets.") == "Organization description: Makes widgets."
    assert organization_block("", "") == ""
    assert organization_block("  Acme ", "  ") == "Organization: Acme"


def test_prompt_includes_organization_before_the_language_rule() -> None:
    organization = organization_block("Acme", "Acme sells widgets.")
    prompt = prompt_for(BASE, "What does Acme sell?", organization)
    assert prompt.startswith(BASE)
    assert "Organization: Acme\nOrganization description: Acme sells widgets." in prompt
    assert prompt.rstrip().endswith("names a country or a foreign word.")
    assert prompt.index("Acme sells widgets.") < prompt.index("The user's question is in English")


class _CaptureModel:
    def __init__(self) -> None:
        self.messages: list[Any] = []

    async def ainvoke(self, messages: list[Any], config: Any = None) -> AIMessage:
        self.messages = list(messages)
        return AIMessage(content="ok")


async def test_a_resumed_thread_gets_the_current_system_prompt() -> None:
    model = _CaptureModel()
    state = {
        "messages": [
            SystemMessage(content="Organization: Old"),
            HumanMessage(content="Hi"),
        ]
    }
    config = {"configurable": {"model": model, "system_prompt": "Organization: New"}}
    await _agent_node(state, config)  # type: ignore[arg-type]
    assert [message.type for message in model.messages] == ["system", "human"]
    assert model.messages[0].content == "Organization: New"


def test_rule_names_the_language_twice() -> None:
    rule = language_rule("en")
    assert "English" in rule
    assert "French" not in rule
    assert "French" in language_rule("fr")
