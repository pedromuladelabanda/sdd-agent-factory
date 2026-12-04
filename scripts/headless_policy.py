"""Policy for what an unattended (headless) agent may run (see factory/autonomy.md).

The runner starts `claude -p` with config/runner-settings.json, `--permission-mode dontAsk` and no permission prompts:
anything not allowed is denied, so the policy fails closed. Each repo may add Bash patterns for its own verify commands
in the registry field `headless_allow`. This module is the single check for those patterns, used by
validate_registry.py when the registry is edited and again by the runner at launch.
"""
import re

BASH = re.compile(r"^Bash\((.+)\)$", re.DOTALL)
# A pattern is one command. Anything that pushes, merges, reaches the network, escalates privileges, switches the checks
# off or chains commands is refused: those stay behind the guard scripts and the owner's gates.
FORBIDDEN = re.compile(r"push|merge|rm\s+-r|curl|wget|sudo|--force|bypass|chmod|\bssh\b|\bscp\b|&&|\|\||[;|`]|\$\(",
                       re.IGNORECASE)


def violates_policy(pattern: str) -> str | None:
    """Why a Bash allow pattern is not acceptable, or None. Patterns for other tools are not judged here."""
    m = BASH.match(pattern) if isinstance(pattern, str) else None
    if not m:
        return None
    inner = m.group(1)
    if inner.strip() in ("*", ":*") or inner[0] in "*:":
        return "a pattern must name the command it allows"
    found = FORBIDDEN.search(inner)
    return f"contains '{found.group(0)}'" if found else None


def check_allow_patterns(value) -> list[str]:
    """Errors for a repo's headless_allow value (empty list when it is fine)."""
    if not isinstance(value, list):
        return ["headless_allow must be a list of Bash(...) patterns"]
    errors = []
    for pattern in value:
        if not isinstance(pattern, str) or pattern != pattern.strip() or not BASH.match(pattern):
            errors.append(f"headless_allow entries must be Bash(...) patterns, got {pattern!r}")
            continue
        reason = violates_policy(pattern)
        if reason:
            errors.append(f"headless_allow '{pattern}' is refused: {reason}")
    return errors
