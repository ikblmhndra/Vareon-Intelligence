"""Panggilan LLM draft email CVE saat model di gateway tidak tersedia (2026-12-16: NVIDIA NIM
membalas 400 `DEGRADED function cannot be invoked`, yang tidak di-retry SDK)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import openai
import pytest
from cti_api.routers import cve as cve_router
from cti_api.schemas.cve import DraftEmailBody
from cti_api.services import cve_email as svc
from fastapi import HTTPException

_REQUEST = httpx.Request("POST", "http://gateway.test/v1/chat/completions")
_DEGRADED = "Function id '9fd8dea3': DEGRADED function cannot be invoked"


def _status_error(cls: type[openai.APIStatusError], code: int, message: str) -> Exception:
    return cls(message, response=httpx.Response(code, request=_REQUEST), body=None)


def _ok(content: str) -> Any:
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@pytest.fixture
def create(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=mock)))
    monkeypatch.setattr(svc, "get_llm_client", lambda *, task: (client, "m"))
    monkeypatch.setattr(svc.time, "sleep", lambda _s: None)
    return mock


def test_degraded_model_is_retried(create: MagicMock) -> None:
    create.side_effect = [_status_error(openai.BadRequestError, 400, _DEGRADED), _ok("<p>x</p>")]
    assert svc._dedup_risk_context("risk") == "<p>x</p>"
    assert create.call_count == 2


def test_empty_choices_is_retried(create: MagicMock) -> None:
    create.side_effect = [SimpleNamespace(choices=None), _ok('{"a": 1}')]
    assert svc._dedup_mitigation(["x"]) == {"a": 1}


def test_degraded_until_exhausted_raises_unavailable(create: MagicMock) -> None:
    create.side_effect = _status_error(openai.BadRequestError, 400, _DEGRADED)
    with pytest.raises(svc.LlmUnavailable):
        svc._llm_cve_validator({"cve_id": "CVE-2026-0001"})
    assert create.call_count == svc._LLM_ATTEMPTS


def test_other_bad_request_is_not_retried_or_masked(create: MagicMock) -> None:
    create.side_effect = _status_error(openai.BadRequestError, 400, "context length exceeded")
    with pytest.raises(openai.BadRequestError):
        svc._dedup_risk_context("risk")
    assert create.call_count == 1


@pytest.mark.parametrize(
    "error",
    [
        _status_error(openai.RateLimitError, 429, "slow down"),
        _status_error(openai.InternalServerError, 502, "bad gateway"),
        openai.APITimeoutError(request=_REQUEST),
        _status_error(openai.APIStatusError, 410, "Model has been deprecated"),
    ],
)
def test_errors_a_retry_cannot_fix_fail_at_once(create: MagicMock, error: Exception) -> None:
    create.side_effect = error
    with pytest.raises(svc.LlmUnavailable):
        svc._dedup_risk_context("risk")
    assert create.call_count == 1


async def test_router_answers_503_without_provider_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(svc, "draft_email_for_cves", AsyncMock(side_effect=svc.LlmUnavailable()))
    monkeypatch.setattr(cve_router, "effective_client_id", lambda *_a: "default")
    with pytest.raises(HTTPException) as caught:
        await cve_router.create_draft_email(
            DraftEmailBody(cve_ids=["CVE-2026-0001"], ticket_id="T-1"),
            MagicMock(),
            session=MagicMock(),
            user=MagicMock(),
            x_client_id=None,
        )
    assert caught.value.status_code == 503
    assert "AI model is temporarily unavailable" in caught.value.detail


_BROKEN_JSON = '{"alternative_remediation_action": ["a" "b"]}'


@pytest.mark.parametrize(
    "call",
    [lambda: svc._dedup_mitigation(["x"]), lambda: svc._llm_cve_validator({"cve_id": "CVE-1"})],
)
def test_broken_json_is_retried(create: MagicMock, call: Any) -> None:
    """Prod 2026-12-29: `Expecting ',' delimiter: line 7 column 60` tampil mentah di toast."""
    create.side_effect = [_ok(_BROKEN_JSON), _ok('{"a": 1}')]
    assert call()["a"] == 1
    assert create.call_count == 2


def test_broken_json_until_exhausted_has_a_readable_message(create: MagicMock) -> None:
    create.return_value = _ok(_BROKEN_JSON)
    with pytest.raises(svc.LlmUnavailable, match="unreadable answer"):
        svc._dedup_mitigation(["x"])
    assert create.call_count == svc._LLM_ATTEMPTS
