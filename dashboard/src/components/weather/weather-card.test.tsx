import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { WeatherCard } from "@/components/weather/weather-card";
import { isWeatherData } from "@/lib/guards";
import type { WeatherData, WeatherHourly, WeatherInsight, WeatherIntelligenceData } from "@/lib/types";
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

function weatherInsight(overrides: Partial<WeatherInsight> = {}): WeatherInsight {
  const now = Math.floor(Date.now() / 1000);
  return {
    id: "wi-rain-1",
    type: "rainfall_opportunity",
    severity: "medium",
    created_at: now,
    valid_from: now,
    valid_until: now + 3600,
    expires_at: now + 3600,
    location: { name: "Project site", latitude: 27.7172, longitude: 85.324 },
    supporting_timestamps: [START, START + 3600],
    evidence: { max_probability_pct: 78, expected_precipitation_mm: 4.2 },
    units: { max_probability_pct: "%", expected_precipitation_mm: "mm" },
    source: "Open-Meteo",
    provider: "open-meteo",
    provenance: "LIVE",
    simulated: false,
    freshness: { status: "LIVE", data_state: "live", forecast_created_at: START },
    confidence: { status: "evidence_based", percentage: null },
    evidence_quality: "valid",
    summary: "Rainfall is forecast within the next six hours. A forecast is not confirmed rainfall.",
    reason_codes: ["rain_expected_6h"],
    status: "active",
    ...overrides,
  };
}

function weatherIntelligence(
  overrides: Partial<WeatherIntelligenceData> = {},
): WeatherIntelligenceData {
  return {
    available: true,
    status: "available",
    reason: null,
    provider: "open-meteo",
    source: "Open-Meteo",
    simulated: false,
    provenance: "LIVE",
    freshness: { status: "LIVE", data_state: "live", forecast_created_at: START },
    provider_issue: null,
    rainfall: {
      available: true,
      outlook: "forecast",
      reason: null,
      max_probability_6h_pct: 78,
      expected_precipitation_6h_mm: 4.2,
      expected_precipitation_12h_mm: 8.4,
      expected_precipitation_24h_mm: 11.0,
      rainfall_window: {
        available: true,
        start: START,
        start_iso: "2026-01-01T12:00",
        end: START + 7200,
        end_iso: "2026-01-01T14:00",
      },
    },
    temperature: {
      available: true,
      current_c: 24.1,
      expected_6h_c: 25.2,
      expected_12h_c: 27.0,
      daily_min_c: 20.0,
      daily_max_c: 29.0,
      trend_6h_c: 4.5,
      trend_direction: "rising",
      heat_conditions: false,
      heat_threshold_c: 35,
      heat_window_max_c: 29,
    },
    insights: [weatherInsight()],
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

  it("renders weather intelligence outlook, expected mm, temperature trend, window, source and insights", () => {
    const now = Math.floor(Date.now() / 1000);
    const expired = weatherInsight({
      id: "wi-expired",
      summary: "Expired insight should not be shown.",
      valid_until: now - 10,
    });
    const duplicate = weatherInsight();
    const intelligence = weatherIntelligence({
      insights: [weatherInsight(), duplicate, expired],
    });
    useWeatherStore.getState().applyWeather(
      weatherData({ weather_intelligence: intelligence, insights: intelligence.insights }),
    );
    renderWithProviders(<WeatherCard />);

    expect(screen.getByTestId("weather-intelligence")).toBeInTheDocument();
    expect(screen.getByText("Weather intelligence")).toBeInTheDocument();
    expect(screen.getByTestId("weather-rain-outlook")).toHaveTextContent("Rainfall forecast");
    expect(screen.getByTestId("weather-max-probability-6h")).toHaveTextContent("78 %");
    expect(screen.getAllByText("4.2 mm").length).toBeGreaterThan(0);
    expect(screen.getByText("8.4 mm")).toBeInTheDocument();
    expect(screen.getByText("11.0 mm")).toBeInTheDocument();
    expect(screen.getByTestId("weather-temperature-trend")).toHaveTextContent("Rising");
    expect(screen.getByTestId("weather-next-window")).toHaveTextContent("2026-01-01T12:00");
    expect(screen.getByTestId("weather-intelligence-source")).toHaveTextContent("Open-Meteo");
    expect(screen.getAllByTestId(/weather-insight-wi-rain-1/)).toHaveLength(1);
    expect(screen.getByText(/Rainfall is forecast within the next six hours/)).toBeInTheDocument();
    expect(screen.queryByText("Expired insight should not be shown.")).toBeNull();
  });

  it("shows provider failures separately from weather risks and translates weather intelligence", () => {
    const now = Math.floor(Date.now() / 1000);
    const intelligence = weatherIntelligence({
      available: false,
      status: "unavailable",
      reason: "PROVIDER_FAILURE",
      insights: [],
      provider_issue: {
        type: "provider_failure",
        category: "provider_issue",
        severity: "info",
        summary: "Weather provider failure: no valid forecast is available.",
        provider: "open-meteo",
        provider_status: "ERROR",
        reason: "PROVIDER_FAILURE",
        is_weather_risk: false,
      },
    });
    useWeatherStore.getState().applyWeather(
      weatherData({ weather_intelligence: intelligence, insights: [] }),
    );
    const { rerender } = renderWithProviders(<WeatherCard />);
    expect(screen.getByTestId("weather-provider-issue")).toHaveTextContent(
      "Weather provider failure: no valid forecast is available.",
    );
    expect(screen.getByTestId("weather-intelligence-unavailable")).toBeInTheDocument();
    expect(screen.queryByTestId(/weather-insight-/)).toBeNull();

    useUiStore.setState({ lang: "ne" });
    useWeatherStore.getState().applyWeather(
      weatherData({
        weather_intelligence: weatherIntelligence({ insights: [weatherInsight()] }),
        insights: [weatherInsight()],
      }),
    );
    rerender(<WeatherCard />);
    expect(screen.getByText("मौसम बौद्धिकता")).toBeInTheDocument();
    expect(screen.getByTestId("weather-rain-outlook")).toHaveTextContent("वर्षा पूर्वानुमान");
    void now;
  });

  it("deduplicates, expires and clears insights when a new forecast replaces them", () => {
    const now = Math.floor(Date.now() / 1000);
    const first = weatherInsight({ id: "wi-a", valid_until: now + 100 });
    const second = weatherInsight({ id: "wi-b", type: "low_rainfall_outlook", valid_until: now + 200 });
    useWeatherStore.getState().applyWeather(
      weatherData({ weather_intelligence: weatherIntelligence({ insights: [first, first, second] }) }),
    );
    expect(useWeatherStore.getState().insights.map((item) => item.id)).toEqual(["wi-a", "wi-b"]);
    useWeatherStore.getState().pruneExpiredInsights(now + 150);
    expect(useWeatherStore.getState().insights.map((item) => item.id)).toEqual(["wi-b"]);
    useWeatherStore.getState().applyWeather(weatherData({ weather_intelligence: weatherIntelligence({ insights: [] }) }));
    expect(useWeatherStore.getState().insights).toEqual([]);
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
