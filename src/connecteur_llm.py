"""Small model interface and explicit, non-streaming Anthropic HTTP adapter.

No environment discovery, SDK, redirect, DNS lookup or system proxy is used.
The default policy permits only a local simulator, never the production port.
"""
import asyncio
from dataclasses import dataclass, field
import json
import logging
import math
import socket
from typing import Protocol
from urllib.parse import urlsplit


LOG = logging.getLogger("wac.connector")
DELAI_LOCAL_MAX = 30
DELAI_PROXY_REEL_MAX = 90


class ErreurConnecteur(Exception):
    """Only fixed categories and numeric HTTP status may escape the adapter."""

    def __init__(self, code: str, statut_http: int | None = None):
        self.code = code
        self.statut_http = statut_http
        super().__init__(code)


@dataclass(frozen=True)
class ConfigurationMessages:
    base_url: str
    modele: str
    jeton: str = field(repr=False)
    timeout: float = 2.0
    max_tokens: int = 256
    retries: int = 0
    retry_delay: float = 0.05
    autoriser_proxy_reel: bool = False

    @property
    def delai_max_autorise(self):
        if self.autoriser_proxy_reel is True and urlsplit(self.base_url).port == 8082:
            return DELAI_PROXY_REEL_MAX
        return DELAI_LOCAL_MAX

    def __post_init__(self):
        try:
            url = urlsplit(self.base_url)
            port = url.port
            valide = (url.scheme == "http" and url.hostname == "127.0.0.1"
                      and url.netloc == f"127.0.0.1:{port}" and port is not None
                      and 1024 <= port <= 65535 and url.path in ("", "/")
                      and not url.query and not url.fragment
                      and (port != 8082 or self.autoriser_proxy_reel is True))
        except (ValueError, TypeError):
            valide = False
        if not valide:
            raise ErreurConnecteur("endpoint_interdit")
        if (not isinstance(self.jeton, str) or not self.jeton
                # HTTP obs-text is opaque bytes, not an implicit UTF-8 credential.
                # Keep only visible Latin-1; exclude all controls/whitespace/formatting.
                or any(ord(c) > 255 or not c.isprintable() or c.isspace() for c in self.jeton)
                or len(self.jeton) > 512 or ":" in self.jeton):
            raise ErreurConnecteur("auth_configuration")
        if (not isinstance(self.modele, str) or not self.modele.strip()
                or len(self.modele) > 256 or any(ord(c) < 32 for c in self.modele)):
            raise ErreurConnecteur("modele_configuration")
        for value, low, high in [(self.timeout, 0.01, self.delai_max_autorise), (self.retry_delay, 0, 1)]:
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ErreurConnecteur("limite_configuration")
        if (type(self.retries) is not int or not 0 <= self.retries <= 2
                or type(self.max_tokens) is not int or not 1 <= self.max_tokens <= 4096
                or type(self.autoriser_proxy_reel) is not bool):
            raise ErreurConnecteur("limite_configuration")


@dataclass(frozen=True)
class RequeteLLM:
    messages: list[dict]
    systeme: str = ""
    outils: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class AppelOutil:
    id: str
    nom: str
    arguments: dict


