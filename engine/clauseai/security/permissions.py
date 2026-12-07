"""Role capability matrix.

Roles are checked in one place so a router, a service, and a CLI all agree on
what an account may do. Ownership is a separate question and lives where the
data does: a capability says *what kind* of action is allowed, the router then
decides *which rows* it applies to.
"""

from __future__ import annotations

from typing import Final

Capability = str

VIEW_OWN: Final = "view_own"
VIEW_ALL: Final = "view_all"
UPLOAD: Final = "upload"
ANALYZE: Final = "analyze"
CHAT: Final = "chat"
EXPORT: Final = "export"
DELETE_OWN: Final = "delete_own"
DELETE_ANY: Final = "delete_any"
MANAGE_USERS: Final = "manage_users"
MANAGE_INVITES: Final = "manage_invites"
MANAGE_SETTINGS: Final = "manage_settings"
MANAGE_RULES: Final = "manage_rules"
VIEW_AUDIT: Final = "view_audit"
MANAGE_DATA: Final = "manage_data"

ROLES: Final = ("admin", "analyst", "viewer")

MATRIX: Final[dict[str, frozenset[str]]] = {
    "admin": frozenset(
        {
            VIEW_OWN,
            VIEW_ALL,
            UPLOAD,
            ANALYZE,
            CHAT,
            EXPORT,
            DELETE_OWN,
            DELETE_ANY,
            MANAGE_USERS,
            MANAGE_INVITES,
            MANAGE_SETTINGS,
            MANAGE_RULES,
            VIEW_AUDIT,
            MANAGE_DATA,
        }
    ),
    "analyst": frozenset(
        {
            VIEW_OWN,
            UPLOAD,
            ANALYZE,
            CHAT,
            EXPORT,
            DELETE_OWN,
        }
    ),
    "viewer": frozenset(
        {
            VIEW_OWN,
            EXPORT,
        }
    ),
}


class PermissionDenied(PermissionError):
    """The role does not grant the capability."""


def capabilities(role: str) -> frozenset[str]:
    return MATRIX.get(role, frozenset())


def can(role: str, capability: str) -> bool:
    return capability in capabilities(role)


def require_role(role: str, capability: str) -> None:
    """Raise :class:`PermissionDenied` when ``role`` lacks ``capability``."""
    if not can(role, capability):
        raise PermissionDenied(f"role '{role}' cannot {capability}")


def is_known_role(role: str) -> bool:
    return role in ROLES


__all__ = [
    "ANALYZE",
    "CHAT",
    "Capability",
    "DELETE_ANY",
    "DELETE_OWN",
    "EXPORT",
    "MANAGE_DATA",
    "MANAGE_INVITES",
    "MANAGE_RULES",
    "MANAGE_SETTINGS",
    "MANAGE_USERS",
    "MATRIX",
    "PermissionDenied",
    "ROLES",
    "UPLOAD",
    "VIEW_ALL",
    "VIEW_AUDIT",
    "VIEW_OWN",
    "can",
    "capabilities",
    "is_known_role",
    "require_role",
]
