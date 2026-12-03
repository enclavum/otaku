"""The decision half of a client: typed questions about a state — a yes
or no, one option of several, a level on a scale — put to a decision
model through the engine's System One endpoint, and what it answers: a
probability for every option, never a text. All the questions of a
request are answered in one call, each on its own. What a probability
is taken for — where a yes begins, what counts as unsure — is the
asker's.
"""

import enum
import json
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import ClassVar

from otaku.providers.errors import ProviderError
from otaku.providers.http import DECISION_TIMEOUT, Http
from otaku.providers.openai.completion import RequestSink, Stats
from otaku.settings.providers import ProviderConfig

# The two options of a yes/no question, as its answer names them.
YES = "yes"
NO = "no"


class DecisionQuestionType(enum.Enum):
    """What a question asks for, valued as the wire spells it: the
    probability of a yes, one option of several, or a level on an
    ordered scale."""

    YES_NO = "noul"
    CHOICE = "choice"
    SCORE = "score"


@dataclass(frozen=True)
class DecisionQuestion:
    """One typed question: its type, its words, and what it is answered
    with — a choice's options, a score's levels lowest first, nothing
    for a yes/no. `descriptions` says more of an option where its name
    is not enough (`YES` and `NO` for a yes/no)."""

    type: DecisionQuestionType
    instructions: str
    options: tuple[str, ...] = ()
    descriptions: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DecisionAnswer:
    """A question's answer: the probability of each option, in the
    question's order — `YES` and `NO` for a yes/no."""

    probabilities: Mapping[str, float]


@dataclass(frozen=True)
class Decisions:
    """What one request came to: the answers by the questions' names,
    the tokens the engine read for them — None where it does not say —
    and the seconds it took."""

    answers: Mapping[str, DecisionAnswer]
    input_tokens: int | None
    seconds: float


class SystemOneDecision:
    # ---------- class knowledge: what is true of the engine ----------

    # Whether the engine serves the System One endpoint; the base — the
    # generic provider — does not.
    can_decide: ClassVar[bool] = False

    def __init__(
        self, config: ProviderConfig, http: Http, *, request_sink: RequestSink | None = None
    ) -> None:
        self._config = config
        self._http = http
        self._request_sink = request_sink

    def decide(
        self,
        model: str,
        state: object,
        questions: Mapping[str, DecisionQuestion],
        *,
        timeout: float = DECISION_TIMEOUT,
        purpose: str = "decision",
    ) -> Decisions:
        """Every one of `questions`, by name, answered about `state` — a
        text, or anything JSON spells — by `model`, in one request,
        filed with the request sink as a completion's is. Raises the
        error family: an engine that serves no decision models, a
        refusal (a state too long for the model is one), an answer
        that lacks a question's."""
        name = self._config.name
        if not self.can_decide:
            raise ProviderError(f"{name} serves no decision models.")
        if not questions:
            raise ValueError("a decision request needs a question")
        body: dict[str, object] = {
            "model": model,
            "state": state,
            "questions": {key: _wire_question(question) for key, question in questions.items()},
        }
        request_id = ""
        if self._request_sink is not None:
            request_id = self._request_sink.record_request(name, purpose, body)
        http = self._http.within(timeout, purpose)
        stats = Stats()
        raw: object = None
        status = "ok"
        start = time.monotonic()
        try:
            data = http.post(f"{self._config.url}/systemone", body)
            raw = data.get("answers") if isinstance(data, dict) else None
            usage = data.get("usage") if isinstance(data, dict) else None
            tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
            if isinstance(tokens, int) and not isinstance(tokens, bool):
                stats.prompt_tokens = tokens
            stats.completion_tokens = 0  # a decision writes nothing
            answers: dict[str, DecisionAnswer] = {}
            for key, question in questions.items():
                answer = _read_answer(question, raw.get(key) if isinstance(raw, dict) else None)
                if answer is None:
                    error = ProviderError(f"The answer from {name} lacks a question's.")
                    http.record(error)
                    raise error
                answers[key] = answer
        except Exception as e:
            # The provider's sentence where there is one; a bug's type name.
            status = f"failed: {e if isinstance(e, ProviderError) else type(e).__name__}"
            raise
        finally:
            stats.total_seconds = time.monotonic() - start
            if self._request_sink is not None and request_id:
                self._request_sink.record_response(
                    name,
                    purpose,
                    request_id,
                    status=status,
                    stats=stats,
                    text="" if raw is None else json.dumps(raw, ensure_ascii=False),
                )
        return Decisions(answers, stats.prompt_tokens, stats.total_seconds)


def _wire_question(question: DecisionQuestion) -> dict[str, object]:
    """`question` as the wire spells it: a choice's options as an object
    of their descriptions, null for none; a score's levels as an array,
    lowest first, each with its description where it has one; a
    yes/no's descriptions, where given, under "true" and "false"."""
    wire: dict[str, object] = {
        "type": question.type.value,
        "instructions": question.instructions,
    }
    said = question.descriptions
    if question.type is DecisionQuestionType.CHOICE:
        wire["criteria"] = {option: said.get(option) for option in question.options}
    elif question.type is DecisionQuestionType.SCORE:
        wire["criteria"] = [
            f"{level}: {said[level]}" if level in said else level for level in question.options
        ]
    elif said:
        wire["criteria"] = {
            word: said[option] for option, word in ((YES, "true"), (NO, "false")) if option in said
        }
    return wire


def _read_answer(question: DecisionQuestion, raw: object) -> DecisionAnswer | None:
    """The wire's answer to `question` as a probability per option; None
    where it is not one — no object, an option without its number. A
    catalog may state its pick and no distribution (`_undistributed`)."""
    if not isinstance(raw, dict):
        return None
    if question.type is DecisionQuestionType.YES_NO:
        yes = _probability(raw.get("noul"))
        return None if yes is None else DecisionAnswer({YES: yes, NO: 1.0 - yes})
    stated = raw.get("probabilities")
    if stated is None:
        return _undistributed(question, raw)
    if not isinstance(stated, dict) or not question.options:
        return None
    probabilities: dict[str, float] = {}
    for index, option in enumerate(question.options):
        # A choice's are keyed by the option, a score's by the level's index.
        key = str(index) if question.type is DecisionQuestionType.SCORE else option
        read = _probability(stated.get(key))
        if read is None:
            return None
        probabilities[option] = read
    return DecisionAnswer(probabilities)


def _undistributed(question: DecisionQuestion, raw: dict[str, object]) -> DecisionAnswer | None:
    """An answer that states its pick alone, as probabilities: a choice's
    option takes it all; a score's level — a weighted index, which may
    fall between two levels — is shared between the two. None where the
    pick is none of the question's."""
    options = question.options
    if question.type is DecisionQuestionType.CHOICE:
        chosen = raw.get("choice")
        if chosen not in options:
            return None
        return DecisionAnswer({option: 1.0 if option == chosen else 0.0 for option in options})
    level = raw.get("score")
    if isinstance(level, bool) or not isinstance(level, (int, float)):
        return None
    if not math.isfinite(level) or not 0 <= level <= len(options) - 1:
        return None
    low = int(level)
    share = float(level) - low
    weights = {low: 1.0 - share, low + 1: share}
    return DecisionAnswer({option: weights.get(at, 0.0) for at, option in enumerate(options)})


def _probability(value: object) -> float | None:
    """`value` as a probability, or None: not a number, or outside 0 to 1."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and 0.0 <= value <= 1.0 else None
