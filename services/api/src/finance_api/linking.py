"""Link a bank, and repair or restart its connection. See ADR 0021.

The bank's token never leaves the server. The browser gets a link token, which opens
one sign-in, and hands back a public token, which is exchanged here once.
"""

import logging
from collections.abc import Collection, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import cache
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from financial_core.accounts import AccountType
from financial_core.activity import Activity
from financial_core.connections import INVESTMENTS, ConnectionState
from financial_core.jobs import JobCause
from providers.contracts import (
    Capability,
    ConnectionClosed,
    Link,
    LinkRejected,
    LinkUnusable,
    Provider,
    ProviderAccount,
    ProviderAccountType,
    ProviderError,
    ReauthRequired,
    Secret,
)
from providers.plaid_http import plaid_from_env
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from service_runtime.logs import describe
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from database.activity import record_activity
from database.connection import owner_transaction
from database.credentials import (
    KeyUnavailable,
    TokenKeys,
    Unreadable,
    load_credential,
    store_credential,
)
from database.jobs import add_job
from database.kms import keys_from_env
from database.ledger import lock_ledger
from database.linking import (
    SourceAccount,
    answered_copies,
    ask_for_change,
    claim_consent,
    count_bank_links,
    end_consent,
    find_duplicate,
    link_new_accounts,
    load_consent,
    possible_copies,
    record_consent,
    release_consent,
    settle_possible_copy,
    sign_ins_left,
    use_consent,
)
from database.private import private_engine
from database.refresh import (
    ask_for_sign_in,
    await_holdings,
    end_connection,
    resume_connection,
)
from database.sync import add_connection, find_connection

from .accounts import NOT_FOUND, _storable, _text
from .auth import Claims, MfaClaims, private_transaction
from .connections import BankConnection, load_connections
from .transactions import SIGN_IN

logger = logging.getLogger(__name__)
# The webhook receiver looks connections up by this name.
PROVIDER = "plaid"


@dataclass(frozen=True)
class Bank:
    provider: Provider
    keys: TokenKeys


@cache
def _bank() -> Bank:
    return Bank(plaid_from_env(), keys_from_env())


def configured_bank() -> Bank:
    try:
        return _bank()
    except KeyError, ValueError:
        raise HTTPException(503, "Linking a bank is not set up") from None


Configured = Annotated[Bank, Depends(configured_bank)]

router = APIRouter(
    prefix="/v1/connections",
    responses={
        **SIGN_IN,
        503: {"description": "Not set up, or the bank service is unavailable"},
    },
)
ENDED: dict[int | str, dict[str, Any]] = {
    409: {"description": "Not possible for this connection as it is now"}
}


class ConsentTerms(BaseModel):
    """Show every line of the summary before the owner agrees."""

    version: str
    scopes: list[str]
    summary: list[str]


# A stored consent names its version. Never change the terms without a new one, and
# keep the old text in ADR 0021, or 0025 for investments.
TERMS = ConsentTerms(
    version="2026-12-25",
    scopes=["accounts", "balances", "transactions"],
    summary=[
        "aadaa uses Plaid to connect to your bank. You sign in with Plaid or your "
        "bank, and aadaa never sees your password.",
        "aadaa reads the names, types and last digits of the accounts you choose, "
        "their balances and credit limits, and up to two years of transactions, with "
        "the dates, merchant and category of each. It also reads when your bank's "
        "permission runs out, if it does.",
        "It stores all of this, including details that it does not show yet, such as "
        "your credit limits.",
        "It keeps reading new balances and transactions until you disconnect.",
        "aadaa can only read. It cannot move money or change anything at your bank.",
    ],
)

