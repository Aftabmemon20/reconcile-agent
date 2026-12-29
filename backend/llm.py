"""Unified LLM wrapper with timeout, 2 retries, concurrency limit, disk cache, and usage logging."""

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Optional
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent / ".llm_cache"
ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def _load_dotenv_if_present() -> None:
    """Load key=value pairs from repo-root .env into os.environ if not already set."""
    if not ENV_PATH.exists():
        return
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_dotenv_if_present()


@dataclass
class LLMConfig:
    """Environment-driven LLM configuration. Never hardcodes keys or model names."""

    provider: str = os.getenv("LLM_PROVIDER", "openai_compatible")
    base_url: str = os.getenv("LLM_BASE_URL", "")
    model: str = os.getenv("LLM_MODEL", "")
    api_key: str = os.getenv("LLM_API_KEY", "")
    timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
    max_retries: int = int(os.getenv("LLM_MAX_RETRIES", "2"))
    max_concurrency: int = int(os.getenv("LLM_MAX_CONCURRENCY", "4"))
    cache_dir: Path = Path(os.getenv("LLM_CACHE_DIR", str(DEFAULT_CACHE_DIR)))
    cost_per_1k_input: Decimal = Decimal(os.getenv("LLM_COST_PER_1K_INPUT", "0.00015"))
    cost_per_1k_output: Decimal = Decimal(os.getenv("LLM_COST_PER_1K_OUTPUT", "0.00060"))


@dataclass
class LLMResponse:
    """Structured LLM response with token, cost, and latency telemetry."""

    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: float
    cached: bool = False


class LLMClient:
    """Thread-safe LLM client with disk cache, semaphore concurrency limit, and retries."""

    def __init__(
        self,
        config: Optional[LLMConfig] = None,
        transport_fn: Optional[Callable[[dict[str, Any], float], dict[str, Any]]] = None,
    ) -> None:
        self.config = config or LLMConfig()
        self._semaphore = threading.Semaphore(max(1, self.config.max_concurrency))
        self._transport_fn = transport_fn
        self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_key(self, system_prompt: str, user_prompt: str, tag: str) -> str:
        payload = json.dumps(
            {
                "provider": self.config.provider,
                "model": self.config.model,
                "tag": tag,
                "system": system_prompt,
                "user": user_prompt,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _compute_cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        in_cost = (Decimal(input_tokens) / Decimal("1000")) * self.config.cost_per_1k_input
        out_cost = (Decimal(output_tokens) / Decimal("1000")) * self.config.cost_per_1k_output
        return (in_cost + out_cost).quantize(Decimal("0.000001"))

    def _default_transport(self, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        if not self.config.base_url or not self.config.model or not self.config.api_key:
            raise RuntimeError("LLM_BASE_URL, LLM_MODEL, and LLM_API_KEY must be set in environment")

        url = self.config.base_url.rstrip("/") + "/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def complete_json(self, system_prompt: str, user_prompt: str, tag: str = "default") -> LLMResponse:
        """Send a JSON-mode completion request with caching, retries, and concurrency limit."""
        key = self._cache_key(system_prompt, user_prompt, tag)
        cache_path = self.config.cache_dir / f"{key}.json"
        if cache_path.exists():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            return LLMResponse(
                text=cached["text"],
                input_tokens=cached["input_tokens"],
                output_tokens=cached["output_tokens"],
                cost_usd=Decimal(cached["cost_usd"]),
                latency_ms=0.0,
                cached=True,
            )

        body = {
            "model": self.config.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        transport = self._transport_fn or self._default_transport

        last_exc: Optional[Exception] = None
        for attempt in range(self.config.max_retries + 1):
            start = time.perf_counter()
            try:
                with self._semaphore:
                    raw = transport(body, self.config.timeout_seconds)
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                text = raw["choices"][0]["message"]["content"]
                usage = raw.get("usage", {})
                in_tok = int(usage.get("prompt_tokens", 0))
                out_tok = int(usage.get("completion_tokens", 0))
                cost = self._compute_cost(in_tok, out_tok)

                cache_path.write_text(
                    json.dumps(
                        {
                            "text": text,
                            "input_tokens": in_tok,
                            "output_tokens": out_tok,
                            "cost_usd": str(cost),
                        }
                    ),
                    encoding="utf-8",
                )
                logger.info(
                    "llm_call tag=%s model=%s in_tok=%d out_tok=%d cost_usd=%s latency_ms=%.2f",
                    tag,
                    self.config.model,
                    in_tok,
                    out_tok,
                    cost,
                    latency_ms,
                )
                return LLMResponse(
                    text=text,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                    cached=False,
                )
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if attempt < self.config.max_retries:
                    if exc.code == 429:
                        retry_after = exc.headers.get("Retry-After") if exc.headers else None
                        wait_s = float(retry_after) if retry_after and retry_after.isdigit() else 15.0 * (attempt + 1)
                        time.sleep(wait_s)
                    else:
                        time.sleep(0.5 * (2**attempt))
            except (urllib.error.URLError, TimeoutError, RuntimeError, KeyError, json.JSONDecodeError) as exc:
                last_exc = exc
                if attempt < self.config.max_retries:
                    time.sleep(0.2 * (2**attempt))

        raise RuntimeError(f"LLM call failed after {self.config.max_retries + 1} attempts: {last_exc}")
