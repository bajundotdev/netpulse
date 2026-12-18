import logging
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError

from app.domain.interfaces import IfSample, IfState, diff_states
from app.domain.models import CheckType
from app.infra.interface_repo import InterfaceRepository
from app.services.events import RunDb

log = logging.getLogger(__name__)


def _is_interfaces(result: dict) -> bool:
    try:
        return CheckType(result.get("type")) is CheckType.SNMP_IF
    except ValueError:
        return False


class InterfaceRecorder:
    """Turns the 5 s interfaces check into stored interface states and a change log.

    Writes only on first sight of a device, a status change or a changed set of
    interfaces. A device's first observation after `load()` found stored states for it is
    compared with them and any change is noted as having happened while NetPulse was stopped.
    """

    def __init__(
        self,
        repo: InterfaceRepository,
        run: RunDb,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repo
        self._run = run
        self._clock = clock
        self._states: dict[int, dict[int, IfState]] = {}
        self._restored: set[int] = set()

    async def load(self) -> None:
        self._states = await self._run(self._repo.load_states)
        self._restored = set(self._states)

    async def handle(self, payload: dict) -> None:
        for result in payload.get("results", ()):
            if _is_interfaces(result) and isinstance(result.get("value"), dict):
                await self._observe(payload["device_id"], result["value"])

    async def _observe(self, device_id: int, value: dict) -> None:
        observed = {int(i): (v["name"], v["status"]) for i, v in value.items()}
        now = self._clock()
        first = device_id not in self._states
        prev = self._states.get(device_id, {})
        states, changes = diff_states(prev, observed, now, device_id in self._restored)
        statuses_same = not changes and prev.keys() == states.keys()
        if not first and statuses_same:
            self._states[device_id] = states
            self._restored.discard(device_id)
            return
        try:
            await self._run(self._repo.record_observation, device_id, states, changes, now)
        except IntegrityError:
            log.debug("device %s is gone; dropping its interface state", device_id)
            self._states.pop(device_id, None)
            self._restored.discard(device_id)
            return
        self._states[device_id] = states
        self._restored.discard(device_id)

    async def record_samples(self, device_id: int, samples: list[IfSample], meta: dict) -> None:
        await self._run(self._repo.add_samples, device_id, samples, meta)
