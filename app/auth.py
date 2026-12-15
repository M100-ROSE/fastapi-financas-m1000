"""JWT HS256 + hash de senha usando apenas a biblioteca padrão (hmac/hashlib)."""

import base64
import hashlib
import hmac
import json
import time


def _b64url(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def hash_senha(usuario: str, senha: str) -> str:
    """Hash de demonstração — em produção, use bcrypt/argon2."""
    return hashlib.sha256(f"{usuario}:{senha}".encode("utf-8")).hexdigest()


def emitir_token(payload: dict, segredo: str, expira_segundos: int = 8 * 60 * 60) -> str:
    cabecalho = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    agora = int(time.time())
    corpo = _b64url(
        json.dumps({**payload, "iat": agora, "exp": agora + expira_segundos}, separators=(",", ":")).encode()
    )
    assinatura = _b64url(hmac.new(segredo.encode(), f"{cabecalho}.{corpo}".encode(), hashlib.sha256).digest())
    return f"{cabecalho}.{corpo}.{assinatura}"


def verificar_token(token: str, segredo: str) -> dict | None:
    try:
        cabecalho, corpo, assinatura = token.split(".")
        esperada = _b64url(
            hmac.new(segredo.encode(), f"{cabecalho}.{corpo}".encode(), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(assinatura, esperada):
            return None
        preenchimento = "=" * (-len(corpo) % 4)
        payload = json.loads(base64.urlsafe_b64decode(corpo + preenchimento))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None
