"""Groq verdict call: structured output, 429 backoff honouring retry-after, model fallback,
one validation-repair retry, TPM pacing and a JSONL call log (never logs the key or prompt text)."""

from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import ValidationError

from classq.assess import config as cfg
from classq.assess.schema import VERDICT_JSON_SCHEMA, LLMVerdict


class AssessmentError(RuntimeError):
    pass


def get_client():
    """Build a Groq client from GROQ_API_KEY (env) or st.secrets; fail clearly if missing."""
    key = os.environ.get(cfg.API_KEY_ENV)
    if not key:
        try:  # Streamlit Cloud
            import streamlit as st  # noqa: PLC0415

            key = st.secrets.get(cfg.API_KEY_ENV)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            key = None
    if not key:
        raise AssessmentError(
            f"{cfg.API_KEY_ENV} is not set. Set it as an environment variable or in Streamlit secrets "
            "(free key from console.groq.com)."
        )
    from groq import Groq  # noqa: PLC0415

    return Groq(api_key=key, max_retries=0, timeout=90.0)


@dataclass
class CallResult:
    verdict: LLMVerdict
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    attempts: list[dict] = field(default_factory=list)
    fell_back: bool = False


# ---------------------------------------------------------------- pacing (per process)
_rate_state: dict[str, dict[str, float]] = {}


def _parse_duration(s: str | None) -> float | None:
    """Groq reset headers look like '2.69s', '1m26.4s', '120ms'."""
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass
    total, found = 0.0, False
    for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", s):
        found = True
        total += float(num) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total if found else None


def _record_headers(model: str, headers: Any) -> None:
    try:
        rem = headers.get("x-ratelimit-remaining-tokens")
        reset = _parse_duration(headers.get("x-ratelimit-reset-tokens"))
        if rem is not None:
            _rate_state[model] = {"remaining": float(rem), "reset_at": time.time() + (reset or 60.0)}
    except Exception:  # noqa: BLE001
        pass


def _pace(model: str, needed_tokens: int, sleep: Callable[[float], None]) -> float:
    st = _rate_state.get(model)
    if not st:
        return 0.0
    wait = st["reset_at"] - time.time()
    if st["remaining"] < needed_tokens and wait > 0:
        wait = min(wait + 0.5, 65.0)
        sleep(wait)
        return wait
    return 0.0


def _retry_after(exc: Exception) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) or {}
    for h in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        val = _parse_duration(headers.get(h)) if hasattr(headers, "get") else None
        if val is not None:
            return val
    return None


def _status(exc: Exception) -> int | None:
    return getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)


def log_call(entry: dict) -> None:
    cfg.CALL_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with cfg.CALL_LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _create(client, model: str, messages: list[dict]):
    kwargs = dict(
        model=model,
        messages=messages,
        temperature=cfg.TEMPERATURE,
        max_completion_tokens=cfg.MAX_COMPLETION_TOKENS,
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "class_assessment", "schema": VERDICT_JSON_SCHEMA, "strict": True},
        },
        **cfg.MODEL_PARAMS.get(model, {}),
    )
    raw_api = getattr(client.chat.completions, "with_raw_response", None)
    if raw_api is not None and hasattr(raw_api, "create"):
        raw = raw_api.create(**kwargs)
        _record_headers(model, raw.headers)
        return raw.parse()
    return client.chat.completions.create(**kwargs)


def call_verdict(
    messages: list[dict],
    *,
    client=None,
    models: tuple[str, ...] = cfg.MODEL_CHAIN,
    est_input_tokens: int = 0,
    log_context: dict | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CallResult:
    """Call the model chain until one returns a valid LLMVerdict."""
    client = client or get_client()
    attempts: list[dict] = []
    last_err: Exception | None = None
    for mi, model in enumerate(models):
        msgs = list(messages)
        repaired = False
        retries = 0
        while True:
            waited = _pace(model, est_input_tokens + cfg.MAX_COMPLETION_TOKENS, sleep)
            t0 = time.time()
            entry: dict = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "model": model,
                "prompt_version": cfg.PROMPT_VERSION,
                "est_input_tokens": est_input_tokens,
                "paced_wait_s": round(waited, 2),
                **(log_context or {}),
            }
            try:
                resp = _create(client, model, msgs)
            except Exception as exc:  # noqa: BLE001
                status = _status(exc)
                transient_net = type(exc).__name__ in ("APIConnectionError", "APITimeoutError")
                if status is None and not transient_net:
                    raise  # programming / local error: do not burn retries or quota
                latency = time.time() - t0
                entry.update(status="error", http_status=status, error=type(exc).__name__, latency_s=round(latency, 2))
                log_call(entry)
                attempts.append(entry)
                last_err = exc
                if status == 429 or (status is not None and status >= 500) or transient_net:
                    ra = _retry_after(exc)
                    if retries < cfg.MAX_RETRIES_PER_MODEL and (ra is None or ra <= cfg.MAX_RETRY_WAIT_S):
                        retries += 1
                        delay = ra if ra is not None else cfg.BASE_BACKOFF_S * (2 ** (retries - 1))
                        sleep(delay + random.uniform(0, 1.0))
                        continue
                    break  # fall back to the next model
                if status == 413:
                    raise AssessmentError("Prompt too large for the free-tier TPM budget") from exc
                break  # other 4xx: try the next model
            latency = time.time() - t0
            usage = getattr(resp, "usage", None)
            pt = int(getattr(usage, "prompt_tokens", 0) or 0)
            ct = int(getattr(usage, "completion_tokens", 0) or 0)
            choice = resp.choices[0]
            content = choice.message.content or ""
            entry.update(
                status="ok",
                prompt_tokens=pt,
                completion_tokens=ct,
                total_tokens=pt + ct,
                latency_s=round(latency, 2),
                finish_reason=getattr(choice, "finish_reason", None),
            )
            try:
                verdict = LLMVerdict.model_validate(json.loads(content))
            except (json.JSONDecodeError, ValidationError) as exc:
                entry.update(status="invalid", error=str(exc)[:300])
                log_call(entry)
                attempts.append(entry)
                last_err = exc
                if not repaired:
                    repaired = True
                    msgs = list(messages) + [
                        {"role": "assistant", "content": content[:4000]},
                        {"role": "user", "content": f"That JSON failed validation: {str(exc)[:600]}\n"
                                                    "Return the corrected complete JSON only."},
                    ]
                    continue
                break
            log_call(entry)
            attempts.append(entry)
            return CallResult(verdict, model, pt, ct, latency, attempts, fell_back=mi > 0)
    raise AssessmentError(f"All models failed; last error: {type(last_err).__name__}: {str(last_err)[:200]}")