# Agreed to apart from the terms above, for a bank that is already linked.
INVESTMENT_TERMS = ConsentTerms(
    version="2026-12-25-investments",
    scopes=[INVESTMENTS],
    summary=[
        "aadaa reads what your investment accounts at this institution hold: the name, "
        "type, sector, quantity, price and value of each investment, what you paid for "
        "it, your cash there, and what you have borrowed there to invest.",
        "It stores all of this, including details that it does not show yet, such as "
        "what you paid.",
        "Plaid or the institution may ask you to approve this. Your accounts stay "
        "linked as they are.",
        "It keeps reading new holdings until you disconnect.",
        "aadaa can only read. It cannot trade, move money or change anything there.",
    ],
)


class NewLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent_version: str = Field(
        description="The version of the terms that the owner just agreed to."
    )


class LinkToken(BaseModel):
    link_token: str = Field(
        description=(
            "Opens Plaid Link once. Keep it in memory only, never in browser storage."
        )
    )


class StartedLink(LinkToken):
    consent_id: UUID


ReportedText = Annotated[str, _text(255), AfterValidator(_storable)]


class ReportedAccount(BaseModel):
    name: ReportedText | None
    mask: ReportedText | None


class FinishedLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent_id: UUID
    public_token: ReportedText = Field(description="From Link's onSuccess.")
    institution_id: ReportedText = Field(
        description="From the metadata of Link's onSuccess."
    )
    accounts: list[ReportedAccount] = Field(
        min_length=1,
        max_length=200,
        description="From the same metadata, to recognize a bank that is linked.",
    )
    link_duplicate: bool = Field(
        False,
        description="True once the owner has seen the warning and still wants both.",
    )


class FinishedSharing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent_id: UUID


class LinkRefused(BaseModel):
    detail: str
    connection_id: UUID | None = Field(
        None,
        description=(
            "The existing connection, if the bank seems to be linked already. Offer to "
            "reconnect it if it is broken, or to go on with link_duplicate."
        ),
    )
    start_again: bool = Field(
        False,
        description="True if this sign-in is used up, so going on needs a new one.",
    )
    limit_reached: bool = Field(
        False,
        description="True if the owner has used every bank link that they have.",
    )


NO_ACCESS = (ConnectionState.DISCONNECTING, ConnectionState.DISCONNECTED)


class _Refused(Exception):
    def __init__(self, detail: str, **more: Any) -> None:
        self.answer = LinkRefused(detail=detail, **more)


@contextmanager
def _explained() -> Iterator[None]:
    """Turn the provider's failures into answers."""
    try:
        yield
    except LinkRejected:
        raise HTTPException(422, "The bank sign-in expired. Start again") from None
    except ReauthRequired:
        raise HTTPException(409, "The bank still needs a new sign-in") from None
    except ConnectionClosed:
        raise HTTPException(409, "Access ended. Link the bank as new") from None
    except KeyUnavailable as error:
        logger.error("The bank token key could not be used: %s", error)
        raise HTTPException(503, "The bank service is unavailable") from None
    except ProviderError as error:
        logger.error("The bank service is unavailable: %s", describe(error))
        raise HTTPException(503, "The bank service is unavailable") from None


@router.get("/consent")
def consent_terms(claims: MfaClaims) -> ConsentTerms:
    """Read what the owner has to agree to before linking a bank."""
    return TERMS


@router.get("/consent/investments")
def investment_terms(claims: MfaClaims) -> ConsentTerms:
    """Read what the owner has to agree to before sharing a bank's investments."""
    return INVESTMENT_TERMS


@router.post(
    "/link-token",
    status_code=201,
    responses={
        409: {
            "model": LinkRefused,
            "description": "No bank link or no sign-in is left",
        },
        422: {"description": "Not the current terms"},
    },
    response_model=StartedLink,
)
def start_link(
    body: NewLink, claims: MfaClaims, bank: Configured
) -> StartedLink | Response:
    """Store the owner's consent and start a bank sign-in."""
    try:
        with private_transaction(claims) as (conn, owner):
            _refuse_over_limit(conn, owner)
            _refuse_without_sign_ins(conn, owner)
    except _Refused as refusal:
        return _answer(refusal)
    owner, consent_id = _agree(claims, body, TERMS, Activity.BANK_LINK_STARTED)
    with _explained():
        token = bank.provider.start_link(owner)
    return StartedLink(consent_id=consent_id, link_token=token.reveal())


