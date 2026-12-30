"""Set the cooker up from its address and miIO token."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .const import DOMAIN, SUPPORTED_MODELS
from .miio import MiioDevice, MiioError

_LOGGER = logging.getLogger(__name__)

# Seconds to wait before each try at a new address. Home Assistant reports an address when the cooker asks for it, which
# can be before the cooker is on it, and reports it only once, so one try isn't enough to turn it down.
NEW_ADDRESS_TRIES = (0, 5, 10)

SCHEMA = vol.Schema({vol.Required(CONF_HOST): str, vol.Required(CONF_TOKEN): str})


class TokitConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    _host: str | None = None

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """The cooker was seen on the network. One already set up has its address updated, once it answers there."""
        mac = format_mac(discovery_info.macaddress)
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, mac)
        # While a wrong address is being tried the right one can turn up, and it mustn't be dropped as "in progress".
        await self.async_set_unique_id(mac, raise_on_progress=entry is None)
        if entry is not None:
            # An entry the user chose to ignore has no token to ask with, and no address to keep.
            if CONF_TOKEN not in entry.data or entry.data.get(CONF_HOST) == discovery_info.ip:
                return self.async_abort(reason="already_configured")
            if problem := await self._async_problem_at(discovery_info.ip, entry):
                _LOGGER.warning(
                    "Keeping the cooker's address %s: it was reported at %s, but %s",
                    entry.data[CONF_HOST], discovery_info.ip, problem,
                )
                return self.async_abort(reason="already_configured")
            self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.ip})
        self._host = discovery_info.ip
        return await self.async_step_user()

    async def _async_problem_at(self, host: str, entry: ConfigEntry) -> str | None:
        """Why this address can't be the entry's cooker, or None when that cooker answered there."""
        problem = None
        for delay in NEW_ADDRESS_TRIES:
            await asyncio.sleep(delay)
            try:
                info = await self.hass.async_add_executor_job(MiioDevice(host, entry.data[CONF_TOKEN]).info)
            except MiioError as err:
                problem = str(err)
                continue
            if isinstance(info, dict) and format_mac(str(info.get("mac"))) == entry.unique_id:
                return None
            return "what answered there isn't this cooker"
        return problem

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A new token or address for a cooker that's already set up."""
        self._host = self._get_reconfigure_entry().data[CONF_HOST]
        return await self.async_step_user()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = self._host = user_input[CONF_HOST].strip()
            token = user_input[CONF_TOKEN].strip().lower()
            if not re.fullmatch(r"[0-9a-f]{32}", token):
                errors[CONF_TOKEN] = "invalid_token"
            else:
                try:
                    info = await self.hass.async_add_executor_job(MiioDevice(host, token).info)
                except MiioError:
                    errors["base"] = "cannot_connect"
                else:
                    if info.get("model") not in SUPPORTED_MODELS:
                        return self.async_abort(
                            reason="unsupported_model", description_placeholders={"model": str(info.get("model"))}
                        )
                    data = {CONF_HOST: host, CONF_TOKEN: token}
                    # Someone filling in the form wins over a found cooker's card still waiting for its token.
                    await self.async_set_unique_id(format_mac(info["mac"]), raise_on_progress=False)
                    if self.source == SOURCE_RECONFIGURE:
                        self._abort_if_unique_id_mismatch(reason="wrong_device")
                        return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=data)
                    self._abort_if_unique_id_configured(updates=data)
                    return self.async_create_entry(title="TOKIT Induction Cooker", data=data)
        schema = self.add_suggested_values_to_schema(SCHEMA, {CONF_HOST: self._host})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
