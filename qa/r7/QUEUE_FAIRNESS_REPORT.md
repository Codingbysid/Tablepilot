# Queue fairness report

Deterministic tests in `tests/test_r7_operational_decisions.py`:

- Later 2-top may use a 2-seat table the earlier 6-top cannot use.
- Equal 4-tops keep FIFO.
- Accessible table is preserved when a standard alternative exists.
- Later small party cannot break an earlier feasible combination.
- Eligible skip is recorded only when a later compatible offer takes a feasible opportunity.
- Manager override cannot bypass capacity.

Live audit: after adding Audit Six and Audit Two, six=`WAIT`, two=`READY_NOW` with `Ready now: P2 is compatible and clear of upcoming commitments.`

Skip review threshold remains `skip_count >= 2`.

Status: PASS for implemented rules. Live Saturday service observation remains unverified.
