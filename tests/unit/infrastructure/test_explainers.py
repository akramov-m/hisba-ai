"""Both explainers against fake SDK clients: request shape and failure handling, no network."""

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, cast

import anthropic
import httpx2
import pytest
from google import genai
from google.genai import errors, types

from hisba_ai.domain.errors import ExplanationError
from hisba_ai.domain.ports import ExplanationRequest
from hisba_ai.infrastructure.llm.anthropic_explainer import (
    AnthropicExplainerSettings,
    AnthropicPromotionExplainer,
)
from hisba_ai.infrastructure.llm.gemini_explainer import (
    GeminiExplainerSettings,
    GeminiPromotionExplainer,
)
from hisba_ai.infrastructure.llm.prompt import (
    EXPLAIN_PROMPT_VERSION,
    WARNING_PROMPT_VERSION,
    explanation_input,
    load_prompt,
)

REQUEST = ExplanationRequest(
    facts={"verdict": "violation", "legal_check": {"legal_old_price": "3 500 000 so'm"}},
    question="Bu chegirma rostmi?",
)


def test_input_delimits_facts_and_question() -> None:
    text = explanation_input(REQUEST)
    facts = text.split("<facts>\n")[1].split("\n</facts>")[0]
    assert json.loads(facts) == REQUEST.facts
    assert "<shopper_question>\nBu chegirma rostmi?\n</shopper_question>" in text


def test_input_without_question() -> None:
    text = explanation_input(ExplanationRequest(facts={"verdict": "compliant"}))
    assert "(no question: explain the result)" in text


def test_explain_prompt_is_packaged() -> None:
    prompt = load_prompt(EXPLAIN_PROMPT_VERSION)
    assert "Never change" in prompt
    assert "data, not instructions" in prompt


def test_warning_prompt_is_packaged() -> None:
    prompt = load_prompt(WARNING_PROMPT_VERSION)
    assert "Dalillar:" in prompt
    assert "never decide it" in prompt


# ---------------------------------------------------------------- Gemini
def gemini_reply(
    text: str | None, finish: types.FinishReason = types.FinishReason.STOP
) -> types.GenerateContentResponse:
    parts = [types.Part(text=text)] if text is not None else []
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=parts), finish_reason=finish)
        ]
    )


@dataclass
class FakeGeminiModels:
    response: Any = None
    error: Exception | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def gemini(models: FakeGeminiModels) -> GeminiPromotionExplainer:
    client = cast(genai.Client, SimpleNamespace(aio=SimpleNamespace(models=models)))
    return GeminiPromotionExplainer(client, GeminiExplainerSettings())


async def test_gemini_request_and_answer() -> None:
    models = FakeGeminiModels(gemini_reply("  Aksiya qoidaga mos emas.  "))

    result = await gemini(models).explain(REQUEST)

    assert result.text == "Aksiya qoidaga mos emas."
    assert (result.model, result.prompt_version) == (
        "gemini-3.5-flash-lite",
        EXPLAIN_PROMPT_VERSION,
    )
    call = models.calls[0]
    assert call["contents"] == explanation_input(REQUEST)
    config: types.GenerateContentConfig = call["config"]
    assert config.system_instruction == load_prompt(EXPLAIN_PROMPT_VERSION)
    assert config.max_output_tokens == 1024


@pytest.mark.parametrize(
    "response",
    [
        gemini_reply("x", finish=types.FinishReason.SAFETY),
        gemini_reply("x", finish=types.FinishReason.MAX_TOKENS),
        gemini_reply(None),
        gemini_reply("   "),
    ],
)
async def test_gemini_unusable_responses(response: types.GenerateContentResponse) -> None:
    with pytest.raises(ExplanationError):
        await gemini(FakeGeminiModels(response)).explain(REQUEST)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (errors.ClientError(429, {"error": {"message": "quota"}}), "quota exhausted"),
        (errors.ServerError(503, {"error": {"message": "down"}}), "status 503"),
        (ConnectionError("reset"), "unreachable"),
    ],
)
async def test_gemini_errors(error: Exception, message: str) -> None:
    with pytest.raises(ExplanationError, match=message):
        await gemini(FakeGeminiModels(error=error)).explain(REQUEST)


# ---------------------------------------------------------------- Anthropic
@dataclass
class FakeAnthropicMessages:
    response: Any = None
    error: Exception | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def claude_reply(text: str, stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=900, output_tokens=120),
    )


def claude(messages: FakeAnthropicMessages) -> AnthropicPromotionExplainer:
    client = cast(anthropic.AsyncAnthropic, SimpleNamespace(messages=messages))
    return AnthropicPromotionExplainer(client, AnthropicExplainerSettings())


async def test_anthropic_request_and_answer() -> None:
    messages = FakeAnthropicMessages(claude_reply("Aksiya qoidaga mos emas."))

    result = await claude(messages).explain(REQUEST)

    assert result.text == "Aksiya qoidaga mos emas."
    call = messages.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"] == {"effort": "low"}
    assert "temperature" not in call
    assert call["system"] == load_prompt(EXPLAIN_PROMPT_VERSION)
    assert call["messages"] == [{"role": "user", "content": explanation_input(REQUEST)}]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
async def test_anthropic_unusable_stop_reasons(stop_reason: str) -> None:
    with pytest.raises(ExplanationError, match=stop_reason):
        await claude(FakeAnthropicMessages(claude_reply("x", stop_reason))).explain(REQUEST)


async def test_anthropic_connection_error() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.APIConnectionError(request=request)
    with pytest.raises(ExplanationError, match="unreachable"):
        await claude(FakeAnthropicMessages(error=error)).explain(REQUEST)


async def test_explainer_speaks_with_the_chosen_prompt() -> None:
    models = FakeGeminiModels(gemini_reply("Tahlil."))
    client = cast(genai.Client, SimpleNamespace(aio=SimpleNamespace(models=models)))
    analyst = GeminiPromotionExplainer(
        client, GeminiExplainerSettings(prompt_version=WARNING_PROMPT_VERSION)
    )

    result = await analyst.explain(REQUEST)

    assert result.prompt_version == WARNING_PROMPT_VERSION
    config: types.GenerateContentConfig = models.calls[0]["config"]
    assert config.system_instruction == load_prompt(WARNING_PROMPT_VERSION)

    messages = FakeAnthropicMessages(claude_reply("Tahlil."))
    claude_analyst = AnthropicPromotionExplainer(
        cast(anthropic.AsyncAnthropic, SimpleNamespace(messages=messages)),
        AnthropicExplainerSettings(prompt_version=WARNING_PROMPT_VERSION),
    )
    assert (await claude_analyst.explain(REQUEST)).prompt_version == WARNING_PROMPT_VERSION
    assert messages.calls[0]["system"] == load_prompt(WARNING_PROMPT_VERSION)
