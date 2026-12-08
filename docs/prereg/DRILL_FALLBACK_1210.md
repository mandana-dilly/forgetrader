# Drill fallback - pre-registered 8 Dec 2026 (Architect)
The recovery drill on B (milestone 14) runs only on an evening AEDT when B's state.json stage is CSP_OPEN or CC_OPEN, outside 02:45, 05:15 and 08:35 AEDT, from docs/drills/RECOVERY_DRILL_B.md. It is never run at CSP_PENDING or CC_PENDING (not covered by the doc). For CC_OPEN, the ET date must be before the call's expiry (step 5e refuses otherwise).
If B is not CC_OPEN by Thu 10 Dec evening AEDT, the drill moves to the first evening on or after Wed 16 Dec AEDT on which B is CSP_OPEN or CC_OPEN.
Pass, unchanged: step 6 prints dryrun:noop:<STAGE> stable, then WHEEL_MATCHES_COPY, then the timer is restarted (step 7).
