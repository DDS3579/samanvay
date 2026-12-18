import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { WeatherCard } from "@/components/weather/weather-card";
import { isWeatherData } from "@/lib/guards";
import type { WeatherData, WeatherHourly } from "@/lib/types";
import { useUiStore } from "@/store/useUiStore";
import { useWeatherStore } from "@/store/useWeatherStore";
import { renderWithProviders, resetUiStore } from "@/test/render";

const START = 1767268800;

function hourly(index: number): WeatherHourly {
  return {
    timestamp: START + index * 3600,
    timestamp_iso: new Date((START + index * 3600) * 1000).toISOString(),
    time_local: `2026-01-01T${String(12 + index).padStart(2, "0")}:00`,
    temperature_c: 22.5 - index,
    precipitation_probability_pct: 20 + index * 10,
    precipitation_mm: 0.5 + index * 0.2,
  };
}

function weatherData(overrides: Partial<WeatherData> = {}): WeatherData {
  const periods = [0, 1, 2, 3, 4, 5].map(hourly);
  return {
    provider: "open-meteo",
    enabled: true,
    location: { name: "Project site", timezone: "Asia/Kathmandu" },
    coordinates: {
      latitude: 27.7172,
      longitude: 85.324,
      requested_latitude: 27.7172,
      requested_longitude: 85.324,
    },
    latitude: 27.7172,
    longitude: 85.324,
    timezone: "Asia/Kathmandu",
    timezone_abbreviation: "+0545",
    utc_offset_seconds: 20700,
    provider_status: "LIVE",
    status: "LIVE",
    cache_age_s: 12,
    cache_ttl_s: 1800,
    stale_after_s: 7200,
    last_successful_fetch: START,
    last_attempted_fetch: START,
    error_reason: null,
    error_category: null,
    error_message: null,
    hourly: periods,
    current: periods[0],
    derived_rain_feature: {
      available: true,
      value: 70,
      unit: "%",
      aggregation: "max",
      method: "max_hourly_precipitation_probability",
      window_hours: 6,
      periods,
      source: "open-meteo (Project site)",
      provider: "open-meteo",
      forecast_created_at: START,
      freshness: "LIVE",
      status: "LIVE",
      stale: false,
      reason: null,
    },
    feature: {
      available: true,
      value: 70,
      unit: "%",
      aggregation: "max",
      method: "max_hourly_precipitation_probability",
      window_hours: 6,
      periods,
      source: "open-meteo (Project site)",
      provider: "open-meteo",
      forecast_created_at: START,
      freshness: "LIVE",
      status: "LIVE",
      stale: false,
      reason: null,
    },
    attribution: "Weather data: Open-Meteo",
    source: "Open-Meteo",
    simulated: false,
    generated_at: START,
    ...overrides,
  };
}

describe("WeatherCard", () => {
  beforeEach(() => {
    resetUiStore();
    useUiStore.setState({ lang: "en" });
    useWeatherStore.getState().reset();
  });

  it("validates weather payloads and rejects malformed hourly data", () => {
    expect(isWeatherData(weatherData())).toBe(true);
    expect(isWeatherData(weatherData({ status: 3 as unknown as string }))).toBe(false);
    const broken = weatherData();
    broken.hourly = [{ timestamp: "bad" } as unknown as WeatherHourly];
    expect(isWeatherData(broken)).toBe(false);
  });

  it("shows live status, six-hour max, expected mm and attribution", () => {
    useWeatherStore.getState().applyWeather(weatherData());
    renderWithProviders(<WeatherCard />);
    expect(screen.getByText("Live weather data from Open-Meteo.")).toBeInTheDocument();
    expect(screen.getByText("Project site")).toBeInTheDocument();
    expect(screen.getByText("Six-hour rain chance")).toBeInTheDocument();
    expect(screen.getAllByText("70%").length).toBeGreaterThan(0);
    // Sum of 0.5 + 0.7 + 0.9 + 1.1 + 1.3 + 1.5 = 6.0 mm.
    expect(screen.getByText("6.0 mm")).toBeInTheDocument();
    expect(screen.getByText("Weather data: Open-Meteo")).toBeInTheDocument();
    expect(screen.queryByText("Stale weather forecast — not used for irrigation decisions.")).toBeNull();
  });

  it("never presents a cached or stale forecast as live", () => {
    const base = weatherData();
    useWeatherStore.getState().applyWeather(
      weatherData({
        status: "CACHED",
        provider_status: "CACHED",
        error_reason: "HTTP_ERROR",
        derived_rain_feature: { ...base.derived_rain_feature, status: "CACHED", freshness: "CACHED" },
      }),
    );
    const { rerender } = renderWithProviders(<WeatherCard />);
    expect(screen.getByText("Cached weather forecast — not a live response.")).toBeInTheDocument();
    expect(screen.queryByText("Live weather data from Open-Meteo.")).toBeNull();

    useWeatherStore.getState().applyWeather(
      weatherData({
        status: "STALE",
        provider_status: "STALE",
        error_reason: "CACHE_TOO_OLD",
        derived_rain_feature: {
          ...base.derived_rain_feature,
          available: false,
          value: null,
          stale: true,
          status: "STALE",
          freshness: "STALE",
          reason: "CACHE_TOO_OLD",
        },
      }),
    );
    rerender(<WeatherCard />);
    expect(
      screen.getByText("Stale weather forecast — not used for irrigation decisions."),
    ).toBeInTheDocument();
    expect(screen.getByText(/No forecast feature available/)).toBeInTheDocument();
    expect(screen.queryByText("Live weather data from Open-Meteo.")).toBeNull();
  });

  it("shows unavailable and provider failure states and Nepali text", () => {
    useUiStore.setState({ lang: "ne" });
    useWeatherStore.setState({ phase: "error", weather: null, error: "offline" });
    renderWithProviders(<WeatherCard />);
    expect(screen.getByText("मौसम पूर्वानुमान उपलब्ध छैन।")).toBeInTheDocument();
    expect(screen.getByText("मौसम डेटा लोड गर्न सकिएन।")).toBeInTheDocument();
    expect(screen.getByText("मौसम डेटा: Open-Meteo")).toBeInTheDocument();
  });
});
