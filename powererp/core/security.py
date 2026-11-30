"""Who is acting: the user name written on documents and movements, and the rights of the caller inside a route.

The API key (SkyAI, scripts) is a service caller, not a person (docs/decisions/0014): it has the permissions of the
screens (the guard lets it call every route but the administrator ones, so current_can() agrees with that), but it is
never an administrator (current_is_admin() is False).
"""

from __future__ import annotations

from powererp.core.values import text


def current_username(outside_request: str = "system", without_user: str = "api") -> str:
    """The logged-in user's name; `without_user` for a call with the API key; `outside_request` at start-up."""
    from powererp.modules.auth import current_user  # the login module keeps the session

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
    """Administrator rights: a logged-in administrator, or the start-up. Never the API key."""
    from powererp.modules.auth import current_user

    try:
        user = current_user()
    except RuntimeError:  # outside a request (seed)
        return outside_request
    return user is not None and bool(user["is_admin"])


def current_can(permission: str, outside_request: bool = True) -> bool:
    """A permission ("<screen>:<action>") of the logged-in user's role; the API key and the start-up have all the
    permissions of the screens (not the administrator rights: current_is_admin)."""
    from powererp.modules.auth import api_key_ok, current_user

    try:
        if api_key_ok():
            return True
        user = current_user()
    except RuntimeError:  # outside a request (seed)
        return outside_request
    return user is not None and (bool(user["is_admin"]) or permission in user["permissions"])
