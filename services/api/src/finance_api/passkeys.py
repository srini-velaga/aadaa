"""Signing in with a passkey, and which passkeys may do that. See ADR 0036."""

import binascii
import logging
from base64 import urlsafe_b64decode
from collections.abc import Mapping
from datetime import datetime
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from fastapi import APIRouter, Depends, HTTPException, Response
from fido2 import cbor
from fido2.cose import CoseKey
from fido2.webauthn import AuthenticatorData, CollectedClientData
from financial_core.privacy import Action
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from service_runtime.logs import describe
from sqlalchemy.exc import SQLAlchemyError

from database.passkeys import (
    allow_passkey,
    allowed_passkeys,
    open_session,
    public_key,
    refuse_passkey,
)
from database.private import InactiveSession, private_engine, unproven_transaction

from .accounts import NOT_FOUND, Access
from .auth import Claims, Verified, unauthorized
from .privacy import CONFIRMED, require_new_code
from .transactions import SIGN_IN

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})


def _decode(text: str) -> bytes:
    try:
        return urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except binascii.Error as error:
        raise ValueError("Not base64url") from error


def _is_base64url(text: str) -> str:
    _decode(text)
    return text


# As the browser gives them. The longest real one is a signature of an RSA key.
Encoded = Annotated[
    str,
    Field(min_length=1, max_length=4096, pattern=r"^[A-Za-z0-9_-]+$"),
    AfterValidator(_is_base64url),
]


class PasskeyProof(BaseModel):
    """What the device signed for this sign-in. Supabase has checked the same answer."""

    model_config = ConfigDict(extra="forbid")
    credential_id: Encoded
    authenticator_data: Encoded
    client_data: Encoded
    signature: Encoded


class NewPasskey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passkey_id: UUID = Field(description="Supabase's ID of the new passkey.")
    confirmation_id: UUID = Field(description="From POST /v1/me/confirmations.")


class AllowedPasskey(BaseModel):
    id: UUID
    added_at: datetime


def _began_with_passkey(claims: Verified) -> Claims:
    if not claims.by_passkey:
        raise unauthorized()
    return claims


def _signed_data(proof: PasskeyProof) -> bytes:
    """What the device signed. It holds the challenge, so no two are the same."""
    page = sha256(_decode(proof.client_data)).digest()
    return _decode(proof.authenticator_data) + page


def _is_proven(proof: PasskeyProof, key: bytes) -> bool:
    """Whether this passkey signed it, after a look, a fingerprint or the PIN.

    The browser binds a passkey to our address, so its signature is always for us. The
    challenge was Supabase's and is gone by now. Each proof counts once instead.
    """
    try:
        device = AuthenticatorData(_decode(proof.authenticator_data))
        page = CollectedClientData(_decode(proof.client_data))
        if (
            page.type != CollectedClientData.TYPE.GET
            or page.cross_origin
            or not device.is_user_present()
            or not device.is_user_verified()
        ):
            return False
        stored = cbor.decode(key)
        if not isinstance(stored, Mapping):
            raise TypeError("Not a key")
        CoseKey.parse(stored).verify(_signed_data(proof), _decode(proof.signature))
    except InvalidSignature:
        return False
    except Exception as error:
        # Made-up bytes can fail in many ways while they are read.
        logger.info("A passkey proof could not be read: %s", describe(error))
        return False
    return True


@router.post(
    "/auth/passkey", status_code=204, response_class=Response, responses=SIGN_IN
)
def prove(
    body: PasskeyProof, claims: Annotated[Claims, Depends(_began_with_passkey)]
) -> None:
    """Open the data for a session that began with a passkey.

    Supabase doesn't insist on the look, the fingerprint or the PIN, and it accepts a
    passkey that someone with a stolen session added. So we check both ourselves.
    """
    try:
        with unproven_transaction(
            private_engine(), claims.issuer, claims.subject, claims.session
        ) as (conn, owner):
            known = public_key(conn, owner, _decode(body.credential_id))
            if known is None or not _is_proven(body, known[1]):
                raise unauthorized()
            # Not of the signature. Anyone can turn a signature of an elliptic curve
            # key into a second one that is right too.
            proof = sha256(_signed_data(body)).digest()
            if not open_session(conn, owner, claims.session, known[0], proof):
                raise unauthorized()
    except InactiveSession:
        raise unauthorized() from None
    except (SQLAlchemyError, PermissionError, KeyError, ValueError) as error:
        logger.error("Private data unavailable: %s", describe(error))
        raise HTTPException(503, "Private data unavailable") from None


@router.get("/me/passkeys", responses=SIGN_IN)
def list_passkeys(access: Access) -> list[AllowedPasskey]:
    """The passkeys that can open the data. Supabase has their names."""
    conn, owner = access
    return [
        AllowedPasskey(id=row.id, added_at=row.added_at)
        for row in allowed_passkeys(conn, owner)
    ]


@router.post(
    "/me/passkeys",
    status_code=204,
    response_class=Response,
    responses=CONFIRMED | NOT_FOUND,
)
def add_passkey(body: NewPasskey, access: Access, claims: Verified) -> None:
    """Let a passkey open the data from now on. It needs a new authenticator code."""
    conn, owner = access
    require_new_code(conn, owner, claims, body.confirmation_id, Action.ADD_PASSKEY)
    if not allow_passkey(conn, owner, body.passkey_id):
        raise HTTPException(404, "Passkey not found")


@router.delete(
    "/me/passkeys/{passkey_id}",
    status_code=204,
    response_class=Response,
    responses=SIGN_IN | NOT_FOUND,
)
def remove_passkey(passkey_id: UUID, access: Access) -> None:
    """End what this passkey opened, at once. It can't open anything again."""
    conn, owner = access
    if not refuse_passkey(conn, owner, passkey_id):
        raise HTTPException(404, "Passkey not found")
