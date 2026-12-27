# Authentication report

Local implementation:

- Password login `POST /v1/auth/login` with PBKDF2-SHA256, 200000 iterations.
- Invitations, acceptance, deactivation, role change, permission matrix.
- Deactivated staff cannot read the floor.
- Production disables demo login, demo clock and related demo controls.
- First-party `tp_staff_session` cookie preserved.
- Captain fixture `blr03-captain`.

Verified locally: password login 200; deactivation test; captain cannot publish.

Not verified: live identity provider, account recovery through an external provider, production cookie/CSRF review on a deployed origin.

Permission matrix is documented in `staff_auth_service.PERMISSION_MATRIX` and enforced on the backend.

Status: PARTIAL — provider-independent path implemented; live IdP BLOCKED.
