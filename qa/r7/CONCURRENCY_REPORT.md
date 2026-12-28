# Concurrency report

`tests/test_r7_concurrency.py` races 50 requests with distinct idempotency keys:

- holds
- seating the same table
- offering the same table
- resetting the same table
- approving the same transfer
- editing the same reservation
- publishing the same layout draft

Each race requires exactly one winner. Two-host seat/offer of the same table is also covered.

These tests passed as part of the 103/103 pytest run.

Reset/publish losers may return 404 after the winner consumes the resource; that is treated as a conflict, not a second success.

Status: PASS for the automated races.
