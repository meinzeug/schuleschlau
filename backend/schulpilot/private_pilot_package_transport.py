"""Invocation-local ticket for the fixed, source-probe Math transport."""
from copy import deepcopy
from dataclasses import dataclass, field

from .model_routing import policy_hash
from .package_mixed_fraction_plan import REVISION
from .package_prepared_graphics import _digest
from .private_pilot_package_dispatch import (
    PackageDispatch,
    claim_dispatch,
    lock_dispatch_result,
    ready_to_send,
)
from .private_pilot_package_selection import PackageSelection
from .private_pilot_package_wire import wire_digest
from .provider_receipts import request_receipt


@dataclass
class PackageTransport:
    selected: PackageSelection
    _used: bool = field(default=False, init=False)
    _dispatch: PackageDispatch | None = field(default=None, init=False)
    _receipt: dict | None = field(default=None, init=False)

    def supports(self, probe):
        """Recognize only the internal proof of this exact mixed-number source."""
        if not isinstance(probe, dict) or probe.get("revision") != REVISION:
            return False
        binding = self.selected.scope.binding
        try:
            return (probe.get("package_plan_digest") == binding.plan_digest
                    and probe.get("source") == [binding.source.material_id, binding.source.revision, "p1"]
                    and probe.get("digest") == _digest({key: value for key, value in probe.items() if key != "digest"}))
        except (TypeError, ValueError):
            return False

    def permit(self, prepared, *, probe, url, body, cache_header, quote):
        """Validate the actual envelope and book exactly once before HTTP."""
        if self._used:
            return False
        self._used = True
        if not self.supports(probe) or wire_digest(prepared, url, body, cache_header=cache_header) is None:
            return False
        ticket = claim_dispatch(self.selected, prepared, quote=quote)
        if ticket is None or not ready_to_send(ticket, prepared):
            return False
        schema = body["response_format"]["json_schema"]["schema"]
        self._receipt = {**request_receipt("openrouter", body, schema), "cost_preflight": deepcopy(quote)}
        self._dispatch = ticket
        return True

    def publication_allowed(self, db, prepared, result):
        """Verify the same paid response in the result transaction, before settle."""
        ticket, receipt = self._dispatch, self._receipt
        if ticket is None or receipt is None or result is None:
            return False
        metrics = result.telemetry
        if (result.cost_source != "reported" or type(result.cost_micros) is not int
                or not 0 <= result.cost_micros <= ticket.route.reserve_micros
                or not isinstance(metrics, dict) or not metrics.get("generation_id")
                or metrics.get("finish_reason") != "stop" or metrics.get("actual_model") != receipt["model"]
                or str(metrics.get("upstream", "")).casefold() != receipt["upstreams"][0].casefold()):
            return False
        try:
            if policy_hash(result.request_receipt) != policy_hash(receipt):
                return False
        except (TypeError, ValueError):
            return False
        return lock_dispatch_result(db, ticket, prepared)
