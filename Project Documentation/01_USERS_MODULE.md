# 01 - Users Module

## 1. Module Purpose

The users module implements authentication, JWT token lifecycle handling, user management, and cross-cutting authorization policies.

Main responsibilities:

- login/logout and token lifecycle
- password recovery
- user and Django group management
- exposing raw/effective permissions to frontend
- custom finance/content flag controls
- OIDC support endpoints for wiki integration

## 2. Data Model and Identity

### 2.1 Entita User

`User` extends `AbstractBaseUser` + `PermissionsMixin`.

Relevant fields:

- profile (OneToOne with `Profile`, logical user key)
- is_staff
- last_login
- can_manage_casse
- can_view_casse_import
- can_manage_content

### 2.2 Identity Mapping

- user email is derived from `profile.email`
- application ID is aligned with the profile key
- account validity also depends on linked profile state

## 3. API Contract Summary

Base path: /backend/

### 3.1 Authentication APIs

| Endpoint | Method | Auth Required | Notes |
|---|---|---|---|
| /login/ | POST | no | only `@esnpolimi.it` domain is accepted |
| /logout/ | POST | no | blacklists the cookie's refresh token, falling back to the request body for legacy clients |
| /api/token/ | POST | no | token pair creation; subject to the auth-attempt limit |
| /api/token/refresh/ | POST | no | refresh da cookie |
| /api/token/verify/ | POST | no | token verification |
| /api/forgot-password/ | POST | no | neutral response to prevent user enumeration |
| /api/reset-password/<uid>/<token>/ | POST | no | reset with signed token |

### 3.2 User Management APIs

| Endpoint | Method | Permission |
|---|---|---|
| /users/ | GET | authenticated |
| /users/ | POST | users.add_user |
| /users/<pk>/ | GET | authenticated |
| /users/<pk>/ | PATCH | users.change_user |
| /users/<pk>/ | DELETE | Board only |
| /groups/ | GET | authenticated |
| /users/finance-permissions/ | GET | authenticated |
| /users/finance-permissions/ | PATCH | Board |

## 4. Business Rules

### 4.1 Login Rules

1. Required email domain: `@esnpolimi.it`.
2. Valid credentials are mandatory.
3. `profile.email_is_verified` must be `true`.
4. Response includes token pair and user metadata.
5. ESNer users stay inactive until email verification completes.
6. The OIDC login form leaves initial focus to the browser and assistive
   technology so users can read the page before reaching the credentials fields.

### 4.2 Refresh Rules

1. Refresh token is read from an httpOnly cookie.
2. Missing cookie -> `400`.
3. Invalid/expired token -> `401`.
4. The frontend uses the cookie for both refresh and logout and no longer
   stores the refresh token in browser storage. It rejects malformed or expired
   access tokens and validates the user claims needed by protected routes.
   The `user.permissions` claim is a string list; groups without permissions do
   not add null entries. The server still verifies signatures and enforces
   permissions.

### 4.3 Password Reset Rules

1. Forgot-password never confirms whether an email exists.
2. Reset requires valid uid/token and matching password input.
3. Login and password-recovery attempts are throttled per client IP, including
   requests with a valid JWT.
   `REST_FRAMEWORK.NUM_PROXIES` is set to `1` for the Cloudflare proxy. The
   cPanel origin must only accept application traffic through that trusted
   proxy; update the value if the trusted proxy chain changes.
4. Successful reset invalidates existing access tokens through SimpleJWT's
   `CHECK_REVOKE_TOKEN` password-hash claim check in `JWTAuthentication`, and
   blacklists outstanding refresh tokens. Both login/token-pair issuance and
   refreshed access tokens carry the password claim.

## 5. Authorization and Effective Permissions

Effective permissions are derived from:

- group membership (Board/Attivi/Aspiranti)
- custom user flags

`finance-permissions` endpoint rules:

1. `PATCH` is allowed only to Board.
2. `can_manage_casse` and related flags can be assigned only to Aspiranti.
3. `can_manage_content` can be assigned only to ESNer profiles.
4. `GET` returns both raw and effective permissions.
5. Custom permission flags are read-only through `/users/` create/update and can be changed only through this endpoint.

## 6. Security Notes

1. Logout is resilient: it succeeds even if token blacklisting is not possible.
2. Refresh cookie uses secure attributes compatible with environment.
3. Password reset is based on signed token and encoded uid.

## 7. Frontend Integration Points

- AuthContext: login/logout/refresh
- ForgotPassword: trigger email reset
- ResetPassword: submit new password
- Profile/Settings: reading and updating finance permissions

## 8. Operational Risks

1. Browser differences for secure cookies in local environments.
2. Regressions in effective permissions exposed to frontend.
3. Mismatch between profile state and active user state.
4. Enabling `CHECK_REVOKE_TOKEN` rejects previously issued access tokens without
   the password claim; existing sessions must log in again. Signature-only
   `/api/token/verify/` does not replace authentication against a protected endpoint.

## 9. Testing Requirements

Minimum required tests:

1. login matrix (domain, verified state, credentials)
2. refresh da cookie (ok/missing/expired)
3. permission matrix CRUD users
4. Board-only `finance-permissions` + group constraints
5. reset-password invalid token and mismatch cases
6. access token works before reset, returns `401` afterward, old refresh is rejected,
   and login with the new password produces a working access token

Test references:

- backend/users/tests.py
- backend/users/test_integration.py
- backend/users/test_anonymize_db.py

## 10. Canonical Source Files

For AI-agent analysis/verification, use these files as primary references:

- backend/users/models.py
- backend/users/urls.py
- backend/users/views.py
- backend/users/serializers.py
- backend/users/managers.py
- backend/users/management/commands/anonymize_db.py

## 11. Recent Quality Fixes (2026-09-01)

1. Introduced shared constants in `backend/users/views.py` for repeated authorization and method-not-allowed messages.
2. Updated token blacklist exception logging to `logger.exception(...)` to keep traceback context.
