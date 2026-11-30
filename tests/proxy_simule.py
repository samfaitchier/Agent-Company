"""Ephemeral loopback HTTP simulator. Fictitious fixtures only; no upstream."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import json


PORTS_SIMULES = set()
JETON_TEST = "wac-test-only"
TEXTE_TEST = "Café Démo : accueil professionnel."


def message(texte=TEXTE_TEST, *, contenu=None, arret="end_turn"):
    return {"id": "msg_simule_001", "type": "message", "role": "assistant",
            "model": "modele-simule", "content": contenu if contenu is not None else
            [{"type": "text", "text": texte}], "stop_reason": arret,
            "stop_sequence": None, "usage": {"input_tokens": 4, "output_tokens": 8}}


def appel(identifiant="call_add_001", nom="addition", arguments=None):
    return message(contenu=[{"type": "tool_use", "id": identifiant, "name": nom,
                            "input": {"a": 2, "b": 3} if arguments is None else arguments}], arret="tool_use")


@dataclass
class FauxProxy:
    url: str = ""
    requetes: list = field(default_factory=list)
    fermetures: int = 0


@asynccontextmanager
async def faux_proxy(*reponses, repondre=None, jeton_attendu=JETON_TEST):
    proxy, connexions = FauxProxy(), {}
    fixtures = list(reponses) or [{"json": message()}]
    fermeture = False

    async def traiter(reader, writer):
        try:
            header = await reader.readuntil(b"\r\n\r\n")
            lignes = header.decode("latin-1").split("\r\n")
            headers = dict(line.split(": ", 1) for line in lignes[1:-2])
            raw = await reader.readexactly(int(headers["Content-Length"]))
            body = json.loads(raw.decode("utf8"))
            proxy.requetes.append({"route": lignes[0], "headers": headers, "body": body,
                                   "raw": raw, "raw_headers": header})
            fixture = repondre(body) if repondre else (fixtures.pop(0) if fixtures else {"statut": 500})
            if fixture.get("attendre_fermeture"):
                await reader.read()
                return
            await asyncio.sleep(fixture.get("delai", 0))
            status = fixture.get("statut", 200)
            if headers.get("x-api-key") != jeton_attendu:
                status = 401
            if body.get("model") == "inconnu":
                status = 400
            data = fixture.get("raw", json.dumps(fixture.get("json", message()), ensure_ascii=False).encode("utf8"))
            response = fixture.get("http", (f"HTTP/1.1 {status} Test\r\n"
                f"Content-Type: application/json; charset=utf-8\r\nContent-Length: {len(data)}\r\n"
                "Connection: close\r\n\r\n").encode("ascii") + data)
            if fixture.get("goutte"):
                for octet in response:
                    writer.write(bytes([octet])); await writer.drain()
                    await asyncio.sleep(0.01)
            else:
                writer.write(response); await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            proxy.fermetures += 1
            writer.close()
            writer.transport.abort()

    def connecter(reader, writer):
        if fermeture:
            writer.transport.abort()
            return
        tache = asyncio.create_task(traiter(reader, writer))
        connexions[tache] = writer
        tache.add_done_callback(connexions.pop)

    server = await asyncio.start_server(connecter, "127.0.0.1", 0, limit=65536)
    port = server.sockets[0].getsockname()[1]
    assert port != 8082
    proxy.url = f"http://127.0.0.1:{port}"
    PORTS_SIMULES.add(port)
    try:
        yield proxy
    finally:
        fermeture = True
        server.close()
        try:
            actives = list(connexions.items())
            for tache, writer in actives:
                writer.transport.abort()
                tache.cancel()
            await asyncio.gather(*(tache for tache, _ in actives), return_exceptions=True)
            await server.wait_closed()
        finally:
            PORTS_SIMULES.discard(port)
