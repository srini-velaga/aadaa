"""Give an invited person their own accounts. See docs/private-environment.md."""

import os
import sys
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy import Connection, text

from database.connection import maintenance_url
from database.models import Identity, Owner


def hosted_issuer() -> str:
    """The sign-in server of the Supabase project that POSTGRES_USER names."""
    _, _, project = os.environ["POSTGRES_USER"].partition(".")
    if not project:
        raise ValueError("Use the settings of a hosted private environment")
    return f"https://{project}.supabase.co/auth/v1"


def authenticators(conn: Connection, subject: UUID) -> list[str]:
    """List them for a confirmed user who can finish a sign-in, or refuse."""
    rows = conn.execute(
        text("""
            SELECT f.friendly_name, f.factor_type::text AS kind,
                f.status::text AS status, f.created_at
            FROM auth.users u JOIN auth.mfa_factors f ON f.user_id = u.id
            WHERE u.id = :id AND u.email_confirmed_at IS NOT NULL
            ORDER BY f.created_at
        """),
        {"id": subject},
    ).all()
    if not any(row.status == "verified" for row in rows):
        raise ValueError("This user has no confirmed email and authenticator yet")
    return [f"{r.friendly_name} ({r.kind}, {r.status}, {r.created_at})" for r in rows]


def give_access(conn: Connection, issuer: str, subject: UUID) -> UUID:
    owner = uuid4()
    conn.execute(sa.insert(Owner).values(id=owner))
    conn.execute(
        sa.insert(Identity).values(issuer=issuer, subject=subject, owner_id=owner)
    )
    return owner


def invite(subject: UUID) -> None:
    engine = sa.create_engine(maintenance_url(), hide_parameters=True)
    with engine.begin() as conn:
        print("Authenticators of this user:")
        for line in authenticators(conn, subject):
            print(f"  {line}")
        if input("Did they just add all of these? Type yes: ") != "yes":
            sys.exit("They do NOT have access. Run this again and type yes.")
        give_access(conn, hosted_issuer(), subject)
    print("They can use the app now.")


if __name__ == "__main__":
    try:
        invite(UUID(sys.argv[1]))
    except IndexError:
        sys.exit("Set USER_ID to an ID from Authentication → Users")
    except ValueError as error:
        sys.exit(str(error))
    except sa.exc.IntegrityError:
        sys.exit("This user already has access.")
