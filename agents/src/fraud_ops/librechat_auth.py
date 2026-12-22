"""Agent Server auth for the LibreChat deployment.

LibreChat sends per-request headers on every MCP tool call (see librechat/librechat.yaml):
the signed-in user and the LibreChat conversation. This handler:

* optionally checks a shared secret header (FRAUD_OPS_SHARED_SECRET). Leave it unset with
  LibreChat: LibreChat's startup check of MCP servers sends none of the configured headers,
  gets a 401, and then treats the server as needing OAuth. For production, restrict the
  deployment by network policy, or validate LibreChat's per-user OIDC token
  ({{LIBRECHAT_OPENID_ACCESS_TOKEN}}) here instead.
* records the LibreChat user as the run's identity (`langgraph_auth_user_id` in traces).

Thread linking doesn't happen here: metadata set in auth handlers isn't copied to MCP runs.
Instead, LibreChat sends the conversation ID in a `session_id` header, and
`http.configurable_headers` in deployments/librechat/langgraph.json passes it into the run's
config, which LangGraph copies into trace metadata. LangSmith picks a run's thread from
`session_id` first, so our agent's trace joins the LibreChat conversation's thread.
"""

from __future__ import annotations

import hmac
import os

from langgraph_sdk import Auth

auth = Auth()


def _header(headers: dict, name: str) -> str | None:
    value = headers.get(name.encode()) or headers.get(name)
    if isinstance(value, bytes):
        value = value.decode()
    return value or None


@auth.authenticate
async def authenticate(headers: dict) -> Auth.types.MinimalUserDict:
    secret = os.environ.get("FRAUD_OPS_SHARED_SECRET")
    if secret:
        sent = _header(headers, "x-fraud-ops-secret") or ""
        if not hmac.compare_digest(sent, secret):
            raise Auth.exceptions.HTTPException(status_code=401, detail="missing or wrong x-fraud-ops-secret")

    return {
        "identity": _header(headers, "x-librechat-user-id") or "anonymous",
        "email": _header(headers, "x-librechat-user-email") or "",
    }