@router.post(
    "",
    status_code=201,
    responses={
        **NOT_FOUND,
        409: {"model": LinkRefused, "description": "The bank was not linked"},
        422: {
            "description": "Invalid request, other terms, or the bank sign-in expired"
        },
    },
    response_model=BankConnection,
)
def finish_link(
    body: FinishedLink, claims: MfaClaims, bank: Configured
) -> BankConnection | Response:
    """Store a finished bank sign-in and queue its first update.

    Sending the same consent again returns the same connection.
    """
    try:
        return _finish(body, claims, bank)
    except _Refused as refusal:
        return _answer(refusal)


def _answer(refusal: _Refused) -> Response:
    return JSONResponse(refusal.answer.model_dump(mode="json"), 409)


def _finish(body: FinishedLink, claims: Claims, bank: Bank) -> BankConnection:
    # No transaction is open while Plaid answers, which can take a minute.
    with private_transaction(claims) as (conn, owner):
        # Sign-ins that begin together take turns, so that each one sees the others.
        lock_ledger(conn, owner)
        consent = load_consent(conn, owner, body.consent_id)
        if consent is None:
            raise HTTPException(404, "Consent not found")
        if consent.connection_id is not None:
            return _connection(conn, owner, consent.connection_id)
        if consent.version != TERMS.version:
            raise HTTPException(422, "Agree to the current terms first")
        if consent.used_up:
            raise _Refused("This sign-in is used up. Start again", start_again=True)
        if consent.claimed_at is not None:
            raise _Refused("This bank is still being linked. Try again in a minute")
        _refuse_without_sign_ins(conn, owner)
        claim = claim_consent(conn, owner, body.consent_id)
        if not body.link_duplicate:
            reported = [(a.name, a.mask and a.mask[-4:]) for a in body.accounts]
            _refuse_duplicate(conn, owner, body.institution_id, reported)
    settle = release_consent
    try:
        with _explained():
            try:
                # A key that can't be used now must not cost them a sign-in.
                bank.keys.seal("check", owner, uuid4())
                link = bank.provider.complete_link(Secret(body.public_token))
                settle = end_consent
                return _store(body, claims, owner, bank, link)
            except LinkUnusable:
                settle = end_consent
                _log_not_kept(owner)
                raise _Refused(
                    "The bank could not finish this sign-in. Start again later",
                    start_again=True,
                ) from None
            except ReauthRequired, ConnectionClosed:
                raise _Refused(
                    "The bank asked for another sign-in. Start again", start_again=True
                ) from None
    except BaseException:
        # Also after they signed out, or the sign-in would not count.
        with (
            suppress(SQLAlchemyError),
            owner_transaction(private_engine(), owner) as conn,
        ):
            settle(conn, owner, body.consent_id, claim)
        raise


def _store(
    body: FinishedLink, claims: Claims, owner: UUID, bank: Bank, link: Link
) -> BankConnection:
    """Save the new connection with its first job, or end the access again."""
    source_id = link.connection.id
    institution = link.connection.institution_id
    try:
        accounts = bank.provider.fetch_accounts(link.credential)
        with private_transaction(claims) as (conn, _):
            # Sign-ins that finish together take turns, so the second sees the first.
            lock_ledger(conn, owner)
            connection_id = find_connection(conn, owner, PROVIDER, source_id)
            if connection_id is None:
                # Only here, because a sign-in that is not exchanged cannot be removed
                # at Plaid. The start refused already, unless another one was faster.
                _refuse_over_limit(conn, owner, used_up=True)
                if not body.link_duplicate:
                    # The page may have reported other accounts than Plaid does.
                    actual = [(a.name, a.mask) for a in accounts]
                    _refuse_duplicate(conn, owner, institution, actual, used_up=True)
                connection_id = add_connection(
                    conn,
                    owner,
                    PROVIDER,
                    source_id,
                    institution,
                    link.connection.institution_name,
                )
                token = link.credential.reveal()
                store_credential(conn, bank.keys, owner, connection_id, token)
                link_new_accounts(
                    conn, owner, connection_id, [_source(a) for a in accounts]
                )
                add_job(conn, owner, connection_id, JobCause.OWNER)
                record_activity(conn, owner, Activity.BANK_LINKED, connection_id)
            if not use_consent(conn, owner, body.consent_id, connection_id):
                raise _Refused("This sign-in was finished already", start_again=True)
            result = _connection(conn, owner, connection_id)
            if result.state in NO_ACCESS:
                # Another request stored it, and the owner disconnected it since.
                raise _Refused(
                    "This bank was disconnected. Start again", start_again=True
                )
        return result
    except BaseException:
        _remove_unless_stored(owner, bank, link)
        raise


