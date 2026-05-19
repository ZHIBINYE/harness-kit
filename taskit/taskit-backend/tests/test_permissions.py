"""Permission tests for the multi-user project management system.

Covers scenarios P1–P18 from the tracker:
  docs/mock-first/multi-user-project-mgmt/tracker.md

These tests MUST FAIL until the implementation is complete because:
  - BoardVisibility / BoardRole / PROJECT_MANAGER choices do not exist yet
  - /boards/:id/members/ endpoints do not exist yet
  - Permission classes enforcing board-role rules do not exist yet

Run with:
  USE_SQLITE=True FIREBASE_AUTH_ENABLED=False python manage.py test tests.test_permissions -v2
"""

import os

os.environ.setdefault("USE_SQLITE", "True")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("FIREBASE_AUTH_ENABLED", "False")

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from tasks.models import Board, BoardMembership, Task, User


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _create_auth_user(email: str, password: str = "testpass123", is_staff: bool = False):
    """Create a Django auth user (used for JWT login)."""
    AuthUser = get_user_model()
    auth_user = AuthUser.objects.create_user(
        username=email,
        email=email,
        password=password,
        is_staff=is_staff,
    )
    return auth_user


def _create_taskit_user(
    email: str,
    name: str = "Test User",
    is_admin: bool = False,
    role: str = "HUMAN",
    password: str = "testpass123",
) -> User:
    """Create a taskit User with a linked Django auth_user (required for JWT login)."""
    auth_user = _create_auth_user(email, password=password, is_staff=is_admin)
    user = User.objects.create(
        name=name,
        email=email,
        is_admin=is_admin,
        auth_user=auth_user,
    )
    # role is set by User.save() based on is_admin; override for PROJECT_MANAGER
    if role == "PROJECT_MANAGER":
        User.objects.filter(pk=user.pk).update(role="PROJECT_MANAGER")
        user.refresh_from_db()
    return user


def _get_token(client: APIClient, email: str, password: str = "testpass123") -> str:
    """Obtain a JWT access token via the login endpoint.

    auth_views.login returns a plain JsonResponse (not a DRF Response), so
    .data is not available — use json.loads(resp.content) instead.
    The response shape is {"token": "<access>", "expires_in": ..., ...}.
    """
    import json as _json
    resp = client.post(
        "/auth/login/",
        {"email": email, "password": password},
        format="json",
    )
    body = _json.loads(resp.content)
    if "token" not in body:
        raise AssertionError(
            f"Login failed for {email}: status={resp.status_code}, body={resp.content[:200]}"
        )
    return body["token"]


def _auth_client(email: str, password: str = "testpass123") -> APIClient:
    """Return an APIClient with a valid Bearer token for the given user."""
    client = APIClient()
    token = _get_token(client, email, password)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


# ─────────────────────────────────────────────────────────────────────────────
# Shared override: AUTH_ENABLED=True must also register the JWT auth class in
# REST_FRAMEWORK so DRF actually calls authenticate() on each request.
# The settings module sets DEFAULT_AUTHENTICATION_CLASSES at import time based
# on the env var, so @override_settings(AUTH_ENABLED=True) alone is not enough.
# ─────────────────────────────────────────────────────────────────────────────

_AUTH_OVERRIDE = dict(
    AUTH_ENABLED=True,
    REST_FRAMEWORK={
        "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
        "DEFAULT_PARSER_CLASSES": [
            "rest_framework.parsers.JSONParser",
            "rest_framework.parsers.MultiPartParser",
        ],
        "DEFAULT_AUTHENTICATION_CLASSES": ["tasks.authentication.TaskitJWTAuthentication"],
        "UNAUTHENTICATED_USER": None,
        "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
        "PAGE_SIZE": 25,
    },
)

# ─────────────────────────────────────────────────────────────────────────────
# Board visibility & list filtering (P1–P4)
# ─────────────────────────────────────────────────────────────────────────────


