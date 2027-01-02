from datetime import datetime
from unittest.mock import AsyncMock, Mock

from homeassistant.components.sensor import (
    ATTR_STATE_CLASS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    UnitOfEnergy,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gridpulse.const import CONF_SENSOR, DOMAIN
from custom_components.gridpulse.sensor import (
    GridPulseSensor,
    GridPulseStrategySensor,
)
from custom_components.gridpulse.battery import GridPulseChargePlanSensor


ENERGY_ATTRIBUTES = {
    ATTR_DEVICE_CLASS: SensorDeviceClass.ENERGY,
    ATTR_STATE_CLASS: SensorStateClass.TOTAL_INCREASING,
    ATTR_UNIT_OF_MEASUREMENT: UnitOfEnergy.KILO_WATT_HOUR,
}


def _sensor(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_SENSOR: "sensor.energy"},
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    sensor = GridPulseSensor(hass, entry)
    sensor._async_save_profile = AsyncMock()
    sensor.async_write_ha_state = Mock()
    return sensor


async def test_hourly_update_records_previous_hour(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    sensor = _sensor(hass)
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 5, 1, 5))

    assert sensor._attributes["profile"]["mon_00"] == 1.0


async def test_midnight_update_records_previous_day_hour(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    sensor = _sensor(hass)
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 6, 0, 5))

    assert sensor._attributes["profile"]["mon_23"] == 1.0
    assert "tue_23" not in sensor._attributes["profile"]


async def test_hourly_update_records_raw_history(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    sensor = _sensor(hass)
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 5, 1, 5))

    record = sensor._attributes["history"][0]
    assert record["timestamp"] == "2026-01-05T01:05:00"
    assert record["source_kwh"] == 11.0
    assert record["interval_kwh"] == 1.0
    assert record["bucket"] == "mon_00"
    assert record["status"] == "recorded"


async def test_hourly_update_excludes_free_event(hass):
    hass.states.async_set("sensor.energy", "11", ENERGY_ATTRIBUTES)
    hass.states.async_set("binary_sensor.free_now", "on")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SENSOR: "sensor.energy",
            "free_now": "binary_sensor.free_now",
        },
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    sensor = GridPulseSensor(hass, entry)
    sensor._async_save_profile = AsyncMock()
    sensor.async_write_ha_state = Mock()
    sensor._attributes["last_energy_kwh"] = 10.0

    await sensor._async_hourly_update(datetime(2026, 1, 5, 1, 5))

    assert sensor._attributes["profile"] == {}
    assert sensor._attributes["sample_counts"] == {}
    assert sensor._attributes["history"][0]["status"] == "excluded_free_event"