@router.post("/{connection_id}/link-token", responses=NOT_FOUND | ENDED)
def start_repair(connection_id: UUID, claims: MfaClaims, bank: Configured) -> LinkToken:
    """Open the bank's sign-in again for a connection that is already linked.

    Try resume first, and call this if it answers 409: the owner may have finished an
    earlier repair. Call resume again when Link reports success.
    """
    owner, credential = _credential(claims, bank, connection_id)
    with _explained(), _noting_the_end(claims, connection_id):
        token = bank.provider.start_link(owner, credential)
    return LinkToken(link_token=token.reveal())


@router.post("/{connection_id}/resume", responses=NOT_FOUND | ENDED)
def resume(connection_id: UUID, claims: MfaClaims, bank: Configured) -> BankConnection:
    """Update a repaired or paused connection again, if the bank lets us in.

    Accounts keep their IDs. An account that the owner shared since is added, unless it
    may be one that is already here. Then it is in possible_copies.
    """
    return _resume(claims, bank, connection_id)


@router.post(
    "/{connection_id}/investments/link-token",
    status_code=201,
    responses=NOT_FOUND | ENDED | {422: {"description": "Not the current terms"}},
)
def start_sharing_investments(
    connection_id: UUID, body: NewLink, claims: MfaClaims, bank: Configured
) -> StartedLink:
    """Store the owner's consent and ask the bank to share investments as well.

    The connection and its accounts stay as they are. Once Link reports success, send
    the consent to the investments endpoint of this connection.
    """
    _, credential = _credential(claims, bank, connection_id)
    started = Activity.INVESTMENTS_STARTED
    owner, consent_id = _agree(claims, body, INVESTMENT_TERMS, started)
    with _explained(), _noting_the_end(claims, connection_id):
        token = bank.provider.start_link(owner, credential, Capability.POSITIONS)
    return StartedLink(consent_id=consent_id, link_token=token.reveal())


@router.post(
    "/{connection_id}/investments",
    responses=NOT_FOUND | ENDED | {422: {"description": "Not the current terms"}},
)
def share_investments(
    connection_id: UUID, body: FinishedSharing, claims: MfaClaims, bank: Configured
) -> BankConnection:
    """Start reading holdings after the owner approved it in Link.

    Sending the same consent again changes nothing. If holdings then says unsupported,
    the institution shares none or the owner did not approve it there.
    """
    with private_transaction(claims) as (conn, owner):
        connection = _connection(conn, owner, connection_id)
        consent = load_consent(conn, owner, body.consent_id)
        if consent is None:
            raise HTTPException(404, "Consent not found")
        if consent.version != INVESTMENT_TERMS.version:
            raise HTTPException(422, "Agree to the current terms first")
        if consent.connection_id == connection_id:
            return connection
    return _resume(claims, bank, connection_id, body.consent_id)


def _agree(
    claims: Claims, body: NewLink, terms: ConsentTerms, started: Activity
) -> tuple[UUID, UUID]:
    """Store a consent. Return the owner and its ID."""
    if body.consent_version != terms.version:
        raise HTTPException(422, "Agree to the current terms first")
    with private_transaction(claims) as (conn, owner):
        consent_id = record_consent(conn, owner, PROVIDER, terms.version, terms.scopes)
        record_activity(conn, owner, started, consent_id)
        return owner, consent_id


