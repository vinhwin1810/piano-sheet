"""The door. Clerk handles the Google sign-in and signs a paper saying who just came in. Here the signature is checked, Clerk is
asked which email that person has, the email is looked up in the list of allowed ones, and the device gets the app's own cookie,
so that nobody has to sign in twice."""
import base64
import hashlib
import json
import logging
import os
import secrets
import time
from urllib.parse import quote

import jwt

from . import store
from .net import Trouble, web
from .words import say

CLERK = "https://api.clerk.com/v1"
COOKIE = "piano"
KEEP = 90 * store.DAY

log = logging.getLogger("piano-sheet")
signers, asked = {}, {}  # Clerk's public keys, and when they were last asked for
recent = {}  # sessions looked up in the last minute


class Refused(Exception):
    """Not let in. The reason can be shown to the user."""


def clerk_key() -> str | None:
    return os.environ.get("CLERK_PUBLISHABLE_KEY") or None


def clerk_host() -> str:
    code = (clerk_key() or "").split("_")[-1]
    return base64.b64decode(code + "=" * (-len(code) % 4)).decode().rstrip("$")


def allowed(email: str) -> bool:
    """ALLOWED_ACCOUNTS holds emails, or their SHA-256 where nobody else should read them."""
    names = {name.strip().lower() for name in os.environ.get("ALLOWED_ACCOUNTS", "").split(",") if name.strip()}
    return bool({email, hashlib.sha256(email.encode()).hexdigest()} & names)


def addresses(port: int | None) -> set[str]:
    """Where this app really lives. A paper that Clerk signed for another site is worth nothing here."""
    home = set() if os.environ.get("VERCEL") else {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
    return home | {url.rstrip("/") for url in [os.environ.get("APP_URL", "")] if url}


def signer(kid: str) -> jwt.PyJWK:
    host = clerk_host()
    if (host, kid) not in signers and time.time() - asked.get(host, 0) > 20:  # a false paper cannot make the app ask Clerk all day
        asked[host] = time.time()
        try:
            answer = web.request("GET", f"https://{host}/.well-known/jwks.json", timeout=15, headers={"Connection": "close"})
            signers.update({(host, key["kid"]): jwt.PyJWK(key) for key in json.loads(answer.data)["keys"]})
        except (Trouble, ValueError, KeyError) as e:
            asked.pop(host, None)
            raise Refused(say("Clerk could not be reached. Check the connection and try again.")) from e
    if (host, kid) not in signers:
        raise jwt.InvalidTokenError("unknown key")
    return signers[host, kid]


def read(paper: str, port: int | None) -> dict:
    try:
        claims = jwt.decode(paper, signer(jwt.get_unverified_header(paper).get("kid", "")), algorithms=["RS256"],
                            issuer=f"https://{clerk_host()}", leeway=10, options={"require": ["exp", "iat", "sub", "iss", "azp"]})
    except (jwt.PyJWTError, ValueError) as e:
        log.warning("Paper from Clerk refused: %s", e)
        claims = {}
    if claims.get("azp") not in addresses(port) or claims.get("sts") == "pending":
        if claims:
            log.warning("Clerk signed this paper for %s, but this app lives at %s", claims["azp"], sorted(addresses(port)))
        raise Refused(say("Sign-in did not go through. Please try again."))
    return claims


def emails(user: str) -> list[str]:
    """The emails of a Clerk account, only those that Google or Clerk has checked to be theirs."""
    try:
        answer = web.request("GET", f"{CLERK}/users/{quote(user, safe='')}", timeout=15, headers={
            "Authorization": f"Bearer {os.environ.get('CLERK_SECRET_KEY', '')}", "User-Agent": "python-client/1.0", "Connection": "close"})
        person = json.loads(answer.data)
    except (Trouble, ValueError) as e:
        raise Refused(say("Clerk could not be reached. Check the connection and try again.")) from e
    if answer.status == 401:
        raise Refused(say("CLERK_SECRET_KEY is not right. Check the settings of the server."))
    if answer.status != 200:
        raise Refused(say("Clerk could not be reached. Check the connection and try again."))
    google = [a["email_address"] for a in person["external_accounts"] if a["provider"] == "oauth_google" and a.get("email_address_verified")]
    clerk = [a["email_address"] for a in person["email_addresses"] if (a["verification"] or {}).get("status") == "verified"]
    return [name.lower() for name in dict.fromkeys(google + clerk) if name]


def enter(paper: str, port: int | None) -> str:
    """Trades a paper from Clerk for the app's own cookie."""
    names = emails(read(paper, port)["sub"])
    if not names:
        raise Refused(say("This account has no verified email address."))
    email = next(filter(allowed, names), None)
    if not email:
        raise Refused(say("{who} is not allowed into this app.", who=names[0]))
    word = secrets.token_urlsafe(32)
    store.db.remember(mark(word), store.seal(email), time.time() + KEEP)
    return word


def mark(word: str) -> str:
    return hashlib.sha256(word.encode()).hexdigest()


def who(word: str) -> dict | None:
    """Who holds this cookie. Taken off the list of allowed accounts means out at once."""
    if not word:
        return None
    name = mark(word)
    when, person = recent.get(name, (0, None))
    if time.time() - when > 60:
        recent.pop(name, None)
        person = store.db.session(name)
        email = person and store.unseal(person["email"])
        if not email:
            return None
        person = {"email": email, "until": person["until"]}
        recent[name] = (time.time(), person)
    return person if person["until"] > time.time() and allowed(person["email"]) else None


def stay(word: str, person: dict) -> bool:
    """Remembered for as long as it is used: renewed once a day. True means that the cookie must be sent again."""
    if person["until"] - time.time() > KEEP - store.DAY:
        return False
    recent.pop(mark(word), None)
    store.db.remember(mark(word), store.seal(person["email"]), time.time() + KEEP)
    return True


def leave(word: str) -> None:
    recent.pop(mark(word), None)
    store.db.forget(mark(word))
