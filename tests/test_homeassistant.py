"""The whole integration set up in a real Home Assistant, talking to the pretend cooker.

    pip install pytest-homeassistant-custom-component
    pytest tests/test_homeassistant.py
"""
from __future__ import annotations

import json
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
import fake_cooker
from fake_cooker import MAC, TOKEN, FakeCooker
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_IGNORE, SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

import custom_components.tokit_induction_cooker as integration
from custom_components.tokit_induction_cooker import config_flow, miio
from custom_components.tokit_induction_cooker.const import DOMAIN
from custom_components.tokit_induction_cooker.diagnostics import async_get_config_entry_diagnostics

UNIQUE = MAC.lower()
ENTRY_DATA = {"host": "127.0.0.1", "token": TOKEN}
NO_NAMES = [{"piid": 20, "value": ""}, {"piid": 19, "value": ""}]


async def _add(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id=UNIQUE, title="TOKIT Induction Cooker")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def _remove(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{UNIQUE}_{key}")
    assert entity_id, f"no {platform} entity for {key}"
    return entity_id


def _device(hass: HomeAssistant, entry: MockConfigEntry) -> dr.DeviceEntry:
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return device


def _state(hass: HomeAssistant, platform: str, key: str) -> str:
    return hass.states.get(_entity_id(hass, platform, key)).state


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_reads_a_cooker_that_is_off(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    assert _state(hass, "sensor", "status") == "off"
    assert _state(hass, "sensor", "temperature") == "22"
    assert _state(hass, "sensor", "power_level") == "0"
    assert _state(hass, "sensor", "fault") == "none"
    assert _state(hass, "binary_sensor", "heating") == "off"
    assert _state(hass, "binary_sensor", "problem") == "off"
    await _remove(hass, entry)


async def test_the_controls_are_there_without_being_enabled_by_hand(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    for platform, key in (
        ("number", "power_level"),
        ("number", "target_temperature"),
        ("button", "stop"),
        ("button", "pause"),
        ("button", "resume"),
        ("switch", "muted"),
    ):
        assert hass.states.get(_entity_id(hass, platform, key)) is not None, key
    await _remove(hass, entry)


async def test_everything_shown_has_its_words(hass: HomeAssistant, cooker: FakeCooker) -> None:
    """Home Assistant shows the bare key of anything the translations leave out."""
    entry = await _add(hass)
    words = json.loads((Path(integration.__file__).parent / "translations" / "en.json").read_text())["entity"]
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert {(item.domain, item.translation_key) for item in entities} == {
        (platform, key) for platform, keys in words.items() for key in keys
    }
    for item in entities:
        mine = words[item.domain][item.translation_key]
        assert set((item.capabilities or {}).get("options", [])) == set(mine.get("state", {})), item.entity_id
    await _remove(hass, entry)


async def test_the_device_is_named_after_what_the_cooker_reports(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    device = _device(hass, entry)
    assert device.model_id == "chunmi.ihcooker.cbhw"
    assert device.sw_version == "2.2.0_0002"
    await _remove(hass, entry)


async def test_select_mode_loads_the_mode_and_does_not_heat(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    await hass.services.async_call(DOMAIN, "select_mode", {"mode": "soup"}, blocking=True)
    await hass.async_block_till_done()
    assert cooker.actions == [(2, 1, [{"piid": 8, "value": 5}])]
    assert _state(hass, "sensor", "status") == "idle"
    assert _state(hass, "sensor", "target_temperature") == "155"
    assert _state(hass, "sensor", "power_level") == "0"
    assert _state(hass, "binary_sensor", "heating") == "off"
    await _remove(hass, entry)


@pytest.mark.parametrize(
    ("mode", "number"), [("hotpot", 1), ("steam_boil", 2), ("stir_fry", 3), ("fry", 4), ("soup", 5)]
)
async def test_each_mode_name_sends_its_own_number(
    hass: HomeAssistant, cooker: FakeCooker, mode: str, number: int
) -> None:
    entry = await _add(hass)
    await hass.services.async_call(DOMAIN, "select_mode", {"mode": mode}, blocking=True)
    assert cooker.actions == [(2, 1, [{"piid": 8, "value": number}])]
    await _remove(hass, entry)


async def test_select_mode_refuses_a_mode_it_does_not_know(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    with pytest.raises(Exception):  # noqa: B017, PT011 - voluptuous refuses it before anything is sent
        await hass.services.async_call(DOMAIN, "select_mode", {"mode": "simmer"}, blocking=True)
    assert cooker.actions == []
    await _remove(hass, entry)


async def test_select_mode_takes_a_device(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    device = _device(hass, entry)
    await hass.services.async_call(DOMAIN, "select_mode", {"mode": "fry", "device_id": device.id}, blocking=True)
    assert cooker.actions == [(2, 1, [{"piid": 8, "value": 4}])]
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "select_mode", {"mode": "fry", "device_id": "nope"}, blocking=True)
    assert len(cooker.actions) == 1
    await _remove(hass, entry)


async def test_select_mode_takes_the_id_a_shared_device_had(hass: HomeAssistant, cooker: FakeCooker) -> None:
    """From 2026.12 a device two integrations share is split, and automations still hold the id it had before."""
    entry = await _add(hass)
    ours = SimpleNamespace(id="ours", composite_device_id="shared")
    with mock.patch.object(integration.dr, "async_entries_for_config_entry", return_value=[ours]):
        for device_id in ("ours", "shared"):
            await hass.services.async_call(
                DOMAIN, "select_mode", {"mode": "fry", "device_id": device_id}, blocking=True)
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(DOMAIN, "select_mode", {"mode": "fry", "device_id": "theirs"}, blocking=True)
    assert len(cooker.actions) == 2
    await _remove(hass, entry)


async def test_power_and_temperature_are_refused_while_it_is_not_cooking(
    hass: HomeAssistant, cooker: FakeCooker
) -> None:
    entry = await _add(hass)
    for key, value in (("power_level", 40), ("target_temperature", 90)):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "number", "set_value", {"entity_id": _entity_id(hass, "number", key), "value": value}, blocking=True
            )
    assert cooker.actions == [], "a number must never be the thing that sends the first command"
    await _remove(hass, entry)


async def test_the_controls_once_someone_has_pressed_start(hass: HomeAssistant, cooker: FakeCooker) -> None:
    cooker.press_start()
    entry = await _add(hass)
    assert _state(hass, "sensor", "status") == "cooking"
    assert _state(hass, "binary_sensor", "heating") == "on"

    async def number(key: str, value: int) -> None:
        await hass.services.async_call(
            "number", "set_value", {"entity_id": _entity_id(hass, "number", key), "value": value}, blocking=True
        )

    async def press(key: str) -> None:
        await hass.services.async_call(
            "button", "press", {"entity_id": _entity_id(hass, "button", key)}, blocking=True
        )

    await number("power_level", 30)
    assert cooker.actions[-1] == (3, 13, [{"piid": 9, "value": 30}, *NO_NAMES])
    assert cooker.props[(3, 9)] == 30

    await number("target_temperature", 80)
    assert cooker.actions[-1] == (3, 14, [{"piid": 8, "value": 80}, *NO_NAMES])
    assert cooker.props[(3, 8)] == 80

    # Each command is read back at once, even straight after another: no refresh by hand here.
    await press("pause")
    assert cooker.actions[-1] == (2, 3, [])
    assert cooker.status == 4
    assert _state(hass, "sensor", "status") == "paused"
    assert _state(hass, "binary_sensor", "heating") == "off"

    await press("resume")
    assert cooker.actions[-1] == (3, 3, NO_NAMES)
    assert cooker.status == 1
    assert _state(hass, "sensor", "status") == "cooking"

    await press("stop")
    assert cooker.actions[-1] == (2, 2, [])
    assert cooker.status == 0
    assert _state(hass, "sensor", "status") == "idle"
    assert _state(hass, "sensor", "power_level") == "0"
    assert len(cooker.actions) == 5
    await _remove(hass, entry)


async def test_the_status_follows_work_status_when_2_1_is_stuck(hass: HomeAssistant, cooker: FakeCooker) -> None:
    # A real cooker with its internet access blocked kept 2.1 at 5 (off) through all of this.
    cooker.status_stuck = True
    entry = await _add(hass)

    async def call(domain: str, service: str, data: dict) -> None:
        await hass.services.async_call(domain, service, data, blocking=True)
        await hass.async_block_till_done()

    await call(DOMAIN, "select_mode", {"mode": "hotpot"})
    assert _state(hass, "sensor", "status") == "idle"
    cooker.press_start()
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "cooking"
    assert _state(hass, "binary_sensor", "heating") == "on"
    await call("number", "set_value", {"entity_id": _entity_id(hass, "number", "power_level"), "value": 30})
    assert cooker.props[(3, 9)] == 30
    await call("button", "press", {"entity_id": _entity_id(hass, "button", "pause")})
    assert _state(hass, "sensor", "status") == "paused"
    await call("button", "press", {"entity_id": _entity_id(hass, "button", "resume")})
    assert _state(hass, "sensor", "status") == "cooking"
    await call("button", "press", {"entity_id": _entity_id(hass, "button", "stop")})
    assert _state(hass, "sensor", "status") == "idle"
    assert cooker.props[(2, 1)] == 5, "the pretend cooker should have kept 2.1 stuck"
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["properties"]["status_reported"] == 5
    await _remove(hass, entry)


async def test_the_field_that_sticks_never_stands_in_for_the_working_status(
    hass: HomeAssistant, cooker: FakeCooker
) -> None:
    # With 2.1 stuck at off, falling back on it would show a cooker that's heating as off.
    cooker.status_stuck = True
    entry = await _add(hass)
    cooker.press_start()
    await _refresh(hass, entry)
    del cooker.props[(3, 3)]  # it answers, but won't give this one
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "cooking", "one missed read keeps the last reading"
    entry.runtime_data._last_answer -= 31
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "unavailable"
    assert _state(hass, "binary_sensor", "heating") == "unavailable"
    await _remove(hass, entry)


async def test_off_isnt_believed_while_the_working_status_says_otherwise(
    hass: HomeAssistant, cooker: FakeCooker
) -> None:
    cooker.status_stuck = True
    entry = await _add(hass)
    cooker.props[(3, 3)] = 13  # a number nobody has seen. Off is 11
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "unknown"
    assert _state(hass, "binary_sensor", "heating") == "unknown"
    # It's still answering, so it can still be stopped.
    assert _state(hass, "binary_sensor", "connected") == "on"
    await hass.services.async_call(
        "button", "press", {"entity_id": _entity_id(hass, "button", "stop")}, blocking=True)
    assert cooker.actions == [(2, 2, [])]
    with pytest.raises(HomeAssistantError, match="cooking or paused"):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": _entity_id(hass, "number", "power_level"), "value": 30}, blocking=True)
    # Anything else 2.1 says is worth having.
    cooker.props[(3, 3)] = 13
    cooker.props[(2, 1)] = 1
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "cooking"
    await _remove(hass, entry)


@pytest.mark.parametrize("work_status", [8, 9, 14, 18])  # error, idle with timer, charging, stopping
async def test_off_will_do_beside_a_working_status_that_isnt_a_cook(
    hass: HomeAssistant, cooker: FakeCooker, work_status: int
) -> None:
    # Unknown here would hide the end of a cook from an automation that waits for cooking to turn into off.
    cooker.props[(3, 3)] = work_status
    entry = await _add(hass)
    assert _state(hass, "sensor", "status") == "off"
    assert _state(hass, "binary_sensor", "heating") == "off"
    await _remove(hass, entry)


async def test_a_fault_it_couldnt_read_isnt_no_fault(hass: HomeAssistant, cooker: FakeCooker) -> None:
    del cooker.props[(2, 2)]
    entry = await _add(hass)
    assert _state(hass, "sensor", "status") == "off"
    assert _state(hass, "sensor", "fault") == "unknown"
    assert _state(hass, "binary_sensor", "problem") == "unknown"
    await _remove(hass, entry)


async def test_one_missed_read_keeps_the_last_reading(hass: HomeAssistant, cooker: FakeCooker) -> None:
    # A real cooker with its internet access blocked rejoined the Wi-Fi about every 15 minutes
    # and missed a read each time.
    cooker.press_start()
    entry = await _add(hass)
    entry.runtime_data.device._timeout = 0.2
    cooker.silent = True
    await _refresh(hass, entry)
    assert entry.runtime_data.last_update_success
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert not report["last_read_worked"], "the entities keep the last reading, but a bug report should say it's an old one"
    assert 0 <= report["seconds_since_last_answer"] < 30
    assert _state(hass, "sensor", "status") == "cooking"
    cooker.silent = False
    await _remove(hass, entry)


async def test_a_cooker_quiet_for_longer_shows_as_unavailable(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    coordinator = entry.runtime_data
    coordinator.device._timeout = 0.2
    cooker.silent = True
    coordinator._last_answer -= 31
    await _refresh(hass, entry)
    assert not coordinator.last_update_success
    assert _state(hass, "sensor", "status") == "unavailable"
    cooker.silent = False
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "off"
    await _remove(hass, entry)


async def test_mute_writes_the_beeper_setting_and_nothing_else(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    switch = _entity_id(hass, "switch", "muted")
    assert hass.states.get(switch).state == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    assert cooker.writes == [((3, 25), True)]
    assert hass.states.get(switch).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    assert cooker.writes == [((3, 25), True), ((3, 25), False)]
    assert hass.states.get(switch).state == "off"
    assert cooker.actions == []
    assert cooker.status == 5, "muting must not wake the cooker"
    await _remove(hass, entry)


async def test_a_write_the_cooker_turns_down_is_an_error(
    hass: HomeAssistant, cooker: FakeCooker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fake_cooker, "WRITABLE", set())
    entry = await _add(hass)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": _entity_id(hass, "switch", "muted")}, blocking=True
        )
    assert _state(hass, "switch", "muted") == "off"
    await _remove(hass, entry)


async def test_an_action_the_cooker_turns_down_is_an_error(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    with pytest.raises(HomeAssistantError):  # nothing to resume: it's off
        await hass.services.async_call(
            "button", "press", {"entity_id": _entity_id(hass, "button", "resume")}, blocking=True
        )
    await _remove(hass, entry)


async def test_the_target_temperature_stops_at_200(hass: HomeAssistant, cooker: FakeCooker) -> None:
    cooker.press_start()
    entry = await _add(hass)
    with pytest.raises(Exception):  # noqa: B017, PT011 - Home Assistant refuses a value outside the range
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": _entity_id(hass, "number", "target_temperature"), "value": 230},
            blocking=True,
        )
    assert cooker.actions == []
    await _remove(hass, entry)


async def test_setup_adds_the_cooker(hass: HomeAssistant, cooker: FakeCooker) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": " 127.0.0.1 ", "token": TOKEN.upper()}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == ENTRY_DATA
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.unique_id == UNIQUE
    assert entry.state is ConfigEntryState.LOADED
    await _remove(hass, entry)


async def test_setup_refuses_a_hob_it_has_not_been_tested_on(
    hass: HomeAssistant, socket_enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with FakeCooker(model="chunmi.ihcooker.v2") as other:
        monkeypatch.setattr(miio, "PORT", other.port)
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "unsupported_model"
        assert other.actions == []
    assert hass.config_entries.async_entries(DOMAIN) == []


async def test_setup_refuses_a_token_that_is_not_a_token(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "token": "not-a-token"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"token": "invalid_token"}


async def test_setup_says_so_when_nothing_answers(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with mock.patch.object(config_flow.MiioDevice, "info", side_effect=miio.MiioError("no reply")):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_the_same_cooker_is_not_added_twice(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    await _remove(hass, entry)


def _reads(cooker: FakeCooker) -> int:
    return sum(1 for request in cooker.requests if request["method"] == "get_properties")


async def test_it_reads_faster_while_cooking_or_paused(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    coordinator = entry.runtime_data
    assert coordinator.update_interval == timedelta(seconds=10)
    cooker.press_start()
    await _refresh(hass, entry)
    assert coordinator.update_interval == timedelta(seconds=5)
    cooker.set_state(fake_cooker.PAUSED, 12)
    await _refresh(hass, entry)
    assert coordinator.update_interval == timedelta(seconds=5)
    cooker.set_state(fake_cooker.IDLE, 1)
    await _refresh(hass, entry)
    assert coordinator.update_interval == timedelta(seconds=10)
    await _remove(hass, entry)


async def test_a_command_is_followed_by_a_second_read(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    before = _reads(cooker)
    await hass.services.async_call(DOMAIN, "select_mode", {"mode": "hotpot"}, blocking=True)
    await hass.async_block_till_done()
    assert _reads(cooker) == before + 1
    # A cooker that only caught up after the first read: the second read still finds it.
    cooker.props[(3, 8)] = 111
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2.5))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _reads(cooker) == before + 2
    assert _state(hass, "sensor", "target_temperature") == "111"
    await _remove(hass, entry)


async def test_a_new_token_goes_in_through_reconfigure(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={"host": "127.0.0.1", "token": "f" * 32}, unique_id=UNIQUE, title="TOKIT Induction Cooker"
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert {key: entry.data[key] for key in ENTRY_DATA} == ENTRY_DATA
    assert entry.state is ConfigEntryState.LOADED
    await _remove(hass, entry)


async def test_reconfigure_refuses_a_different_cooker(hass: HomeAssistant, cooker: FakeCooker) -> None:
    old = {"host": "127.0.0.1", "token": "f" * 32}
    entry = MockConfigEntry(domain=DOMAIN, data=old, unique_id="11:22:33:44:55:66", title="TOKIT Induction Cooker")
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert entry.data == old


def _seen_by_the_router(ip: str) -> DhcpServiceInfo:
    return DhcpServiceInfo(ip=ip, hostname="chunmi-ihcooker-cbhw_mibteeff", macaddress="aabbccddeeff")


async def test_a_cooker_the_router_saw_needs_only_its_token(hass: HomeAssistant, cooker: FakeCooker) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_seen_by_the_router("127.0.0.1")
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    (host_field,) = [key for key in result["data_schema"].schema if key == "host"]
    assert host_field.description == {"suggested_value": "127.0.0.1"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.unique_id == UNIQUE
    await _remove(hass, entry)


async def test_adding_it_by_hand_works_while_a_found_cooker_waits(hass: HomeAssistant, cooker: FakeCooker) -> None:
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_seen_by_the_router("127.0.0.1"))
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], ENTRY_DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result.get("reason")
    await hass.async_block_till_done()
    assert hass.config_entries.flow.async_progress() == [], "the found one should have gone"
    await _remove(hass, result["result"])


async def test_a_cooker_that_moved_has_its_address_updated(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={"host": "127.0.0.9", "token": TOKEN}, unique_id=UNIQUE, title="TOKIT Induction Cooker"
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_seen_by_the_router("127.0.0.1")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert entry.data == ENTRY_DATA


def _moved(hass: HomeAssistant) -> MockConfigEntry:
    """An entry holding an address the cooker isn't at."""
    entry = MockConfigEntry(domain=DOMAIN, data={"host": "127.0.0.9", "token": TOKEN}, unique_id=UNIQUE, title="TOKIT Induction Cooker")
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same tries at a new address, without the waits."""
    monkeypatch.setattr(config_flow, "NEW_ADDRESS_TRIES", (0, 0, 0))
    monkeypatch.setattr(config_flow, "MiioDevice", lambda host, token: miio.MiioDevice(host, token, timeout=0.2, retries=1))


async def _report(hass: HomeAssistant, ip: str) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=_seen_by_the_router(ip)
    )
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "already_configured")
    await hass.async_block_till_done()


def _kept(caplog: pytest.LogCaptureFixture) -> list[str]:
    said = [record.getMessage() for record in caplog.get_records("call")]
    assert not any(TOKEN in text for text in said)
    return [text for text in said if text.startswith("Keeping the cooker's address")]


async def test_an_address_nothing_answers_at_is_refused(
    hass: HomeAssistant, cooker: FakeCooker, impatient: None, caplog: pytest.LogCaptureFixture
) -> None:
    # The cooker still answers where it was, and a wrong address is reported for it.
    entry = await _add(hass)
    before = dict(entry.data)
    with mock.patch.object(hass.config_entries, "async_schedule_reload") as reload:
        await _report(hass, "127.0.0.9")
    assert dict(entry.data) == before
    reload.assert_not_called()
    (line,) = _kept(caplog)
    assert "127.0.0.1" in line and "127.0.0.9" in line
    await _remove(hass, entry)


async def test_an_address_where_another_cooker_answers_is_refused(
    hass: HomeAssistant, cooker: FakeCooker, impatient: None, caplog: pytest.LogCaptureFixture
) -> None:
    entry = _moved(hass)
    cooker.mac = "AA:BB:CC:DD:EE:00"
    await _report(hass, "127.0.0.1")
    assert entry.data["host"] == "127.0.0.9"
    assert len(cooker.requests) == 1, "it answered, so there is nothing to try again for"
    assert len(_kept(caplog)) == 1


async def test_the_address_it_already_has_is_left_alone(
    hass: HomeAssistant, cooker: FakeCooker, caplog: pytest.LogCaptureFixture
) -> None:
    entry = await _add(hass)
    before = dict(entry.data)
    with (
        mock.patch.object(hass.config_entries, "async_schedule_reload") as reload,
        mock.patch.object(config_flow, "MiioDevice") as device,
    ):
        await _report(hass, "127.0.0.1")
    device.assert_not_called()
    reload.assert_not_called()
    assert dict(entry.data) == before
    assert _kept(caplog) == []
    await _remove(hass, entry)


async def test_a_new_address_the_cooker_is_slow_to_answer_at_is_accepted(
    hass: HomeAssistant, cooker: FakeCooker, impatient: None, caplog: pytest.LogCaptureFixture
) -> None:
    entry = _moved(hass)
    device = mock.Mock()
    device.info.side_effect = [miio.MiioError("no reply"), {"mac": MAC}]
    with mock.patch.object(config_flow, "MiioDevice", return_value=device):
        await _report(hass, "127.0.0.1")
    assert entry.data["host"] == "127.0.0.1"
    assert _kept(caplog) == []


async def test_the_right_address_gets_in_while_a_wrong_one_is_being_tried(
    hass: HomeAssistant, cooker: FakeCooker, impatient: None
) -> None:
    entry = _moved(hass)
    trying, done = threading.Event(), threading.Event()

    def device(host: str, token: str) -> mock.Mock:
        def info() -> dict[str, str]:
            if host == "127.0.0.1":
                return {"mac": MAC}
            trying.set()
            done.wait(5)
            raise miio.MiioError("no reply")

        return mock.Mock(info=info)

    with mock.patch.object(config_flow, "MiioDevice", side_effect=device):
        wrong = hass.async_create_task(_report(hass, "127.0.0.8"))
        try:
            assert await hass.async_add_executor_job(trying.wait, 5)
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_DHCP}, data=_seen_by_the_router("127.0.0.1")
            )
            assert result["reason"] == "already_configured"
        finally:
            done.set()
        await wrong
    assert entry.data["host"] == "127.0.0.1"


async def test_an_ignored_cooker_stays_ignored(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={}, unique_id=UNIQUE, source=SOURCE_IGNORE)
    entry.add_to_hass(hass)
    await _report(hass, "127.0.0.1")
    assert dict(entry.data) == {}
    assert cooker.requests == []


async def test_diagnostics_leave_out_the_token_and_the_addresses(hass: HomeAssistant, cooker: FakeCooker) -> None:
    entry = await _add(hass)
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["info"] == {"model": "chunmi.ihcooker.cbhw", "fw_ver": "2.2.0_0002"}
    assert report["properties"]["status"] == 5
    assert 0 <= report["seconds_since_last_answer"] < 60
    text = json.dumps(report).lower()
    assert TOKEN not in text
    assert MAC.lower() not in text
    assert "127.0.0.1" not in text
    assert "pretend-wifi" not in text
    assert "1234567890" not in text
    await _remove(hass, entry)


async def test_a_cooker_switched_off_at_the_wall_still_sets_up(
    hass: HomeAssistant, cooker: FakeCooker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Unplugged, it answers nothing at all. The entry loads anyway, from what the last setup remembered, so it isn't
    # left failing and retrying; the entities are unavailable and Connected is off until it answers.
    entry = await _add(hass)
    assert entry.data["info"]["mac"] == MAC
    sw_version = _device(hass, entry).sw_version
    assert sw_version
    await _remove(hass, entry)
    monkeypatch.setattr(miio.MiioDevice.__init__, "__defaults__", (0.2, 1))
    cooker.silent = True
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    coordinator = entry.runtime_data
    assert _state(hass, "sensor", "status") == "unavailable"
    assert _state(hass, "binary_sensor", "connected") == "off"
    assert _device(hass, entry).sw_version == sw_version
    assert coordinator.update_interval == timedelta(seconds=30)
    cooker.silent = False
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "off"
    assert _state(hass, "binary_sensor", "connected") == "on"
    assert coordinator.update_interval == timedelta(seconds=10)
    await _remove(hass, entry)


async def test_a_cooker_never_seen_still_waits_to_set_up(
    hass: HomeAssistant, cooker: FakeCooker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With nothing remembered there is no device to show, so setup waits for it as before.
    monkeypatch.setattr(miio.MiioDevice.__init__, "__defaults__", (0.2, 1))
    cooker.silent = True
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, unique_id=UNIQUE)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    cooker.silent = False


async def test_an_entry_from_an_older_release_sets_up_while_off_from_its_device(
    hass: HomeAssistant, cooker: FakeCooker, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Older releases didn't remember miIO.info in the entry. The device they made still says what it is.
    entry = await _add(hass)
    sw_version = _device(hass, entry).sw_version
    await _remove(hass, entry)
    hass.config_entries.async_update_entry(entry, data=ENTRY_DATA)
    monkeypatch.setattr(miio.MiioDevice.__init__, "__defaults__", (0.2, 1))
    cooker.silent = True
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert _device(hass, entry).sw_version == sw_version
    assert _state(hass, "binary_sensor", "connected") == "off"
    cooker.silent = False
    await _refresh(hass, entry)
    assert _state(hass, "sensor", "status") == "off"
    await _remove(hass, entry)
