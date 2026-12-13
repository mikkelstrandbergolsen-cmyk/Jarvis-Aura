"""
Shelly smart plug via the official Shelly Cloud Control API (v1 endpoints, works for Gen1 and Gen2+ plugs).

Power-on works because the PC's BIOS is set to "Restore on AC Power Loss = Power On":
when the socket goes from off to on, the PC boots.

SAFETY: cutting power to a running PC can corrupt the SSD. Jarvis therefore only switches the
plug OFF when the measured draw is below PC_ON_WATTS (i.e. the PC is already shut down).
"""
from __future__ import annotations

import httpx

import config


class SmartPlug:
    def __init__(self, device_id: str | None = None, channel: int | None = None):
        self.device_id = config.SHELLY_DEVICE_ID if device_id is None else device_id
        self.channel = config.SHELLY_CHANNEL if channel is None else channel

    @property
    def configured(self) -> bool:
        return bool(config.SHELLY_SERVER and config.SHELLY_AUTH_KEY and self.device_id)

    async def _post(self, path: str, **data) -> dict:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(f"https://{config.SHELLY_SERVER}/{path}",
                             data={"id": self.device_id, "auth_key": config.SHELLY_AUTH_KEY, **data})
        body = r.json()
        if not body.get("isok"):
            raise RuntimeError(f"Shelly: {body.get('errors') or r.status_code}")
        return body.get("data", {})

    async def status(self) -> dict:
        """{"online": bool|None, "on": bool|None, "power_w": float|None}. None = could not determine."""
        data = await self._post("device/status")
        st = data.get("device_status", {})
        ch = self.channel
        on = power = None
        if isinstance(st.get("relays"), list) and len(st["relays"]) > ch:      # Gen1
            on = st["relays"][ch].get("ison")
            meters = st.get("meters") or []
            if len(meters) > ch:
                power = meters[ch].get("power")
        elif isinstance(st.get(f"switch:{ch}"), dict):                           # Gen2+
            sw = st[f"switch:{ch}"]
            on, power = sw.get("output"), sw.get("apower")
        return {"online": data.get("online"), "on": on, "power_w": None if power is None else float(power)}

    async def set(self, on: bool) -> None:
        await self._post("device/relay/control", channel=self.channel, turn="on" if on else "off")

    async def safe_off(self) -> tuple[bool, str]:
        st = await self.status()
        if st["power_w"] is None:
            return False, "Kan ikke lese strømforbruket – lar pluggen stå på."
        if st["power_w"] >= config.PC_ON_WATTS:
            return False, f"PC-en trekker fortsatt {st['power_w']:.0f} W – kutter IKKE strømmen."
        if st["on"]:
            await self.set(False)
        return True, "Pluggen er slått av."