def _resume(
    claims: Claims, bank: Bank, connection_id: UUID, consent_id: UUID | None = None
) -> BankConnection:
    """Start updates again, under one more consent if there is one."""
    _, credential = _credential(claims, bank, connection_id)
    with _explained(), _noting_the_end(claims, connection_id):
        # Fails while the bank still asks for a sign-in, whatever the page says.
        accounts = bank.provider.fetch_accounts(credential)
    with private_transaction(claims) as (conn, owner):
        # A sync locks the ledger before the connection, and a sweep the job. Another
        # order could deadlock.
        lock_ledger(conn, owner)
        add_job(conn, owner, connection_id, JobCause.OWNER)
        if not resume_connection(conn, owner, connection_id):
            raise HTTPException(409, "Access ended. Link the bank as new")
        if consent_id:
            if not use_consent(conn, owner, consent_id, connection_id):
                raise HTTPException(409, "This consent was used for another bank")
            await_holdings(conn, owner, connection_id)
            shared = Activity.INVESTMENTS_SHARED
            record_activity(conn, owner, shared, connection_id, once_for=consent_id)
        sources = [_source(account) for account in accounts]
        if link_new_accounts(conn, owner, connection_id, sources):
            record_activity(conn, owner, Activity.BANK_ACCOUNTS_ADDED, connection_id)
        return _connection(conn, owner, connection_id)


class CopyAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    same_as: UUID | None = Field(
        description=(
            "The account from may_be that this is. One of the bank goes on with its "
            "history. One that the owner typed in is archived, and the bank's account "
            "is added and counts from the day of its first balance. Null if it is "
            "another account, which is then added."
        )
    )


@router.post(
    "/{connection_id}/possible-copies/{copy_id}",
    responses={
        **NOT_FOUND,
        422: {"description": "Invalid request, or not one of the accounts it may be"},
    },
)
def answer_possible_copy(
    connection_id: UUID, copy_id: UUID, body: CopyAnswer, claims: MfaClaims
) -> BankConnection:
    """Say whether an account is one that is already here, and update the connection.

    A question that was answered or settled is not found. PUT changes an answer.
    """
    with private_transaction(claims) as (conn, owner):
        lock_ledger(conn, owner)
        for copy in possible_copies(conn, owner):
            if (copy.connection_id, copy.id) == (connection_id, copy_id):
                break
        else:
            raise HTTPException(404, "Question not found")
        if body.same_as is not None and body.same_as not in copy.may_be:
            raise HTTPException(422, "Choose one of the accounts it may be")
        add_job(conn, owner, connection_id, JobCause.OWNER)
        record_activity(conn, owner, Activity.COPY_ANSWERED, copy_id)
        settle_possible_copy(conn, owner, copy, body.same_as)
        return _connection(conn, owner, connection_id)


@router.put(
    "/{connection_id}/possible-copies/{copy_id}",
    responses={
        **NOT_FOUND,
        422: {"description": "Invalid request, or not one of the accounts it may be"},
    },
)
def change_answer(
    connection_id: UUID, copy_id: UUID, body: CopyAnswer, claims: MfaClaims
) -> BankConnection:
    """Change an answer from answered_copies. A background update carries it out.

    Until then the totals follow the answer before. Between a typed-in account and
    another account, it holds at once. An answer that can no longer change is not found.
    """
    with private_transaction(claims) as (conn, owner):
        lock_ledger(conn, owner)
        for copy in answered_copies(conn, owner):
            if (copy.connection_id, copy.id) == (connection_id, copy_id):
                break
        else:
            raise HTTPException(404, "Answer not found")
        if body.same_as is not None and body.same_as not in copy.may_be:
            raise HTTPException(422, "Choose one of the accounts it may be")
        add_job(conn, owner, connection_id, JobCause.OWNER)
        ask_for_change(conn, owner, copy, body.same_as)
        return _connection(conn, owner, connection_id)