async def test_prediction_uses_kwh_hour_as_kw(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {"mon_00": 2.5}

    sensor._recalculate_prediction(datetime(2026, 1, 5, 0, 0))

    assert sensor._attr_native_value == 2.5


def test_full_day_forecast_requires_three_weekly_samples(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {
        f"mon_{hour:02d}": float(hour) / 10
        for hour in range(24)
    }
    sensor._attributes["sample_counts"] = {
        f"mon_{hour:02d}": 3
        for hour in range(24)
    }
    sensor._attributes["sample_counts"]["mon_12"] = 2

    sensor._refresh_forecasts()

    forecast = sensor._attributes["day_forecasts"]["mon"]
    assert forecast["ready_hours"] == 23
    assert forecast["complete"] is False
    assert forecast["hours"]["12"] is None
    assert forecast["hours"]["00"] == 0.0
    assert sensor._attributes["forecast_status"]["minimum_samples"] == 3


def test_complete_day_forecast_is_ready(hass):
    sensor = _sensor(hass)
    sensor._attributes["profile"] = {
        f"mon_{hour:02d}": 1.0
        for hour in range(24)
    }
    sensor._attributes["sample_counts"] = {
        f"mon_{hour:02d}": 3
        for hour in range(24)
    }

    sensor._refresh_forecasts()

    forecast = sensor._attributes["day_forecasts"]["mon"]
    assert forecast["complete"] is True
    assert forecast["ready_hours"] == 24
    assert forecast["total_kwh"] == 24.0
    assert sensor._attributes["forecast_status"]["ready_days"] == ["mon"]


async def test_strategy_sensor_uses_raw_entities(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SENSOR: "sensor.energy",
            "current_rate": "sensor.rate",
            "off_peak": "binary_sensor.off_peak",
            "free_now": "binary_sensor.free_now",
            "soc": "sensor.soc",
            "axle_export": "binary_sensor.axle",
            "manual_charge": "input_boolean.manual",
            "current_strategy": "sensor.current_strategy",
        },
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.rate", "0.10")
    hass.states.async_set("binary_sensor.off_peak", "on")
    hass.states.async_set("binary_sensor.free_now", "on")
    hass.states.async_set("sensor.soc", "50")
    hass.states.async_set("binary_sensor.axle", "off")
    hass.states.async_set("input_boolean.manual", "off")
    hass.states.async_set("sensor.current_strategy", "Self_Consumption")
    sensor = GridPulseStrategySensor(hass, entry)
    sensor.async_write_ha_state = Mock()

    await sensor._async_update_strategy()

    assert sensor._attr_native_value == "Free_Charge"
    assert sensor._attributes["source"] == "raw_entities"


async def test_strategy_sensor_detects_axle_event_in_progress(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SENSOR: "sensor.energy",
            "axle_device": "device-id",
            "soc": "sensor.soc",
        },
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.soc", "50")
    hass.states.async_set(
        "binary_sensor.garage_axle_energy_event_in_progress_2",
        "on",
    )
    sensor = GridPulseStrategySensor(hass, entry)
    sensor._axle_entities = [
        "binary_sensor.garage_axle_energy_event_in_progress_2",
        "sensor.garage_axle_energy_event_type",
    ]
    sensor._axle_export_entity = (
        "binary_sensor.garage_axle_energy_event_in_progress_2"
    )
    sensor.async_write_ha_state = Mock()

    await sensor._async_update_strategy()

    assert sensor._attr_native_value == "Max_Export"
    assert sensor._attributes["axle_export"] is True
    assert sensor._attributes["axle_export_entity"].endswith(
        "event_in_progress_2"
    )


async def test_strategy_sensor_detects_supplier_device_entities(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SENSOR: "sensor.energy",
            "supplier_device": "device-id",
            "soc": "sensor.soc",
        },
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.soc", "50")
    hass.states.async_set("sensor.edf_current_rate", "0.10")
    hass.states.async_set("binary_sensor.edf_off_peak", "on")
    hass.states.async_set("binary_sensor.edf_free_electricity_now", "off")
    hass.states.async_set("calendar.edf_free_electricity_session", "off")
    sensor = GridPulseStrategySensor(hass, entry)
    sensor._supplier_entities = [
        "sensor.edf_current_rate",
        "binary_sensor.edf_off_peak",
        "binary_sensor.edf_free_electricity_now",
        "calendar.edf_free_electricity_session",
    ]
    sensor._supplier_current_rate_entity = "sensor.edf_current_rate"
    sensor._supplier_off_peak_entity = "binary_sensor.edf_off_peak"
    sensor._supplier_free_now_entity = "binary_sensor.edf_free_electricity_now"
    sensor._supplier_free_calendar_entity = (
        "calendar.edf_free_electricity_session"
    )
    sensor.async_write_ha_state = Mock()

    await sensor._async_update_strategy()

    assert sensor._attr_native_value == "Free_Charge"
    assert sensor._attributes["supplier_current_rate_entity"].endswith(
        "current_rate"
    )
    assert sensor._attributes["supplier_off_peak_entity"].endswith("off_peak")


async def test_charge_plan_sensor_creates_24_hour_plan(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SENSOR: "sensor.energy",
            "soc": "sensor.soc",
            "battery_min_soc": "sensor.min_soc",
            "battery_max_soc": "sensor.max_soc",
            "battery_capacity": "sensor.capacity",
            "solar_remaining": "sensor.solar",
            "battery_charge_power": "sensor.charge_power",
            "battery_charge_target": "sensor.charge_target",
        },
        unique_id="sensor.energy",
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.soc", "50")
    hass.states.async_set("sensor.min_soc", "2")
    hass.states.async_set("sensor.max_soc", "100")
    hass.states.async_set("sensor.capacity", "16")
    hass.states.async_set("sensor.solar", "4")
    hass.states.async_set("sensor.charge_power", "3")
    hass.states.async_set("sensor.charge_target", "100")
    sensor = GridPulseChargePlanSensor(hass, entry)
    sensor._recorder_state = Mock(return_value=None)
    sensor.async_write_ha_state = Mock()

    await sensor._async_update_plan(datetime(2027, 1, 2, 14, 0))

    assert sensor._attr_native_value == 50
    assert len(sensor._attributes["hourly_plan"]) == 24
    assert sensor._attributes["status"] == "no_profile"
