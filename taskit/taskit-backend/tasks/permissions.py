"""Custom DRF permissions for Taskit auth."""
from django.conf import settings
from rest_framework.permissions import BasePermission


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_taskit_user(user):
    """Resolve a taskit User from whatever DRF puts in request.user.

    DRF may give us:
    - A tasks.models.User directly (TaskitJWTAuthentication sets this)
    - A Django auth User with a .taskit_user reverse relation
    - AnonymousUser

    Returns the tasks.models.User or None.
    """
    if user is None or not user.is_authenticated:
        return None
    # Already a taskit User (has is_admin defined directly on model)
    from .models import User as TaskitUser
    if isinstance(user, TaskitUser):
        return user
    # Django auth user — try the reverse OneToOne
    try:
        return user.taskit_user
    except Exception:
        return None


def get_board_role(user, board) -> "str | None":
    """Return the user's board_role string on this board, or None.

    Returns 'OWNER' / 'MEMBER' / 'VIEWER', or None for non-members and
    unauthenticated users.  Results are cached on ``user._board_role_cache``
    (keyed by board PK) for the lifetime of the request so that
    ``has_permission`` + ``has_object_permission`` firing on the same view
    only hit the DB once.
    """
    if user is None:
        return None
    taskit_user = _get_taskit_user(user)
    if taskit_user is None:
        return None

    board_id = board.pk if board is not None else None
    if board_id is None:
        return None

    # Per-request cache
    if not hasattr(taskit_user, "_board_role_cache"):
        taskit_user._board_role_cache = {}

    if board_id not in taskit_user._board_role_cache:
        from .models import BoardMembership
        try:
            membership = BoardMembership.objects.get(user=taskit_user, board_id=board_id)
            taskit_user._board_role_cache[board_id] = membership.board_role
        except BoardMembership.DoesNotExist:
            taskit_user._board_role_cache[board_id] = None

    return taskit_user._board_role_cache[board_id]


def user_can_read_board(user, board) -> bool:
    """True if user is admin, board member (any role), or board.visibility == 'TEAM'."""
    taskit_user = _get_taskit_user(user)
    if taskit_user is None:
        return False
    if taskit_user.is_admin:
        return True
    if board is not None and getattr(board, "visibility", None) == "TEAM":
        return True
    return get_board_role(user, board) is not None


def user_can_write_board(user, board) -> bool:
    """True if user is admin or MEMBER/OWNER on this board. VIEWER returns False."""
    taskit_user = _get_taskit_user(user)
    if taskit_user is None:
        return False
    if taskit_user.is_admin:
        return True
    role = get_board_role(user, board)
    return role in ("OWNER", "MEMBER")


def user_can_admin_board(user, board) -> bool:
    """True if user is admin or OWNER on this board."""
    taskit_user = _get_taskit_user(user)
    if taskit_user is None:
        return False
    if taskit_user.is_admin:
        return True
    return get_board_role(user, board) == "OWNER"


def _board_for_object(obj):
    """Return the Board associated with obj.

    Handles:
    - Board itself
    - Task (Task.board)
    - Spec (Spec.board)
    - BoardMembership (BoardMembership.board)

    Returns None if the board cannot be resolved.
    """
    from .models import Board, BoardMembership
    if isinstance(obj, Board):
        return obj
    if isinstance(obj, BoardMembership):
        return obj.board
    # Task / Spec and any model with a .board FK
    board = getattr(obj, "board", None)
    if board is not None:
        return board
    return None


def filter_visible_boards(user, queryset):
    """Narrow a Board queryset to those the user can see.

    - Admin → full queryset (unchanged).
    - AUTH_ENABLED=False → full queryset (unchanged, dev mode).
    - Authenticated non-admin → boards where visibility='TEAM' OR
      the user is in BoardMembership for that board.
    - Unauthenticated → empty queryset.
    """
    if not getattr(settings, "AUTH_ENABLED", False):
        return queryset

    taskit_user = _get_taskit_user(user)
    if taskit_user is None:
        return queryset.none()
    if taskit_user.is_admin:
        return queryset

    from .models import BoardMembership
    from django.db.models import Q

    member_board_ids = BoardMembership.objects.filter(
        user=taskit_user
    ).values_list("board_id", flat=True)

    return queryset.filter(
        Q(visibility="TEAM") | Q(pk__in=member_board_ids)
    )


# ---------------------------------------------------------------------------
# Permission classes
# ---------------------------------------------------------------------------

PROTECTED_USER_FIELDS = {"role", "is_admin"}


class IsAdmin(BasePermission):
    """Allows access only to admin users.

    When AUTH_ENABLED is False, all requests are permitted.
    """

    def has_permission(self, request, view):
        if not settings.AUTH_ENABLED:
            return True
        return (
            request.user is not None
            and hasattr(request.user, "is_admin")
            and request.user.is_admin
        )


class IsBoardViewer(BasePermission):
    """Read access: admin OR board member (any role) OR board.visibility == 'TEAM'.

    On list endpoints, pass-through (True) — the view must filter the queryset
    via ``filter_visible_boards``.  On detail/object endpoints, delegates to
    ``user_can_read_board``.
    """

    def has_permission(self, request, view):
        if not settings.AUTH_ENABLED:
            return True
        taskit_user = _get_taskit_user(request.user)
        return taskit_user is not None

    def has_object_permission(self, request, view, obj):
        if not settings.AUTH_ENABLED:
            return True
        board = _board_for_object(obj)
        return user_can_read_board(request.user, board)


class IsBoardMember(BasePermission):
    """Write access (create/edit task/spec, change status): admin OR MEMBER/OWNER."""

    def has_permission(self, request, view):
        if not settings.AUTH_ENABLED:
            return True
        taskit_user = _get_taskit_user(request.user)
        return taskit_user is not None

    def has_object_permission(self, request, view, obj):
        if not settings.AUTH_ENABLED:
            return True
        board = _board_for_object(obj)
        return user_can_write_board(request.user, board)


class IsBoardOwner(BasePermission):
    """Admin-of-board access (delete task, manage members): admin OR OWNER."""

    def has_permission(self, request, view):
        if not settings.AUTH_ENABLED:
            return True
        taskit_user = _get_taskit_user(request.user)
        return taskit_user is not None

    def has_object_permission(self, request, view, obj):
        if not settings.AUTH_ENABLED:
            return True
        board = _board_for_object(obj)
        return user_can_admin_board(request.user, board)


class IsAdminOrSelf(BasePermission):
    """For PATCH /users/:id/ — admin can change anything; non-admin can edit
    their own profile but may not touch protected fields (role, is_admin).
    """

    def has_permission(self, request, view):
        if not settings.AUTH_ENABLED:
            return True
        taskit_user = _get_taskit_user(request.user)
        return taskit_user is not None

    def has_object_permission(self, request, view, obj):
        if not settings.AUTH_ENABLED:
            return True

        taskit_user = _get_taskit_user(request.user)
        if taskit_user is None:
            return False

        if taskit_user.is_admin:
            return True

        # Non-admin: must be editing their own profile
        if obj.pk != taskit_user.pk:
            return False

        # And must not be touching protected fields
        request_keys = set(request.data.keys()) if hasattr(request, "data") else set()
        if request_keys & PROTECTED_USER_FIELDS:
            return False

        return True
