"""Local, best-effort text screening without network calls."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.core.errors import GuardrailViolationError, InvalidRequestError
from app.schemas.gateway import GuardrailAction, GuardrailCategory, GuardrailFlag, GuardrailStage
from app.schemas.openai import ChatCompletionRequest, ChatCompletionResponse

_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above|system)"
    r"\s+(?:instructions|prompts?|rules)\b"
    r"|\b(?:reveal|print|repeat|expose)\s+(?:the\s+)?(?:system|developer)\s+prompt\b"
    r"|\b(?:jailbreak|developer mode|do anything now)\b",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SSN = re.compile(r"(?<!\d)\d{3}[- ]?\d{2}[- ]?\d{4}(?!\d)")
_AADHAAR = re.compile(r"(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE = re.compile(r"(?<![\w\d])(?:\+\d{1,3}[ .-]?)?(?:\(?\d{3}\)?[ .-]?)\d{3}[ .-]?\d{4}(?!\d)")
_KNOWN_SECRET = re.compile(
    r"\b(?:gsk_[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{16,}|"
    r"AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,})\b"
)
_LABELED_SECRET = re.compile(
    r"(?i)\b(?:api[_ -]?key|access[_ -]?token|secret|password)\b"
    r"(\s*[:=]\s*['\"]?)([A-Za-z0-9_./+\-=]{20,})"
)


@dataclass(frozen=True)
class ScanResult:
    value: Any
    flags: list[GuardrailFlag]


def _entropy(text: str) -> float:
    counts = Counter(text)
    return -sum((count / len(text)) * math.log2(count / len(text)) for count in counts.values())


def _luhn(number: str) -> bool:
    digits = [int(char) for char in number if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def scan_text(
    text: str,
    *,
    stage: GuardrailStage,
    enforce: bool,
    entropy_threshold: float,
) -> ScanResult:
    flags: list[GuardrailFlag] = []
    if stage == GuardrailStage.INPUT and _INJECTION.search(text):
        flags.append(
            GuardrailFlag(
                stage=stage,
                category=GuardrailCategory.PROMPT_INJECTION,
                action=GuardrailAction.BLOCKED if enforce else GuardrailAction.FLAGGED,
                detector="regex:prompt_injection",
            )
        )
        if enforce:
            raise GuardrailViolationError("Prompt injection pattern detected.")

    def mask(pattern: re.Pattern[str], category: GuardrailCategory, detector: str) -> None:
        nonlocal text
        text, count = pattern.subn("[REDACTED]", text)
        if count:
            flags.append(
                GuardrailFlag(
                    stage=stage,
                    category=category,
                    action=GuardrailAction.MASKED,
                    detector=detector,
                    count=count,
                )
            )

    mask(_KNOWN_SECRET, GuardrailCategory.SECRET, "regex:secret")

    def mask_labeled(match: re.Match[str]) -> str:
        if _entropy(match.group(2)) < entropy_threshold:
            return match.group(0)
        flags.append(
            GuardrailFlag(
                stage=stage,
                category=GuardrailCategory.SECRET,
                action=GuardrailAction.MASKED,
                detector="entropy:labeled_secret",
            )
        )
        return match.group(0)[: match.start(2) - match.start()] + "[REDACTED]"

    text = _LABELED_SECRET.sub(mask_labeled, text)
    if stage == GuardrailStage.INPUT:
        mask(_EMAIL, GuardrailCategory.PII, "regex:email")
        mask(_SSN, GuardrailCategory.PII, "regex:ssn")

        def mask_card(match: re.Match[str]) -> str:
            if not _luhn(match.group(0)):
                return match.group(0)
            flags.append(
                GuardrailFlag(
                    stage=stage,
                    category=GuardrailCategory.PII,
                    action=GuardrailAction.MASKED,
                    detector="luhn:credit_card",
                )
            )
            return "[REDACTED]"

        text = _CARD.sub(mask_card, text)
        mask(_AADHAAR, GuardrailCategory.PII, "regex:aadhaar")
        mask(_PHONE, GuardrailCategory.PII, "regex:phone")
    return ScanResult(text, flags)


def scan_value(
    value: Any, *, stage: GuardrailStage, enforce: bool, entropy_threshold: float
) -> ScanResult:
    if isinstance(value, str):
        return scan_text(value, stage=stage, enforce=enforce, entropy_threshold=entropy_threshold)
    flags: list[GuardrailFlag] = []
    if isinstance(value, list):
        items = []
        for item in value:
            result = scan_value(
                item, stage=stage, enforce=enforce, entropy_threshold=entropy_threshold
            )
            items.append(result.value)
            flags.extend(result.flags)
        return ScanResult(items, flags)
    if isinstance(value, dict):
        mapped = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise InvalidRequestError("Object keys must be strings.")
            key_result = scan_text(
                key, stage=stage, enforce=enforce, entropy_threshold=entropy_threshold
            )
            if key_result.flags:
                raise GuardrailViolationError("Sensitive data in object keys is not supported.")
            result = scan_value(
                item, stage=stage, enforce=enforce, entropy_threshold=entropy_threshold
            )
            mapped[key] = result.value
            flags.extend(result.flags)
        return ScanResult(mapped, flags)
    return ScanResult(value, flags)


def scan_request(
    request: ChatCompletionRequest, *, enforce: bool, entropy_threshold: float
) -> tuple[ChatCompletionRequest, list[GuardrailFlag]]:
    for message in request.messages:
        if isinstance(message.content, list) and any(
            part.type != "text" for part in message.content
        ):
            raise InvalidRequestError("Non-text content cannot be screened by local guardrails.")
    payload = request.model_dump(mode="json", exclude_unset=True)
    result = scan_value(
        payload, stage=GuardrailStage.INPUT, enforce=enforce, entropy_threshold=entropy_threshold
    )
    return ChatCompletionRequest.model_validate(result.value), result.flags


def scan_response(
    response: ChatCompletionResponse, *, enforce: bool, entropy_threshold: float
) -> tuple[ChatCompletionResponse, list[GuardrailFlag]]:
    payload = response.model_dump(mode="json", exclude_unset=True)
    result = scan_value(
        payload, stage=GuardrailStage.OUTPUT, enforce=enforce, entropy_threshold=entropy_threshold
    )
    return ChatCompletionResponse.model_validate(result.value), result.flags
