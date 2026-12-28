# dbms_sandbox/db_flags.py
"""
CENTRAL SAFETY SWITCHBOARD & CIRCUIT BREAKER FOR JARVIS DBMS.
Every phase has its own manual switch and automatic failure tripwire.
"""
import threading
from datetime import datetime, timezone


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SafetySwitchboard:
    def __init__(self, failure_threshold: int = 3):
        self._lock = threading.Lock()
        self.failure_threshold = max(1, int(failure_threshold))
        self._flags: dict[str, dict] = {
            "ENABLE_DB_PERSISTENCE": {"enabled": True, "failures": 0, "reason": "", "updated_at": _utc_now()},
            "ENABLE_LONG_TERM_MEMORY": {"enabled": True, "failures": 0, "reason": "", "updated_at": _utc_now()},
            "ENABLE_FTS5_SEARCH": {"enabled": True, "failures": 0, "reason": "", "updated_at": _utc_now()},
            "ENABLE_AUTO_EXTRACTOR": {"enabled": True, "failures": 0, "reason": "", "updated_at": _utc_now()},
        }

    def is_enabled(self, flag_name: str) -> bool:
        with self._lock:
            entry = self._flags.get(flag_name)
            return bool(entry and entry["enabled"])

    def set_flag(self, flag_name: str, enabled: bool, reason: str = "manual") -> None:
        with self._lock:
            if flag_name not in self._flags:
                raise KeyError(f"Unknown safety flag: {flag_name}")
            self._flags[flag_name]["enabled"] = bool(enabled)
            self._flags[flag_name]["failures"] = 0
            self._flags[flag_name]["reason"] = reason
            self._flags[flag_name]["updated_at"] = _utc_now()

    def record_success(self, flag_name: str) -> None:
        with self._lock:
            if flag_name in self._flags:
                self._flags[flag_name]["failures"] = 0

    def record_failure(self, flag_name: str, error_msg: str) -> bool:
        """
        Records a subsystem error. Returns True if the circuit breaker just tripped OFF.
        """
        with self._lock:
            entry = self._flags.get(flag_name)
            if not entry:
                return False
            entry["failures"] += 1
            entry["updated_at"] = _utc_now()
            if entry["failures"] >= self.failure_threshold and entry["enabled"]:
                entry["enabled"] = False
                entry["reason"] = f"CIRCUIT_BREAKER_TRIPPED ({entry['failures']}x): {error_msg[:140]}"
                return True
            return False

    def status_report(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self._flags.items()}