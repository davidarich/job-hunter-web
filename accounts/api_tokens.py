"""API grants and their OAuth 2.0 tokens (the refresh token grant, RFC 6749).

The API tokens page creates an ApiGrant and gives the program its first refresh
token. The program swaps a refresh token at the token endpoint
(api/routers/oauth.py) for:

- an access token, sent as `Authorization: Bearer at_...` with every API
  request, which expires after ACCESS_TOKEN_LIFETIME, and
- a new refresh token. Each refresh token works once (rotation); one sent a
  second time may have been copied, so the grant is revoked; there's no grace
  period, so two exchanges of one refresh token at the same moment count too.
  A refresh token not exchanged within REFRESH_TOKEN_LIFETIME expires.

Grants made on the API tokens page are for the JSON API; grants made when the
user lets an OAuth client connect (accounts/oauth.py) are for the MCP server,
or, for a client an administrator registered, for the JSON API with limited
scopes. An access token works only with its grant's audience.

Tokens are opaque: "at_" or "rt_" followed by 43 random URL-safe characters.
The first PREFIX_LENGTH characters find the row; the whole token is stored
only as a SHA-256 hash (a fast hash is enough for a random 256-bit secret,
unlike a password) and compared in constant time.
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import final

from django.db import transaction
from django.utils import timezone

from .models import ApiGrant, ApiToken, OAuthClient, User

Kind = ApiToken.Kind
Audience = ApiGrant.Audience

ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
REFRESH_TOKEN_LIFETIME = timedelta(days=90)
TOKEN_STARTS = {Kind.ACCESS: "at_", Kind.REFRESH: "rt_"}
PREFIX_LENGTH = 12
# last_used_at is updated at most this often, so busy clients don't write on
# every request.
LAST_USED_PRECISION = timedelta(minutes=1)


@dataclass(frozen=True)
class TokenPair:
    """A token endpoint answer (RFC 6749 section 5.1)."""

    # Left out of repr(), so the tokens can't end up in logs or error reports.
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int  # seconds the access token lasts
    # A scoped grant's scopes, space separated.
    scope: str = field(default="", repr=False)


@final
class RefreshError(Exception):
    """Why a refresh token was refused (an OAuth "invalid_grant" error)."""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(grant: ApiGrant, kind: str) -> str:
    """Create a token of `kind` for `grant` and return it (only its hash is kept)."""
    lifetime = ACCESS_TOKEN_LIFETIME if kind == Kind.ACCESS else REFRESH_TOKEN_LIFETIME
    while True:
        token = TOKEN_STARTS[Kind(kind)] + secrets.token_urlsafe(32)
        prefix = token[:PREFIX_LENGTH]
        if not ApiToken.objects.filter(prefix=prefix).exists():
            break
    _ = ApiToken.objects.create(
        grant=grant,
        kind=kind,
        prefix=prefix,
        key_hash=hash_token(token),
        expires_at=timezone.now() + lifetime,
    )
    return token


def issue_grant(user: User, name: str) -> tuple[ApiGrant, str]:
    """Create a grant for `user`; return it with its first refresh token."""
    grant = ApiGrant.objects.create(user=user, name=name)
    return grant, new_token(grant, Kind.REFRESH)


def find_token(token: str, kind: str) -> ApiToken | None:
    """The stored token of `kind` matching `token`, if any (expired or not)."""
    start = TOKEN_STARTS[Kind(kind)]
    if not token.startswith(start) or len(token) <= PREFIX_LENGTH:
        return None
    record = (
        ApiToken.objects.filter(prefix=token[:PREFIX_LENGTH], kind=kind)
        .select_related("grant__user", "grant__client")
        .first()
    )
    if record is None or not hmac.compare_digest(record.key_hash, hash_token(token)):
        return None
    return record


def grant_is_live(grant: ApiGrant) -> bool:
    return grant.revoked_at is None and grant.user.is_active


def touch(grant: ApiGrant) -> None:
    now = timezone.now()
    if grant.last_used_at is None or now - grant.last_used_at >= LAST_USED_PRECISION:
        _ = ApiGrant.objects.filter(id=grant.id).update(last_used_at=now)


def live_access_token(token: str, audience: str) -> ApiToken | None:
    """The stored access token matching `token`, if it's unexpired and its
    grant is live, for an active user, and for `audience`; else None."""
    record = find_token(token, Kind.ACCESS)
    if record is None or record.expires_at <= timezone.now():
        return None
    if not grant_is_live(record.grant) or record.grant.audience != audience:
        return None
    touch(record.grant)
    return record


def user_for_access_token(token: str, audience: str = Audience.API) -> User | None:
    """The active user of a live, unexpired access token for `audience`
    (the JSON API unless given), else None."""
    record = live_access_token(token, audience)
    return record.grant.user if record is not None else None


def refresh_tokens(refresh_token: str, client_id: str = "") -> TokenPair:
    """Swap a refresh token for a new access token and refresh token.

    Raises RefreshError if the refresh token is unknown, expired, revoked or
    already used (which also revokes its grant), or if its grant belongs to
    an OAuth client and `client_id` isn't that client's.
    """
    now = timezone.now()
    with transaction.atomic():
        outcome = _rotate(refresh_token, client_id, now)
    if isinstance(outcome, str):
        raise RefreshError(outcome)
    return outcome


def _rotate(refresh_token: str, client_id: str, now: datetime) -> TokenPair | str:
    """refresh_tokens()'s work, in its transaction; returns the refusal reason
    instead of raising, so revoking a reused token's grant is kept."""
    record = find_token(refresh_token, Kind.REFRESH)
    if record is None:
        return "The refresh token isn't valid."
    grant = record.grant
    if not grant_is_live(grant):
        return "The refresh token has been revoked."
    if grant.client is not None and client_id != grant.client.client_id:
        # A public client has no secret: its client_id must at least match
        # (OAuth 2.1 section 4.3.1).
        return "The refresh token was issued to another client."
    if record.expires_at <= now:
        return (
            "The refresh token has expired. Create a new one on your API tokens page."
        )
    # Claim the token; only one request can (a used one has used_at set).
    claimed = ApiToken.objects.filter(id=record.id, used_at__isnull=True).update(
        used_at=now
    )
    if not claimed:
        end_grant(grant)
        return (
            "The refresh token was already used, so it may have been copied. "
            + "Its access has been revoked: create a new token on your API tokens page."
        )
    # Tidy up: expired tokens are no use (used refresh tokens are kept until
    # they expire, to catch reuse).
    _ = ApiToken.objects.filter(grant=grant, expires_at__lte=now).delete()
    touch(grant)
    return token_pair(grant)