@dataclass(frozen=True)
class UsageLLM:
    """Token counts reported by the provider, with None for unavailable fields."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None


@dataclass(frozen=True)
class ReponseLLM:
    texte: str
    appels: tuple[AppelOutil, ...]
    contenu: list[dict]
    identifiant: str
    modele_rapporte: str
    arret: str
    usage: UsageLLM | None = None


def _usage_llm(raw):
    if not isinstance(raw, dict):
        return None
    counts = {}
    for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        value = raw.get(key)
        if type(value) is int and value >= 0:
            counts[key] = value
    return UsageLLM(**counts) if counts else None


class ConnecteurLLM(Protocol):
    async def completer(self, requete: RequeteLLM,
                        annulation: asyncio.Event | None = None) -> ReponseLLM: ...


def _objet_unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _constante_interdite(value):
    raise ValueError("non-finite JSON number")


def _contient_jeton(value, jeton):
    pending = [value]
    while pending:
        element = pending.pop()
        if isinstance(element, str) and jeton in element:
            return True
        if isinstance(element, dict):
            pending.extend(element.keys())
            pending.extend(element.values())
        elif isinstance(element, list):
            pending.extend(element)
    return False


class ClientAnthropicMessages:
    MAX_BODY = 1024 * 1024
    MAX_REQUEST = 64 * 1024

    def __init__(self, configuration: ConfigurationMessages):
        self.configuration = configuration

    async def completer(self, requete: RequeteLLM,
                        annulation: asyncio.Event | None = None) -> ReponseLLM:
        operation = waiter = None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.configuration.timeout
        try:
            if annulation is not None and annulation.is_set():
                raise ErreurConnecteur("annule")
            payload = self._encoder(requete)
            operation = asyncio.create_task(self._tentatives(payload))
            pending = {operation}
            if annulation is not None:
                waiter = asyncio.create_task(annulation.wait())
                pending.add(waiter)
            done, _ = await asyncio.wait(pending, timeout=max(0, deadline - loop.time()),
                                         return_when=asyncio.FIRST_COMPLETED)
            if annulation is not None and annulation.is_set():
                raise ErreurConnecteur("annule")
            if operation not in done or loop.time() >= deadline:
                raise ErreurConnecteur("timeout")
            result = operation.result()
            LOG.info("llm_call status=success")
            return result
        except ErreurConnecteur as exc:
            LOG.info("llm_call status=%s http=%s", exc.code, exc.statut_http)
            raise
        except asyncio.CancelledError:
            LOG.info("llm_call status=annule")
            raise
        finally:
            tasks = [t for t in (operation, waiter) if t is not None]
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    def _encoder(self, requete):
        if (not isinstance(requete.systeme, str) or not isinstance(requete.messages, list)
                or not 1 <= len(requete.messages) <= 32 or not isinstance(requete.outils, list)):
            raise ErreurConnecteur("requete_invalide")
        for message in requete.messages:
            if (not isinstance(message, dict) or set(message) != {"role", "content"}
                    or message["role"] not in ("user", "assistant")
                    or not isinstance(message["content"], (str, list)) or not message["content"]):
                raise ErreurConnecteur("requete_invalide")
        body = dict(model=self.configuration.modele, max_tokens=self.configuration.max_tokens,
                    stream=False, messages=requete.messages)
        if requete.systeme:
            body["system"] = requete.systeme
        if requete.outils:
            body["tools"] = requete.outils
        try:
            raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf8")
        except (ValueError, TypeError, UnicodeError, RecursionError):
            raise ErreurConnecteur("requete_invalide") from None
        if len(raw) > self.MAX_REQUEST:
            raise ErreurConnecteur("requete_trop_grande")
        if _contient_jeton(body, self.configuration.jeton):
            raise ErreurConnecteur("jeton_dans_contenu")
        return raw

    async def _tentatives(self, payload):
        for tentative in range(self.configuration.retries + 1):
            try:
                return await self._envoyer(payload)
            except ErreurConnecteur as exc:
                if exc.statut_http not in (429, 503) or tentative == self.configuration.retries:
                    raise
                LOG.info("llm_retry attempt=%d http=%d", tentative + 1, exc.statut_http)
                await asyncio.sleep(self.configuration.retry_delay)
        raise ErreurConnecteur("budget_epuise")

    async def _envoyer(self, payload):
        writer = None
        try:
            port = urlsplit(self.configuration.base_url).port
            reader, writer = await asyncio.open_connection("127.0.0.1", port,
                                                           family=socket.AF_INET, limit=16384)
            headers = (f"POST /v1/messages HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                       "Content-Type: application/json; charset=utf-8\r\nAccept: application/json\r\n"
                       "Accept-Encoding: identity\r\n"
                       "anthropic-version: 2023-06-01\r\n"
                       f"x-api-key: {self.configuration.jeton}\r\n"
                       f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n").encode("latin-1")
            writer.write(headers + payload)
            await writer.drain()
            header = await reader.readuntil(b"\r\n\r\n")
            lines = header.decode("ascii").split("\r\n")
            status_parts = lines[0].split(" ", 2)
            if len(status_parts) < 2 or status_parts[0] not in ("HTTP/1.0", "HTTP/1.1"):
                raise ErreurConnecteur("protocole_http")
            status = int(status_parts[1])
            if len(status_parts[1]) != 3 or not 100 <= status <= 599:
                raise ErreurConnecteur("protocole_http")
            fields = {}
            for line in lines[1:-2]:
                key, value = line.split(":", 1)
                key = key.lower()
                if key in fields:
                    raise ErreurConnecteur("protocole_http")
                fields[key] = value.strip()
            length = fields.get("content-length", "")
            if ("transfer-encoding" in fields or not length.isascii() or not length.isdecimal()
                    or len(length) > 9 or int(length) > self.MAX_BODY
                    or fields.get("content-encoding", "identity").lower() != "identity"):
                raise ErreurConnecteur("protocole_http")
            data = await reader.readexactly(int(length))
            if status != 200:
                codes = {400: "requete_refusee", 401: "auth_refusee", 404: "modele_inconnu",
                         429: "limite_debit", 500: "erreur_serveur", 503: "indisponible", 529: "surcharge"}
                raise ErreurConnecteur(codes.get(status, "erreur_http"), status)
            if fields.get("content-type", "").split(";", 1)[0].lower() != "application/json":
                raise ErreurConnecteur("protocole_http")
            return self._decoder(data)
        except ErreurConnecteur:
            raise
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            raise ErreurConnecteur("reponse_interrompue") from None
        except (ValueError, UnicodeError):
            raise ErreurConnecteur("protocole_http") from None
        except OSError:
            raise ErreurConnecteur("transport") from None
        finally:
            if writer is not None:
                writer.close()
                writer.transport.abort()

    def _decoder(self, raw):
        try:
            data = json.loads(raw.decode("utf8"), object_pairs_hook=_objet_unique,
                              parse_constant=_constante_interdite)
        except (ValueError, UnicodeError, RecursionError):
            raise ErreurConnecteur("json_invalide") from None
        if _contient_jeton(data, self.configuration.jeton):
            raise ErreurConnecteur("contenu_confidentiel")
        if (not isinstance(data, dict) or data.get("type") != "message"
                or data.get("role") != "assistant" or not isinstance(data.get("id"), str)
                or not data["id"] or not isinstance(data.get("model"), str) or not data["model"]
                or not isinstance(data.get("content"), list)):
            raise ErreurConnecteur("reponse_invalide")
        if data.get("stop_reason") not in ("end_turn", "tool_use"):
            raise ErreurConnecteur("reponse_partielle")
        texts, calls, ids = [], [], set()
        for block in data["content"]:
            if not isinstance(block, dict):
                raise ErreurConnecteur("reponse_invalide")
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                texts.append(block["text"])
            elif block.get("type") == "tool_use":
                identifiant, name, arguments = block.get("id"), block.get("name"), block.get("input")
                if (not isinstance(identifiant, str) or not identifiant or identifiant in ids
                        or not isinstance(name, str) or not name or not isinstance(arguments, dict)):
                    raise ErreurConnecteur("appel_outil_invalide")
                ids.add(identifiant)
                calls.append(AppelOutil(identifiant, name, arguments))
            elif block.get("type") not in ("thinking", "redacted_thinking"):
                raise ErreurConnecteur("reponse_invalide")
        if bool(calls) != (data["stop_reason"] == "tool_use"):
            raise ErreurConnecteur("arret_incoherent")
        text = "".join(texts)
        if not text.strip() and not calls:
            raise ErreurConnecteur("texte_absent")
        return ReponseLLM(text, tuple(calls), data["content"], data["id"], data["model"],
                          data["stop_reason"], usage=_usage_llm(data.get("usage")))
