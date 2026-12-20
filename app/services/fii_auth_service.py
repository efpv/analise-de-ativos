"""Autenticação de usuário único para a página de operações de FIIs."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from google.api_core.exceptions import AlreadyExists

SESSION_MAX_AGE_SECONDS = 12 * 60 * 60
_USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{3,40}$")
_PASSWORD_MIN_LENGTH = 12
_PASSWORD_MAX_LENGTH = 128
_SCRYPT_N = 1 << 14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAX_MEMORY = 64 * 1024 * 1024


class FiiAuthAlreadyInitializedError(RuntimeError):
    """A conta única já foi cadastrada."""


class FiiInvalidCredentialsError(RuntimeError):
    """Usuário ou senha inválidos."""


class FiiAuthRepository(Protocol):
    def get_auth_account(self) -> dict[str, Any] | None: ...

    def create_auth_account(self, account: dict[str, Any]) -> None: ...


class FiiAuthService:
    """Armazena uma conta única no Firestore e emite sessões assinadas."""

    def __init__(
        self,
        *,
        repository_factory: Callable[[], FiiAuthRepository],
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository_factory = repository_factory
        self._now = now_fn or (lambda: datetime.now(timezone.utc))

    def _repository(self) -> FiiAuthRepository:
        return self._repository_factory()

    def has_account(self) -> bool:
        return self._repository().get_auth_account() is not None

    @staticmethod
    def _validate_username(username: str) -> str:
        normalized = username.strip().lower()
        if not _USERNAME_PATTERN.fullmatch(normalized):
            raise ValueError("Usuário deve ter 3 a 40 caracteres: letras, números, ponto, hífen ou sublinhado.")
        return normalized

    @staticmethod
    def _password_hash(password: str, salt: bytes) -> bytes:
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=32,
            maxmem=_SCRYPT_MAX_MEMORY,
        )

    @classmethod
    def _validate_password(cls, password: str) -> None:
        if not _PASSWORD_MIN_LENGTH <= len(password) <= _PASSWORD_MAX_LENGTH:
            raise ValueError("A senha deve ter entre 12 e 128 caracteres.")

    def create_account(self, username: str, password: str) -> str:
        normalized = self._validate_username(username)
        self._validate_password(password)
        salt = secrets.token_bytes(16)
        session_key = secrets.token_bytes(32)
        account = {
            "username": normalized,
            "password_salt": salt.hex(),
            "password_hash": self._password_hash(password, salt).hex(),
            "session_key": session_key.hex(),
            "created_at": self._now().isoformat(),
        }
        try:
            self._repository().create_auth_account(account)
        except AlreadyExists as exc:
            raise FiiAuthAlreadyInitializedError from exc
        return self._issue_session(account)

    def login(self, username: str, password: str) -> str:
        account = self._repository().get_auth_account()
        if account is None:
            raise FiiInvalidCredentialsError

        try:
            normalized = self._validate_username(username)
            salt = bytes.fromhex(str(account["password_salt"]))
            expected_hash = bytes.fromhex(str(account["password_hash"]))
        except (ValueError, KeyError, TypeError):
            raise FiiInvalidCredentialsError from None

        supplied_hash = self._password_hash(password, salt)
        if normalized != account.get("username") or not hmac.compare_digest(
            supplied_hash, expected_hash
        ):
            raise FiiInvalidCredentialsError
        return self._issue_session(account)

    @staticmethod
    def _encode(payload: bytes) -> str:
        return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")

    @staticmethod
    def _decode(value: str) -> bytes:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

    def _issue_session(self, account: dict[str, Any]) -> str:
        expires_at = int(self._now().timestamp()) + SESSION_MAX_AGE_SECONDS
        payload = json.dumps(
            {"sub": account["username"], "exp": expires_at},
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        key = bytes.fromhex(str(account["session_key"]))
        signature = hmac.new(key, payload, hashlib.sha256).digest()
        return f"{self._encode(payload)}.{self._encode(signature)}"

    def verify_session(self, session: str | None) -> str | None:
        if not session:
            return None
        try:
            payload_part, signature_part = session.split(".", 1)
            payload = self._decode(payload_part)
            signature = self._decode(signature_part)
            data = json.loads(payload)
            username = str(data["sub"])
            expires_at = int(data["exp"])
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return None

        account = self._repository().get_auth_account()
        if account is None or account.get("username") != username:
            return None
        try:
            key = bytes.fromhex(str(account["session_key"]))
            expected_signature = hmac.new(key, payload, hashlib.sha256).digest()
            if not hmac.compare_digest(signature, expected_signature):
                return None
            if expires_at <= int(self._now().timestamp()):
                return None
        except (ValueError, KeyError, TypeError):
            return None
        return username
