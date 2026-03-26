from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Mapping
from typing import Optional

import httpx


class SlackClient:
    def __init__(self, webhook_url: Optional[str]) -> None:
        self._webhook_url = webhook_url
        self._client = httpx.Client(timeout=20.0)

    def close(self) -> None:
        self._client.close()

    def notify(
        self,
        text: str,
        blocks: Optional[list[dict[str, object]]] = None,
    ) -> None:
        if not self._webhook_url:
            return
        payload: dict[str, object] = {"text": text}
        if blocks is not None:
            payload["blocks"] = blocks
        response = self._client.post(self._webhook_url, json=payload)
        response.raise_for_status()

    def post_response(
        self,
        response_url: str,
        payload: dict[str, object],
    ) -> None:
        response = self._client.post(response_url, json=payload)
        response.raise_for_status()


def verify_slack_signature(
    signing_secret: str,
    headers: Mapping[str, str],
    body: bytes,
    max_age_seconds: int = 60 * 5,
) -> bool:
    timestamp = headers.get("x-slack-request-timestamp")
    signature = headers.get("x-slack-signature")
    if not timestamp or not signature:
        return False
    try:
        timestamp_value = int(timestamp)
    except ValueError:
        return False
    if abs(time.time() - timestamp_value) > max_age_seconds:
        return False
    base_string = f"v0:{timestamp}:{body.decode('utf-8')}".encode("utf-8")
    expected = "v0=" + hmac.new(
        signing_secret.encode("utf-8"),
        base_string,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
