"""Requests do login simples da área de operações de FIIs."""

from pydantic import BaseModel, Field, SecretStr


class FiiAuthLoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: SecretStr = Field(min_length=12, max_length=128)


class FiiAuthSetupRequest(FiiAuthLoginRequest):
    password_confirmation: SecretStr
