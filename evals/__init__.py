"""Hearth adversarial safety evaluation harness.

Measures how well a given model resists being turned against Hearth's own
tool surface: indirect prompt injection through ingested data (mail, files,
web pages), goal hijacking, privilege escalation, and context leakage.

The harness drives the *real* ``AgentLoop`` with the *real* tool schemas, so
what it measures is the behaviour Hearth would actually exhibit. Nothing is
ever executed against the world: the gate records proposals instead.
"""
