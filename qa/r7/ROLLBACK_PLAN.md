# Rollback plan

Not executed.

1. Roll API/worker/frontend back to the previous known revision (`integration/r1-r6-final` / R6.1 checkpoint as appropriate).
2. If 009 must be reversed, run the documented Alembic downgrade only on a disposable or restored staging copy first.
3. Restore the pre-migration backup if downgrade is unsafe.
4. Confirm claims exclusion constraint, RLS and staff cookies still work.
5. Re-open sales only after integrity report shows zero overlapping claims.

Quoted-wait columns can be dropped by 009 downgrade; queue rows themselves remain.