@override_settings(**_AUTH_OVERRIDE)
class BoardVisibilityPermissionsTests(TestCase):
    """P1–P4: who can see which boards."""

    def setUp(self):
        # Admin user
        self.admin = _create_taskit_user(
            "admin@test.com", name="Admin", is_admin=True
        )
        # Dev user — member of board_a only
        self.dev = _create_taskit_user("dev@test.com", name="Dev")
        # Three boards: private no-member, private member, team-visibility
        self.board_private_no_member = Board.objects.create(
            name="Private No Member", visibility="PRIVATE"
        )
        self.board_private_member = Board.objects.create(
            name="Private Member", visibility="PRIVATE"
        )
        self.board_team = Board.objects.create(
            name="Team Board", visibility="TEAM"
        )
        # Dev is a member of board_private_member only
        BoardMembership.objects.create(
            board=self.board_private_member,
            user=self.dev,
            board_role="MEMBER",
        )

    # P1: admin sees ALL boards regardless of visibility
    def test_p1_admin_sees_all_boards(self):
        client = _auth_client("admin@test.com")
        resp = client.get("/boards/")
        self.assertEqual(resp.status_code, 200)
        returned_ids = {b["id"] for b in resp.data["results"]}
        self.assertIn(self.board_private_no_member.id, returned_ids)
        self.assertIn(self.board_private_member.id, returned_ids)
        self.assertIn(self.board_team.id, returned_ids)

    # P2: dev user sees only the board they're a member of + TEAM-visibility boards
    def test_p2_dev_sees_member_boards_and_team_boards(self):
        client = _auth_client("dev@test.com")
        resp = client.get("/boards/")
        self.assertEqual(resp.status_code, 200)
        returned_ids = {b["id"] for b in resp.data["results"]}
        # Should see their member board
        self.assertIn(self.board_private_member.id, returned_ids)
        # Should see TEAM-visibility board
        self.assertIn(self.board_team.id, returned_ids)
        # Should NOT see private board they're not a member of
        self.assertNotIn(self.board_private_no_member.id, returned_ids)

    # P3: dev non-member, board is PRIVATE → 404 on detail
    def test_p3_non_member_private_board_returns_404(self):
        client = _auth_client("dev@test.com")
        resp = client.get(f"/boards/{self.board_private_no_member.id}/")
        self.assertEqual(resp.status_code, 404)

    # P4: dev non-member, board is TEAM → 200 on detail
    def test_p4_non_member_team_board_returns_200(self):
        client = _auth_client("dev@test.com")
        resp = client.get(f"/boards/{self.board_team.id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["id"], self.board_team.id)


# ─────────────────────────────────────────────────────────────────────────────
# Board creation & admin-only visibility field (P5–P8)
# ─────────────────────────────────────────────────────────────────────────────


@override_settings(**_AUTH_OVERRIDE)
class BoardCreationPermissionsTests(TestCase):
    """P5–P8: board creation and field-level visibility control."""

    def setUp(self):
        self.admin = _create_taskit_user(
            "admin@test.com", name="Admin", is_admin=True
        )
        self.pm = _create_taskit_user(
            "pm@test.com", name="PM", role="PROJECT_MANAGER"
        )
        # Board that the PM owns
        self.board_a = Board.objects.create(name="Board A", visibility="PRIVATE")
        BoardMembership.objects.create(
            board=self.board_a,
            user=self.pm,
            board_role="OWNER",
        )

    # P5: non-admin (dev/pm) cannot create a board → 403
    def test_p5_dev_cannot_create_board(self):
        client = _auth_client("pm@test.com")
        resp = client.post("/boards/", {"name": "New Board"}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Board.objects.count(), 1)  # no new board created

    # P6: admin can create a board → 201
    def test_p6_admin_can_create_board(self):
        client = _auth_client("admin@test.com")
        resp = client.post("/boards/", {"name": "Admin Board"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["name"], "Admin Board")

    # P7: PM OWNER cannot change the visibility field (admin-only) → 403
    def test_p7_pm_owner_cannot_set_visibility(self):
        client = _auth_client("pm@test.com")
        resp = client.patch(
            f"/boards/{self.board_a.id}/",
            {"visibility": "TEAM"},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)
        # Confirm no change persisted
        self.board_a.refresh_from_db()
        self.assertEqual(self.board_a.visibility, "PRIVATE")

    # P8: PM OWNER can change non-restricted fields (name) → 200
    def test_p8_pm_owner_can_rename_board(self):
        client = _auth_client("pm@test.com")
        resp = client.patch(
            f"/boards/{self.board_a.id}/",
            {"name": "Board A Renamed"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["name"], "Board A Renamed")


# ─────────────────────────────────────────────────────────────────────────────
# Membership management (P9–P11)
# ─────────────────────────────────────────────────────────────────────────────


@override_settings(**_AUTH_OVERRIDE)
class MembershipManagementPermissionsTests(TestCase):
    """P9–P11: adding members and the last-OWNER guard."""

    def setUp(self):
        self.admin = _create_taskit_user(
            "admin@test.com", name="Admin", is_admin=True
        )
        self.pm = _create_taskit_user(
            "pm@test.com", name="PM", role="PROJECT_MANAGER"
        )
        self.target_user = _create_taskit_user(
            "target@test.com", name="Target"
        )
        self.board_a = Board.objects.create(name="Board A", visibility="PRIVATE")
        # PM is the only OWNER
        self.pm_membership = BoardMembership.objects.create(
            board=self.board_a,
            user=self.pm,
            board_role="OWNER",
        )

    # P9: PM OWNER can add a MEMBER to their own board → 201
    def test_p9_owner_can_add_member(self):
        client = _auth_client("pm@test.com")
        resp = client.post(
            f"/boards/{self.board_a.id}/members/",
            {"user_id": self.target_user.id, "board_role": "MEMBER"},
            format="json",
        )
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(
            BoardMembership.objects.filter(
                board=self.board_a, user=self.target_user, board_role="MEMBER"
            ).exists()
        )

    # P10: PM OWNER cannot grant OWNER role (admin-only) → 403
    def test_p10_owner_cannot_grant_owner_role(self):
        client = _auth_client("pm@test.com")
        resp = client.post(
            f"/boards/{self.board_a.id}/members/",
            {"user_id": self.target_user.id, "board_role": "OWNER"},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)
        # Confirm no OWNER membership was created for target
        self.assertFalse(
            BoardMembership.objects.filter(
                board=self.board_a, user=self.target_user, board_role="OWNER"
            ).exists()
        )

    # P11: last OWNER cannot remove themselves → 409 (last-owner guard)
    def test_p11_last_owner_cannot_remove_self(self):
        client = _auth_client("pm@test.com")
        resp = client.delete(
            f"/boards/{self.board_a.id}/members/{self.pm.id}/",
        )
        self.assertEqual(resp.status_code, 409)
        # PM is still a member
        self.assertTrue(
            BoardMembership.objects.filter(
                board=self.board_a, user=self.pm
            ).exists()
        )


# ─────────────────────────────────────────────────────────────────────────────
# Task write access by board role (P12–P16)
# ─────────────────────────────────────────────────────────────────────────────


@override_settings(**_AUTH_OVERRIDE)
class TaskPermissionsTests(TestCase):
    """P12–P16: task create/delete access gated by board role."""

    def setUp(self):
        self.admin = _create_taskit_user(
            "admin@test.com", name="Admin", is_admin=True
        )
        self.pm = _create_taskit_user(
            "pm@test.com", name="PM OWNER", role="PROJECT_MANAGER"
        )
        self.member_user = _create_taskit_user(
            "member@test.com", name="Dev Member"
        )
        self.viewer_user = _create_taskit_user(
            "viewer@test.com", name="Viewer"
        )
        self.non_member = _create_taskit_user(
            "nonmember@test.com", name="Non Member"
        )

        # Board A (PRIVATE) with mixed membership
        self.board_a = Board.objects.create(name="Board A", visibility="PRIVATE")
        BoardMembership.objects.create(
            board=self.board_a, user=self.pm, board_role="OWNER"
        )
        BoardMembership.objects.create(
            board=self.board_a, user=self.member_user, board_role="MEMBER"
        )
        BoardMembership.objects.create(
            board=self.board_a, user=self.viewer_user, board_role="VIEWER"
        )

        # Board B (TEAM) — non_member can see it but not write
        self.board_b = Board.objects.create(name="Board B", visibility="TEAM")

        # An existing task in board_a for delete tests
        self.task_in_a = Task.objects.create(
            board=self.board_a,
            title="Existing Task",
            created_by="pm@test.com",
        )

    # P12: MEMBER can create a task in their board → 201
    def test_p12_member_can_create_task(self):
        client = _auth_client("member@test.com")
        resp = client.post("/tasks/", {
            "board_id": self.board_a.id,
            "title": "Member task",
            "created_by": "member@test.com",
        }, format="json")
        self.assertEqual(resp.status_code, 201)

    # P13: VIEWER cannot create a task → 403
    def test_p13_viewer_cannot_create_task(self):
        client = _auth_client("viewer@test.com")
        initial_count = Task.objects.count()
        resp = client.post("/tasks/", {
            "board_id": self.board_a.id,
            "title": "Viewer task",
            "created_by": "viewer@test.com",
        }, format="json")
        self.assertEqual(resp.status_code, 403)
        # No new task was created
        self.assertEqual(Task.objects.count(), initial_count)

    # P14: non-member on a TEAM board cannot create tasks (read-only) → 403
    def test_p14_non_member_team_board_cannot_create_task(self):
        client = _auth_client("nonmember@test.com")
        initial_count = Task.objects.count()
        resp = client.post("/tasks/", {
            "board_id": self.board_b.id,
            "title": "Non-member task",
            "created_by": "nonmember@test.com",
        }, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Task.objects.count(), initial_count)

    # P15: MEMBER cannot delete a task (delete is OWNER+) → 403
    def test_p15_member_cannot_delete_task(self):
        client = _auth_client("member@test.com")
        resp = client.delete(f"/tasks/{self.task_in_a.id}/")
        self.assertEqual(resp.status_code, 403)
        # Task still exists
        self.assertTrue(Task.objects.filter(pk=self.task_in_a.id).exists())

    # P16: PM OWNER can delete a task → 204
    def test_p16_owner_can_delete_task(self):
        client = _auth_client("pm@test.com")
        resp = client.delete(f"/tasks/{self.task_in_a.id}/")
        self.assertEqual(resp.status_code, 204)
        # Task is gone
        self.assertFalse(Task.objects.filter(pk=self.task_in_a.id).exists())


# ─────────────────────────────────────────────────────────────────────────────
# Global role assignment: PROJECT_MANAGER (P17–P18)
# ─────────────────────────────────────────────────────────────────────────────


@override_settings(**_AUTH_OVERRIDE)
class ProjectManagerRoleAssignmentTests(TestCase):
    """P17–P18: assigning the PROJECT_MANAGER global role is admin-only."""

    def setUp(self):
        self.admin = _create_taskit_user(
            "admin@test.com", name="Admin", is_admin=True
        )
        self.pm = _create_taskit_user(
            "pm@test.com", name="PM", role="PROJECT_MANAGER"
        )
        self.target_user = _create_taskit_user(
            "target@test.com", name="Target"
        )

    # P17: admin can promote a user to PROJECT_MANAGER → 200
    def test_p17_admin_can_assign_project_manager_role(self):
        client = _auth_client("admin@test.com")
        resp = client.patch(
            f"/users/{self.target_user.id}/",
            {"role": "PROJECT_MANAGER"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.target_user.refresh_from_db()
        self.assertEqual(self.target_user.role, "PROJECT_MANAGER")

    # P18: non-admin PM cannot promote another user to PROJECT_MANAGER → 403
    def test_p18_pm_cannot_assign_project_manager_role(self):
        client = _auth_client("pm@test.com")
        resp = client.patch(
            f"/users/{self.target_user.id}/",
            {"role": "PROJECT_MANAGER"},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)
        # Role must remain unchanged
        self.target_user.refresh_from_db()
        self.assertNotEqual(self.target_user.role, "PROJECT_MANAGER")
