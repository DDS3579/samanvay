"""S-19 weather provider, validation, cache and feature derivation."""

from backend.app.weather.open_meteo import (
    HourlyWeather,
    OpenMeteoProvider,
    WeatherForecastData,
    WeatherProviderError,
    normalize_open_meteo_payload,
    validate_coordinates,
)
from backend.app.weather.service import (
    WeatherService,
    derive_six_hour_rain,
)

__all__ = [
    "HourlyWeather",
    "OpenMeteoProvider",
    "WeatherForecastData",
    "WeatherProviderError",
    "WeatherService",
    "derive_six_hour_rain",
    "normalize_open_meteo_payload",
    "validate_coordinates",
]
