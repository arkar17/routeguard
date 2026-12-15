"""Pure domain logic (units, risk rules, checkpoints, recommendation).

No Django, HTTP or provider imports belong here, so everything stays deterministic
and unit-testable. The engines arrive in G2 and G3.
"""
