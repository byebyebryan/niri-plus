"""Project one native observation into the lists in the picker."""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Availability, InventorySnapshot, TargetRef, TargetSnapshot, Utility


SAVED = TargetRef("saved-networks", "wifi")


@dataclass(frozen=True, slots=True)
class PickerInventory:
    main: tuple[TargetSnapshot, ...]
    saved: tuple[TargetSnapshot, ...] = ()
    saved_search: str = ""
    discovery: dict[TargetRef, TargetRef] = field(default_factory=dict)

    @classmethod
    def from_snapshot(cls, inventory: InventorySnapshot) -> PickerInventory:
        entries = inventory.entries
        if inventory.utility == Utility.NETWORK:
            saved = tuple(t for t in entries if t.ref.kind == "wifi-profile")
            if saved:
                hidden = {t.ref: t for t in saved if t.availability != Availability.AVAILABLE and not t.active}
                main = [t for t in entries if t.ref not in hidden]
                # Rofi bounds each row's search metadata. Keep profile names and
                # SSIDs intact across the individual model terms' 512-char limit.
                terms = dict.fromkeys(term for t in hidden.values() for term in (t.title, *t.filter_terms))
                group = TargetSnapshot(
                    SAVED, "Saved networks", f"{len(hidden)} unavailable" if hidden else "View all profiles",
                    Availability.AVAILABLE, inventory.revision,
                    status=f"{len(saved)} Wi-Fi {'entry' if len(saved) == 1 else 'entries'}",
                )
                main.insert(min(4, len(main)), group)
                return cls(tuple(main), saved, " ".join(terms)[:8192])
        if inventory.utility == Utility.BLUETOOTH:
            shortcuts = []
            discovery = {}
            for adapter in entries:
                if (adapter.ref.kind != "bluetooth-adapter" or adapter.state.get("powered") is not True
                        or adapter.availability != Availability.AVAILABLE):
                    continue
                name = str(adapter.state.get("adapter") or adapter.title)
                ref = TargetRef("find-devices", adapter.ref.stable_id)
                discovery[ref] = adapter.ref
                shortcuts.append(TargetSnapshot(
                    ref, f"Find devices · {name}", "Up to 20 seconds", Availability.AVAILABLE,
                    adapter.revision, status="Search nearby", filter_terms=("scan", "discover", "pair", name),
                ))
            # Keep the first results and current devices above discovery.
            index = min(2, sum(t.active or t.state.get("paired") is False for t in entries))
            # Rofi can focus row zero on restart, including after forgetting
            # the last device. Keep an ordinary entry ahead of Find devices.
            if entries:
                index = max(1, index)
            return cls((*entries[:index], *shortcuts, *entries[index:]), discovery=discovery)
        return cls(entries)