def _connection(conn: Connection, owner: UUID, connection_id: UUID) -> BankConnection:
    for connection in load_connections(conn, owner):
        if connection.id == connection_id:
            return connection
    raise HTTPException(404, "Connection not found")


def _credential(claims: Claims, bank: Bank, connection_id: UUID) -> tuple[UUID, Secret]:
    """Return the owner and the token of a connection that can still be repaired."""
    with private_transaction(claims) as (conn, owner):
        connection = _connection(conn, owner, connection_id)
        if connection.state in NO_ACCESS:
            raise HTTPException(409, "Access ended. Link the bank as new")
        try:
            token = load_credential(conn, bank.keys, owner, connection_id)
        except KeyUnavailable as error:
            logger.error("The bank token key could not be used: %s", error)
            raise HTTPException(503, "The bank service is unavailable") from None
        except Unreadable:
            logger.error("The token of connection %s cannot be opened", connection_id)
            raise HTTPException(503, "The bank service is unavailable") from None
        return owner, Secret(token)


@contextmanager
def _noting_the_end(claims: Claims, connection_id: UUID) -> Iterator[None]:
    """Store that access has ended, so that the owner is offered what can still help."""
    try:
        yield
    except ConnectionClosed:
        with private_transaction(claims) as (conn, owner):
            end_connection(conn, owner, connection_id)
        raise
    except ReauthRequired:
        with private_transaction(claims) as (conn, owner):
            ask_for_sign_in(conn, owner, connection_id)
        raise


def _refuse_over_limit(conn: Connection, owner: UUID, used_up: bool = False) -> None:
    used, limit = count_bank_links(conn, owner)
    if used >= limit:
        raise _Refused(
            "Every free bank link is used", limit_reached=True, start_again=used_up
        )


def _refuse_without_sign_ins(conn: Connection, owner: UUID) -> None:
    if not sign_ins_left(conn, owner):
        raise _Refused("Too many bank sign-ins ended without a link", start_again=True)


def _refuse_duplicate(
    conn: Connection,
    owner: UUID,
    institution_id: str,
    accounts: Collection[tuple[str | None, str | None]],
    used_up: bool = False,
) -> None:
    found = find_duplicate(conn, owner, institution_id, accounts)
    if found is not None:
        raise _Refused(
            f"{found.institution_name or 'This bank'} seems to be linked already. "
            "Linking it again would count the same accounts twice.",
            connection_id=found.id,
            start_again=used_up,
        )


def _source(account: ProviderAccount) -> SourceAccount:
    known = account.kind != ProviderAccountType.UNKNOWN
    return SourceAccount(
        source_id=account.id,
        name=account.name,
        mask=account.mask,
        kind=AccountType(account.kind.value) if known else None,
        currency=account.currency,
    )


def _log_not_kept(owner: UUID) -> None:
    """Plaid may count such a link for this month, ADR 0033."""
    with (
        # The access has to end, also if this can't be stored.
        suppress(SQLAlchemyError),
        owner_transaction(private_engine(), owner) as conn,
    ):
        record_activity(conn, owner, Activity.BANK_LINK_NOT_KEPT)


def _remove_unless_stored(owner: UUID, bank: Bank, link: Link) -> None:
    """End the access of a sign-in that failed, so that none is left unknown.

    A commit can fail after it worked, and another request may have stored the same
    Item. Removing it then would break a connection that the owner has.
    """
    source_id = link.connection.id
    try:
        # The owner was verified when the request began, and may have signed out since.
        with owner_transaction(private_engine(), owner) as conn:
            # A save that is still committing holds this lock.
            lock_ledger(conn, owner)
            if find_connection(conn, owner, PROVIDER, source_id) is not None:
                return
        _log_not_kept(owner)
        bank.provider.disconnect(link.credential)
    except SQLAlchemyError, ProviderError:
        logger.error("Plaid Item %s was linked but may not be stored", source_id)