def token_pair(grant: ApiGrant) -> TokenPair:
    """A new access token and refresh token for `grant`."""
    return TokenPair(
        access_token=new_token(grant, Kind.ACCESS),
        refresh_token=new_token(grant, Kind.REFRESH),
        expires_in=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        scope=" ".join(grant.scopes or []),
    )


def issue_mcp_grant(user: User, client: OAuthClient) -> tuple[ApiGrant, TokenPair]:
    """Create an MCP grant for `user` and `client`, with its first tokens."""
    grant = ApiGrant.objects.create(
        user=user, name=client.name, audience=Audience.MCP, client=client
    )
    return grant, token_pair(grant)


def issue_api_grant(
    user: User, client: OAuthClient, scopes: list[str]
) -> tuple[ApiGrant, TokenPair]:
    """Create a JSON API grant limited to `scopes` for `user` and `client`,
    with its first tokens. It replaces any the client already had for them."""
    for old in ApiGrant.objects.filter(
        user=user, client=client, audience=Audience.API, revoked_at__isnull=True
    ):
        end_grant(old)
    grant = ApiGrant.objects.create(
        user=user, name=client.name, client=client, scopes=scopes
    )
    return grant, token_pair(grant)


def end_grant(grant: ApiGrant) -> None:
    """Revoke `grant`: its tokens stop working at once."""
    _ = ApiGrant.objects.filter(id=grant.id).update(revoked_at=timezone.now())
    _ = ApiToken.objects.filter(grant=grant).delete()


def revoke_token(token: str, client_id: str = "") -> None:
    """End the grant a refresh or access token belongs to, if the sender is
    who it was issued to; otherwise do nothing (RFC 7009)."""
    record = find_token(token, Kind.REFRESH) or find_token(token, Kind.ACCESS)
    if record is None:
        return
    client = record.grant.client
    if client is None or client.client_id == client_id:
        end_grant(record.grant)


def active_grants_for(user: User) -> list[ApiGrant]:
    """`user`'s live tokens, as made on the API tokens page."""
    return list(
        ApiGrant.objects.filter(
            user=user,
            audience=Audience.API,
            client__isnull=True,
            revoked_at__isnull=True,
        )
    )


def connected_grants_for(user: User) -> list[ApiGrant]:
    """`user`'s live grants to apps they allowed on the consent page."""
    return list(
        ApiGrant.objects.filter(
            user=user, client__isnull=False, revoked_at__isnull=True
        ).select_related("client")
    )


def revoke_grant(user: User, grant_id: uuid.UUID) -> ApiGrant | None:
    """Revoke one of `user`'s grants; None if they have no such (live) grant."""
    grant = ApiGrant.objects.filter(
        user=user, id=grant_id, revoked_at__isnull=True
    ).first()
    if grant is not None:
        end_grant(grant)
    return grant
