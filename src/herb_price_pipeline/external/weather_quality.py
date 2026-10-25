from __future__ import annotations


WEATHER_VALUE_FIELDS = (
    "temperature_mean_c",
    "temperature_max_c",
    "temperature_min_c",
    "precipitation_mm",
    "relative_humidity_pct",
    "wind_speed_m_s",
    "solar_radiation_kwh_m2_day",
)

# Deliberately broad provider/sanity bounds shared by collection and feature
# generation. The NASA POWER Manager API publishes PRECTOTCORR in mm/day with
# a source range of 0..12,000 for the AG daily product:
# https://power.larc.nasa.gov/api/system/manager/parameters
WEATHER_VALUE_BOUNDS = {
    "temperature_mean_c": (-100.0, 70.0),
    "temperature_max_c": (-100.0, 70.0),
    "temperature_min_c": (-100.0, 70.0),
    "precipitation_mm": (0.0, 12000.0),
    "relative_humidity_pct": (0.0, 100.0),
    "wind_speed_m_s": (0.0, 100.0),
    "solar_radiation_kwh_m2_day": (0.0, 15.0),
}

TEMPERATURE_ORDER_TOLERANCE = 1e-9


def temperature_order_is_invalid(
    minimum: float | None,
    mean: float | None,
    maximum: float | None,
) -> bool:
    return (
        minimum is not None
        and mean is not None
        and minimum - TEMPERATURE_ORDER_TOLERANCE > mean
    ) or (
        mean is not None
        and maximum is not None
        and mean - TEMPERATURE_ORDER_TOLERANCE > maximum
    ) or (
        minimum is not None
        and maximum is not None
        and minimum - TEMPERATURE_ORDER_TOLERANCE > maximum
    )
