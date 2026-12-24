"""Stdio bridge to the Splunk MCP Server app.

The app speaks MCP over HTTPS on Splunk's management port; the pipeline's Claude sessions
launch stdio servers. This script is the stdio side and forwards every call, adding the
bearer token so it never appears in the generated ``.mcp.json``.

Settings, all from the environment:
  SPLUNK_MCP_URL         required, e.g. https://host.docker.internal:8089/services/mcp
  SPLUNK_MCP_TOKEN       the token on its own, without the word Bearer
  AUTH_HEADER            instead of the token: the whole Authorization header value
  KEY_VAULT_URL          instead of both: read the header from the vault secret
                         ``splunk-auth-header``
  SPLUNK_MCP_VERIFY_TLS  default true. false accepts Splunk's self signed certificate, and
                         only for a Splunk on this machine (see LOCAL_HOSTS)

    python3 core/threatpipe/splunk_launcher.py --check

connects once, prints which of the allowed tools Splunk offers and exits, to test the
settings without a model run.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from fastmcp.client.transports import StreamableHttpTransport

# The only hosts where an unverified certificate, or plain http, is accepted: the traffic
# never leaves the machine, so there is nobody in the middle to present a false certificate.
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})
VAULT_SECRET = "splunk-auth-header"
# The only tools passed through. The app also offers user, KV store, alert and saved search
# tools, and its token can carry an administrator's rights. A saved search runs whatever it
# holds, side effects included. Session permissions are a second fence, not the only one.
ALLOWED_TOOLS = frozenset({"splunk_run_query", "splunk_get_info"})
CHECK_TIMEOUT_SECONDS = 30
_TRUE = frozenset({"", "1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


class ConfigError(Exception):
    """A setting is missing or unsafe. The message is shown as is, so it holds no secret."""


@dataclass(frozen=True)
class Settings:
    """Everything needed to reach Splunk's MCP endpoint."""

    url: str
    authorization: str = field(repr=False)
    verify_tls: bool = True

    @property
    def secret(self) -> str:
        """The credential without its scheme word, for scrubbing messages."""
        return self.authorization.split()[-1]


def _setting(env: Mapping[str, str], name: str) -> str:
    return env.get(name, "").strip()


def _vault_header(vault_url: str) -> str:
    try:
        from azure.identity import DefaultAzureCredential
        from azure.keyvault.secrets import SecretClient

        client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())
        return (client.get_secret(VAULT_SECRET).value or "").strip()
    except Exception as exc:  # noqa: BLE001 (any vault failure means no credential)
        # The type only: a vault error message can quote the request it failed on.
        raise ConfigError(
            f"Key Vault unavailable ({type(exc).__name__}), cannot load {VAULT_SECRET}"
        ) from None


def _authorization(env: Mapping[str, str]) -> str:
    token = _setting(env, "SPLUNK_MCP_TOKEN")
    if token:
        # Pasting the whole header is an easy slip, and "Bearer Bearer" fails as a bare 401.
        if token.lower().startswith("bearer "):
            token = token[len("bearer "):].strip()
        if not token.isascii() or any(c.isspace() for c in token):
            raise ConfigError("SPLUNK_MCP_TOKEN has a space or odd character in it; paste it again")
        return f"Bearer {token}"
    header = _setting(env, "AUTH_HEADER")
    vault_url = _setting(env, "KEY_VAULT_URL")
    if not header and vault_url:
        header = _vault_header(vault_url)
    if not header:
        raise ConfigError("no Splunk credential: set SPLUNK_MCP_TOKEN (or AUTH_HEADER)")
    if not (header.isascii() and header.isprintable()):
        raise ConfigError("the Splunk Authorization header has a line break or odd character in it")
    return header


def _verify_tls(env: Mapping[str, str], host: str) -> bool:
    value = _setting(env, "SPLUNK_MCP_VERIFY_TLS").lower()
    if value in _TRUE:
        return True
    if value not in _FALSE:
        raise ConfigError("SPLUNK_MCP_VERIFY_TLS must be true or false")
    if host not in LOCAL_HOSTS:
        raise ConfigError(
            f"SPLUNK_MCP_VERIFY_TLS=false is only allowed for {', '.join(sorted(LOCAL_HOSTS))}, "
            f"not {host}"
        )
    return False


def load_settings(env: Mapping[str, str]) -> Settings:
    """Read and check the settings, raising ConfigError with one line that says what to fix."""
    url = _setting(env, "SPLUNK_MCP_URL")
    if not url:
        raise ConfigError("SPLUNK_MCP_URL is not set, e.g. https://<host>:8089/services/mcp")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""
    if not host or parts.scheme not in ("http", "https"):
        raise ConfigError("SPLUNK_MCP_URL is not an http or https address")
    if parts.username or parts.password:
        raise ConfigError("SPLUNK_MCP_URL must not carry a user name or password")
    if parts.scheme == "http" and host not in LOCAL_HOSTS:
        raise ConfigError("SPLUNK_MCP_URL must be https, or the token would cross the network in clear")
    verify = _verify_tls(env, host)
    return Settings(url=url, authorization=_authorization(env), verify_tls=verify)


def _transport(settings: Settings) -> StreamableHttpTransport:
    # Imported here so a missing setting is reported at once and the settings can be
    # tested without fastmcp installed.
    from fastmcp.client.transports import StreamableHttpTransport

    return StreamableHttpTransport(
        settings.url,
        headers={"Authorization": settings.authorization},
        verify=None if settings.verify_tls else False,
    )


def serve(settings: Settings) -> None:
    """Forward MCP between stdio and Splunk until the client goes away."""
    from fastmcp.server import create_proxy

    # mode="auto" settles the protocol version with Splunk on its own: the default copies
    # whatever the Claude session speaks, which an older app may not.
    proxy = create_proxy(_transport(settings), mode="auto", name="splunk-mcp-server")
    proxy.enable(names=set(ALLOWED_TOOLS), components={"tool"}, only=True)
    proxy.run(transport="stdio", show_banner=False)


async def list_tools(settings: Settings) -> list[str]:
    """The allowed tools that Splunk offers this token."""
    from fastmcp import Client

    async with Client(_transport(settings), timeout=CHECK_TIMEOUT_SECONDS) as client:
        return sorted({tool.name for tool in await client.list_tools()} & ALLOWED_TOOLS)


def _root_cause(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def check(settings: Settings) -> int:
    """Connect once and say what came back."""
    try:
        names = asyncio.run(list_tools(settings))
    except Exception as exc:  # noqa: BLE001 (a check reports whatever went wrong)
        cause = _root_cause(exc)
        reason = f"{type(cause).__name__}: {cause}".replace(settings.secret, "[hidden]")
        # A rejected token comes back as a generic server error, so name it as a suspect.
        print(f"splunk: cannot use {settings.url}: {reason}. "
              "Check that Splunk is running, the address, and the token.", file=sys.stderr)
        return 1
    missing = sorted(ALLOWED_TOOLS - set(names))
    if missing:
        print(f"splunk: connected to {settings.url}, but it does not offer {', '.join(missing)}",
              file=sys.stderr)
        return 1
    print(f"splunk: connected to {settings.url}, tools: {', '.join(names)}")
    return 0


def main(argv: list[str]) -> int:
    try:
        settings = load_settings(os.environ)
    except ConfigError as exc:
        print(f"splunk: {exc}", file=sys.stderr)
        return 1
    if "--check" in argv:
        return check(settings)
    serve(settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
