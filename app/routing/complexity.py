"""Deterministic, local routing for configured model tiers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import InvalidRequestError
from app.schemas.gateway import ModelTier, ProviderName
from app.schemas.openai import ChatCompletionRequest

_COMPLEX_TERMS = re.compile(
    r"\b(?:analy[sz]e|compare|reason|derive|prove|debug|architect|evaluate|"
    r"step.by.step|trade.?offs?|multi.step)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Route:
    provider: ProviderName
    model: str
    tier: ModelTier


def select_route(request: ChatCompletionRequest, settings: Settings) -> Route:
    if request.model != "auto":
        matches = [
            Route(provider, model, tier)
            for tier in ModelTier
            for provider, model in [settings.tier_target(tier)]
            if model == request.model
        ]
        if not matches:
            raise InvalidRequestError("Model is not configured in a gateway tier.", param="model")
        if len({match.provider for match in matches}) > 1:
            raise InvalidRequestError(
                "Model is configured for multiple providers; use distinct model IDs.", param="model"
            )
        return matches[0]

    text = "\n".join(message.text_content() for message in request.messages)
    estimated_tokens = (len(text) + 3) // 4
    score = min(1.0, estimated_tokens / settings.routing_long_prompt_tokens)
    if _COMPLEX_TERMS.search(text):
        score = max(score, 0.6)
    tier = ModelTier.REASONING if score >= settings.routing_complexity_threshold else ModelTier.FAST
    provider, model = settings.tier_target(tier)
    return Route(provider, model, tier)
