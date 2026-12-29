"""Who is asking: HealthDash accounts with a password, or a Home Assistant login.

Run `python -m app.accounts NAME` to set a new password when nobody can sign in any more.
"""
import getpass
import hashlib
import os
import secrets
import sys
import threading
import time
import uuid

from werkzeug.security import check_password_hash, generate_password_hash

from . import db

COOKIE = "healthdash"
SESSION_DAYS = 90
MIN_PASSWORD = 8
# Only the Supervisor sets this. Without it no request may claim to come from Home Assistant.
HA_APP = bool(os.environ.get("SUPERVISOR_TOKEN"))

_NOBODY = generate_password_hash(secrets.token_hex())
_failed, _failed_lock = {}, threading.Lock()
TRIES, WINDOW = 10, 300
CODE_LETTERS, CODE_MINUTES = "ABCDEFGHJKMNPQRSTUVWXYZ23456789", 10  # nothing that is easily misread
_codes = {}


class Refused(Exception):
    """Shown to the user."""


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def anyone(con):
    return con.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def _check(con, login, password, uid=None):
    if not login:
        raise Refused("Name is missing.")
    if len(password) < MIN_PASSWORD:
        raise Refused(f"The password needs at least {MIN_PASSWORD} characters.")
    if len(password) > 500:
        raise Refused("That password is too long.")
    if con.execute("SELECT 1 FROM users WHERE login=? COLLATE NOCASE AND id IS NOT ?", (login, uid)).fetchone():
        raise Refused("Somebody already signs in with that name.")


def create(con, name, password):
    """The first account manages the others."""
    _check(con, name, password)
    return con.execute(
        "INSERT INTO users (ha_id,name,login,password,token,created,is_admin) VALUES (?,?,?,?,?,?,?)",
        (f"local:{uuid.uuid4().hex}", name, name, generate_password_hash(password), secrets.token_urlsafe(24),
         time.time(), int(not anyone(con)))).lastrowid


def set_password(con, uid, login, password, keep=None):
    """Also signs out every other device."""
    _check(con, login, password, uid)
    con.execute("UPDATE users SET login=?, password=? WHERE id=?", (login, generate_password_hash(password), uid))
    con.execute("DELETE FROM sessions WHERE user_id=? AND hash IS NOT ?", (uid, _hash(keep) if keep else None))


def _count_try(key):
    """Refuses after too many; call _forget_tries when it was right after all."""
    now = time.time()
    with _failed_lock:
        for k in [k for k, times in _failed.items() if times[-1] < now - WINDOW]:
            del _failed[k]
        if len(_failed.get(key, ())) >= TRIES:
            raise Refused("Too many attempts. Wait five minutes and try again.")
        # Counted before the slow check, so parallel guesses do not slip through.
        _failed.setdefault(key, []).append(now)


def _forget_tries(key):
    with _failed_lock:
        _failed.pop(key, None)


def verify(login, password, address):
    """The matching user, or Refused. Slows down guessing."""
    key = (address, login.lower())
    _count_try(key)
    with db.ro() as con:
        user = con.execute("SELECT * FROM users WHERE login=? COLLATE NOCASE", (login,)).fetchone()
    # Always do the same work, so timing does not tell which names exist.
    good = check_password_hash(user["password"] if user and user["password"] else _NOBODY, password[:500])
    if not (good and user):
        raise Refused("Wrong name or password.")
    _forget_tries(key)
    return dict(user)


def new_code(uid):
    """A code that pairs one phone, once, within ten minutes."""
    code, now = "".join(secrets.choice(CODE_LETTERS) for _ in range(8)), time.time()
    with _failed_lock:
        for old in [c for c, (owner, until) in _codes.items() if owner == uid or until < now]:
            del _codes[old]
        _codes[code] = (uid, now + CODE_MINUTES * 60)
    return code


def use_code(code, address):
    key = (address, "pairing")
    _count_try(key)
    code = "".join(c for c in code.upper() if c.isalnum())
    with _failed_lock:
        uid, until = _codes.pop(code, (None, 0))
    if until < time.time():
        raise Refused("That code is wrong or has expired. Create a new one in HealthDash.")
    _forget_tries(key)
    return uid


def start_session(con, uid, ha_id=None, device=None):
    """ha_id ties the session to the Home Assistant login it was opened under, so the next person on that
    browser does not inherit it."""
    token, now = secrets.token_urlsafe(32), time.time()
    con.execute("DELETE FROM sessions WHERE seen<?", (now - SESSION_DAYS * 86400,))
    con.execute("INSERT INTO sessions (hash,user_id,ha_id,seen,device) VALUES (?,?,?,?,?)",
                (_hash(token), uid, ha_id, now, device))
    return token


def by_session(token, ha_id=None, device=False):
    """A phone's token does not work as a browser cookie, nor the other way round."""
    if not token:
        return None
    now = time.time()
    with db.ro() as con:
        row = con.execute("SELECT u.*, s.seen, s.device FROM sessions s JOIN users u ON u.id=s.user_id "
                          "WHERE s.hash=? AND s.ha_id IS ? AND (s.device IS NOT NULL)=? AND s.seen>=?",
                          (_hash(token), ha_id, device, now - SESSION_DAYS * 86400)).fetchone()
    if row and row["seen"] < now - (600 if device else 86400):
        with db.tx() as con:
            con.execute("UPDATE sessions SET seen=? WHERE hash=?", (now, _hash(token)))
    return dict(row) if row else None


def end_session(token):
    if token:
        with db.tx() as con:
            con.execute("DELETE FROM sessions WHERE hash=?", (_hash(token),))


def main():
    with db.ro() as con:
        users = con.execute("SELECT id,name,login FROM users ORDER BY id").fetchall()
    wanted = " ".join(sys.argv[1:]).strip().lower()
    match = [u for u in users if wanted and wanted in ((u["login"] or "").lower(), u["name"].lower())]
    if len(match) != 1:
        sys.exit("Usage: python -m app.accounts NAME\nPeople: " + ", ".join(u["login"] or u["name"] for u in users))
    login = match[0]["login"] or match[0]["name"]
    try:
        with db.tx() as con:
            set_password(con, match[0]["id"], login, getpass.getpass(f"New password for {login}: "))
    except Refused as err:
        sys.exit(str(err))
    print(f"Done. Sign in as {login}.")


if __name__ == "__main__":
    main()
