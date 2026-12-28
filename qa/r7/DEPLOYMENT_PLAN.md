# Deployment plan

Do not deploy from this assignment. If a later authorised staging deploy is requested:

1. Confirm branch `feature/r7-restaurant-intelligence` and the reviewed SHA.
2. Take a staging database backup.
3. Apply Alembic `009_r7_restaurant_intelligence` on staging.
4. Deploy API and worker with `APP_ENV=staging`, demo features off if the environment is production-like.
5. Deploy the Next.js frontend with same-origin `/api/v1` proxy.
6. Verify `/v1/health`, password login, host floor, wait consistency, and integrity report.
7. Do not reset a live restaurant database.
8. Keep partner adapters in fake/simulated mode until sandbox credentials exist.

This plan was not executed.
