"""SIMULATED registry and bank lookups.

The answers come from data/simulated.json. A real version would call a licensed
verification service with the same four functions; nothing else would change.
"""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "simulated.json"


class LookupUnavailable(Exception):
    """Our side failed. Never the vendor's fault."""


class SimulatedLookups:
    simulated = True

    def __init__(self, data: dict | None = None, down: set[str] | None = None):
        self.data = data if data is not None else json.loads(DATA.read_text("utf-8"))
        self.down = down if down is not None else set()

    def _get(self, table: str, key: str) -> dict | None:
        if table in self.down:
            raise LookupUnavailable(table)
        return self.data.get(table, {}).get(key)

    def gst(self, gstin: str) -> dict | None:
        """status, legal_name, trade_name, activities"""
        return self._get("gst", gstin)

    def company(self, number: str) -> dict | None:
        """status, legal_name, directors, activities"""
        return self._get("company", number)

    def udyam(self, number: str) -> dict | None:
        """status, enterprise_name, owner_name, activities"""
        return self._get("udyam", number)

    def bank(self, ifsc: str, account_number: str) -> dict | None:
        """Penny drop: the name the bank holds for this account."""
        return self._get("bank", f"{ifsc}:{account_number}")
