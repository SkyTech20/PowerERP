"""Who is acting: the user name written on documents and movements, and the rights of the caller inside a route.

The API key (SkyAI, scripts) is a service caller, not a person (docs/decisions/0014): it has the permissions of the
screens (the guard lets it call every route but the administrator ones, so current_can() agrees with that), but it is
never an administrator (current_is_admin() is False).

An Agent Key (docs/decisions/0034) is the administrator "agent:<name>": current_is_admin() and current_can() are True,
and the documents, movements and audit log name it "agent:<name>". A key of scope "services" (docs/decisions/0038:
SkyAI in SaaS) has the rules of the API key: current_can() True, current_is_admin() False.
"""

from __future__ import annotations

from powererp.core.values import text

# The names the ERP writes itself in the documents and the audit log: the start-up ("system"), the API key ("api"), the
# Agent Keys ("agent:<name>", and "agent" for a refused key), the CRM web form ("web": the leads it creates,
# docs/decisions/0043). No user may take one, and they are never a person (Law 25: their trail cannot be anonymized).
# docs/decisions/0034
RESERVED_USERNAMES = ("system", "api", "agent", "web")
AGENT_PREFIX = "agent:"


def reserved_username(name: str) -> bool:
    n = text(name).lower()
    return n in RESERVED_USERNAMES or n.startswith(AGENT_PREFIX)


def current_username(outside_request: str = "system", without_user: str = "api") -> str:
    """The logged-in user's name; `without_user` for a call with the API key; `outside_request` at start-up."""
    from powererp.modules.auth import current_agent, current_user  # the login module keeps the session

    agent = current_agent()
    if agent is not None:
        return AGENT_PREFIX + agent["name"]
    try:
        user = current_user()
    except RuntimeError:  # outside a request (seed)
        return outside_request
    return user["username"] if user else without_user


def current_role(outside_request: str = "", without_user: str = "") -> str:
    """The logged-in user's role code; `without_user` for a call with the API key; `outside_request` at start-up."""
    from powererp.modules.auth import current_user

    try:
        user = current_user()
    except RuntimeError:  # outside a request (seed)
        return outside_request
    return text(user.get("role")) if user else without_user


def current_is_admin(outside_request: bool = True) -> bool:
    """Administrator rights: a logged-in administrator, an Agent Key of scope "admin", or the start-up. Never the API
    key nor an Agent Key of scope "services" (the rules of the API key, docs/decisions/0038)."""
    from powererp.modules.auth import current_agent, current_user

    agent = current_agent()
    if agent is not None:
        return agent.get("scope", "admin") != "services"
    try:
        user = current_user()
    except RuntimeError:  # outside a request (seed)
        return outside_request
    return user is not None and bool(user["is_admin"])


def current_can(permission: str, outside_request: bool = True) -> bool:
    """A permission ("<screen>:<action>") of the logged-in user's role; the API key and the start-up have all the
    permissions of the screens (not the administrator rights: current_is_admin); an Agent Key has all of them."""
    from powererp.modules.auth import api_key_ok, current_agent, current_user

    if current_agent() is not None:
        return True
    try:
        if api_key_ok():
            return True
        user = current_user()
    except RuntimeError:  # outside a request (seed)
        return outside_request
    return user is not None and (bool(user["is_admin"]) or permission in user["permissions"])
