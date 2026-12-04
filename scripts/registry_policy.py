"""Registry reads and eligibility checks for release policy."""
import yaml

import factory_common
from validate_registry import AUTONOMY, GATE_KEYS, GATE_STATES, deep_merge


class InvalidRegistry(ValueError):
    """The registry cannot establish repository policy."""


class PolicyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in keys:
                raise InvalidRegistry("invalid or duplicate registry key")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


def registry_entry(text: str, name: str) -> dict | None:
    try:
        data = yaml.load(text, Loader=PolicyLoader)
    except yaml.YAMLError as exc:
        raise InvalidRegistry("invalid registry YAML") from exc
    if not isinstance(data, dict) or not isinstance(data.get("repos"), list):
        raise InvalidRegistry("invalid registry structure")
    defaults = data.get("defaults", {})
    if not isinstance(defaults, dict) or "go_ahead_required" in defaults:
        raise InvalidRegistry("invalid registry defaults")
    entries = {}
    for entry in data["repos"]:
        if not isinstance(entry, dict):
            raise InvalidRegistry("invalid repository entry")
        key = entry.get("name")
        if not isinstance(key, str) or not key or key in entries:
            raise InvalidRegistry("missing or duplicate repository name")
        entries[key] = entry
    return deep_merge(defaults, entries[name]) if name in entries else None


def release_policy(repo: dict) -> dict:
    """Validate and select the fields used for release decisions."""
    policy = {key: repo.get(key) for key in ("autonomy", "gates", "integration_branch", "default_branch", "verify")}
    policy["go_ahead_required"] = repo.get("go_ahead_required", False)
    policy["ask_first"] = repo.get("ask_first", [])
    for key in ("autonomy", "integration_branch", "default_branch", "verify"):
        if not isinstance(policy[key], str) or not policy[key]:
            raise InvalidRegistry(f"invalid {key}")
    if policy["autonomy"] not in AUTONOMY:
        raise InvalidRegistry("invalid autonomy")
    if not valid_gates(policy["gates"]) or "pr_go_ahead" not in policy["gates"]:
        raise InvalidRegistry("invalid gates")
    if not isinstance(policy["go_ahead_required"], bool):
        raise InvalidRegistry("invalid go_ahead_required")
    restrictions = policy["ask_first"]
    if not isinstance(restrictions, list) or not all(isinstance(value, str) for value in restrictions):
        raise InvalidRegistry("invalid ask_first")
    return policy


def valid_gates(gates: object) -> bool:
    return isinstance(gates, dict) and all(
        key in GATE_KEYS and isinstance(value, str) and value in GATE_STATES
        for key, value in gates.items()
    )


def check_automatic_go_ahead(repo: str, gate: str, mode: str) -> None:
    if gate != "pr_go_ahead" or mode != "auto":
        return
    try:
        entry = registry_entry(factory_common.REGISTRY.read_text(encoding="utf-8"), repo)
    except (OSError, UnicodeError, InvalidRegistry) as exc:
        raise ValueError("automatic pr_go_ahead refused: registry policy unavailable or invalid") from exc
    if entry is None:
        return
    if not valid_gates(entry.get("gates", {})):
        raise ValueError("automatic pr_go_ahead refused: registry gate policy invalid")
    if entry.get("go_ahead_required", False) is not False:
        raise ValueError("automatic pr_go_ahead refused: repository requires explicit approval")
