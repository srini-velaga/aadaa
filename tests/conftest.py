import json
import time
from collections.abc import Callable
from uuid import UUID

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec


@pytest.fixture
def token(monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    issuer = "https://synthetic.supabase.co/auth/v1"
    key = ec.generate_private_key(ec.SECP256R1())
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    monkeypatch.setenv(
        "SUPABASE_PUBLIC_JWK", json.dumps(public | {"kid": "test", "alg": "ES256"})
    )
    monkeypatch.setenv("SUPABASE_ISSUER", issuer)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "synthetic")

    def issue(user: int = 1, **overrides: object) -> str:
        now = int(time.time())
        claims = dict(
            iss=issuer,
            aud="authenticated",
            sub=str(UUID(int=user)),
            session_id=str(UUID(int=100 + user)),
            iat=now,
            exp=now + 300,
            role="authenticated",
            aal="aal2",
            amr=[{"method": "otp", "timestamp": now}],
            is_anonymous=False,
        )
        return jwt.encode(
            claims | overrides, key, algorithm="ES256", headers={"kid": "test"}
        )

    return issue
