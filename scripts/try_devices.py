"""Link pretend banks by hand as a test user, on a computer and on phones.

Makes a test user, shows the codes to sign in with, and then has the hosted worker end
the access at the banks and delete everything. The site's own emails go to Resend's test
address, which nobody reads. Real accounts are never read or changed. See
docs/bank-updates.md.
"""

import os
import sys
import time
from collections.abc import Callable
from secrets import token_hex
from typing import Any
from uuid import UUID

import httpx
import sqlalchemy as sa
from sqlalchemy import Engine, func, select
from sqlalchemy.pool import NullPool

from database.connection import maintenance_url
from database.invite import give_access, hosted_issuer
from database.models import ConnectionCredential, Owner, ProviderConnection
from database.privacy import request_erasure
from scripts.check_bank_updates import (
    LIMIT,
    TEST_USER,
    clean_up,
    delete_leftovers,
    stop_cleanly,
    undisturbed,
)
from scripts.check_private import Environment, Person, check, one_time_code

# How long an authenticator shows a code, and what a person needs to type it.
SHOWN, TYPING = 30, 15
# How long the database may be out of reach, for example after the computer slept.
OUTAGE = 300
INSTRUCTIONS = """
  Use a private window, or sign out of your own account first. Sign in on each device
  as {}
  Wait a minute before each time that you ask the site for a code, also now. When the
  site asks for the code from the email, press Enter here.
  Connect a bank only if Accounts is empty or shows only pretend banks. Otherwise you
  are in your own account.
"""


def show_codes(env: Environment, person: Person) -> None:
    if (left := SHOWN - time.time() % SHOWN) < TYPING:
        time.sleep(left)
    link = {"type": "magiclink", "email": person.email}
    code = env.administer("POST", "generate_link", link)["email_otp"]
    print(f"  Email code:         {code}")
    print(f"  Authenticator code: {one_time_code(person.setup_key)}\n", flush=True)


def check_sandbox(env: Environment, person: Person) -> None:
    """The banks must be pretend ones, because a real one can't be given back."""
    terms = env.private(person, "GET", "connections/consent")
    terms.raise_for_status()
    agreed = {"consent_version": terms.json()["version"]}
    started = env.private(person, "POST", "connections/link-token", agreed)
    started.raise_for_status()
    token = str(started.json()["link_token"])
    check(token.startswith("link-sandbox-"), "The site connects pretend banks only")


def banks(admin: Engine, owner: UUID, pause: float = 5) -> list[sa.Row[Any]]:
    row = ProviderConnection
    query = (
        select(
            row.institution_name,
            row.last_success_at.is_not(None).label("updated"),
            row.withdrawn_at.is_(None).label("kept"),
            row.revoked_at.is_not(None).label("ended"),
            func.coalesce(ConnectionCredential.key_id, "").label("key"),
        )
        .outerjoin(ConnectionCredential, ConnectionCredential.connection_id == row.id)
        .where(row.owner_id == owner)
    )
    ends = time.monotonic() + OUTAGE
    while True:
        try:
            with admin.connect() as conn:
                return list(conn.execute(query))
        except sa.exc.OperationalError:
            # A failure would delete what somebody linked by hand on every device.
            if time.monotonic() > ends:
                raise
            time.sleep(pause)


def all_ended(admin: Engine, owner: UUID, pause: float) -> bool:
    """The next sweep deletes the banks, up to five minutes after the last one ended."""
    left = banks(admin, owner, pause)
    if not left:
        raise AssertionError(
            "The banks are gone, and this did not see whether their access ended. "
            "Look for 'may still be open' in the worker's log"
        )
    return all(bank.ended for bank in left)


def wait(what: str, happened: Callable[[], bool], pause: float) -> None:
    print(f"  Waiting: {what.lower()}", flush=True)
    ends = time.monotonic() + LIMIT.total_seconds()
    while not happened():
        if time.monotonic() > ends:
            raise AssertionError(f"Not after {LIMIT}: {what}")
        time.sleep(pause)
    check(True, what)


def run(
    env: Environment,
    admin: Engine,
    issuer: str,
    ask: Callable[[str], str] = input,
    pause: float = 5,
) -> None:
    delete_leftovers(env, admin)
    email = TEST_USER.format(token_hex(6))
    user = env.administer("POST", "users", {"email": email, "email_confirm": True})
    person = Person(UUID(user["id"]), email)
    finished = False
    try:
        env.first_sign_in(person)
        with admin.begin() as conn:
            owner = person.owner = give_access(conn, issuer, person.id)
            # Each device links a bank, and some try more than once.
            more = sa.update(Owner).where(Owner.id == owner)
            conn.execute(more.values(extra_bank_links=20))
        check_sandbox(env, person)
        print(INSTRUCTIONS.format(email))
        while ask("Enter for codes, or type done: ").strip().lower() != "done":
            try:
                show_codes(env, person)
            except httpx.HTTPError as error:
                # Losing the banks that are linked already would be worse.
                print(f"  No codes: {type(error).__name__}. Press Enter again.")
        linked = [bank for bank in banks(admin, owner, pause) if bank.kept]
        check(bool(linked), f"Banks linked: {len(linked)}")
        check(
            all(bank.key.startswith("projects/") for bank in linked),
            "The key at Google sealed each access",
        )
        wait(
            "The worker has updated every bank",
            lambda: all(b.updated for b in banks(admin, owner, pause) if b.kept),
            pause,
        )
        with admin.begin() as conn:
            request_erasure(conn, owner)
        wait(
            "The worker has ended the access at every bank",
            lambda: all_ended(admin, owner, pause),
            pause,
        )
        wait(
            "The worker has deleted the test user",
            lambda: not banks(admin, owner, pause),
            pause,
        )
        finished = True
    finally:
        if not finished:
            with undisturbed():
                clean_up(env, admin, None, person)


def main() -> None:
    issuer = hosted_issuer()
    env = Environment(
        issuer,
        os.environ["API_BASE_URL"],
        os.environ["SUPABASE_PUBLISHABLE_KEY"],
        os.environ["SUPABASE_SECRET_KEY"],
    )
    stop_cleanly()
    # A connection can end unnoticed while somebody is busy with a phone.
    admin = sa.create_engine(
        maintenance_url(), hide_parameters=True, poolclass=NullPool
    )
    run(env, admin, issuer)
    print("Everything worked, and nothing is left over.")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, ValueError) as failed:
        sys.exit(f"✗ {failed}")
    except EOFError:
        sys.exit("✗ Stopped")
    except sa.exc.SQLAlchemyError as error:
        sys.exit(f"✗ The database could not be used: {type(error).__name__}")
    except httpx.HTTPStatusError as error:
        # The address and status only. A body can hold a code or a token.
        sys.exit(f"✗ {error.request.url.path} answered {error.response.status_code}")
    except (httpx.TransportError, OSError) as error:
        sys.exit(f"✗ A service could not be reached: {type(error).__name__}")
