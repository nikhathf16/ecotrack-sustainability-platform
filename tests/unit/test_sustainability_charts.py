from app.services.sustainability_service import build_monthly_chart_series


def _record(month, *, electricity=None, transportation=None, water=None, waste=None, coverage="unavailable"):
    def answer(value, unit, activity_code=None):
        return {"status": "provided", "quantity": value, "unit": unit, "activity_code": activity_code}

    return {
        "month_start": f"{month}-01",
        "coverage_status": coverage,
        "answers": {
            "electricity": electricity or {"status": "unknown"},
            "transportation": transportation or {"status": "unknown"},
            "water": water or {"status": "unknown"},
            "waste": waste or {"status": "unknown"},
        },
    }


def test_monthly_chart_series_uses_matching_measured_values_even_without_emissions_coverage():
    records = [
        _record(
            "2026-12",
            electricity={"status": "provided", "quantity": "290", "unit": "kWh"},
            water={"status": "provided", "quantity": "120", "unit": "L"},
            waste={"status": "provided", "quantity": "50", "unit": "kg"},
        ),
        _record(
            "2027-01",
            electricity={"status": "provided", "quantity": "200", "unit": "kWh"},
            water={"status": "provided", "quantity": "90", "unit": "L"},
            waste={"status": "provided", "quantity": "30", "unit": "kg"},
        ),
    ]

    series = build_monthly_chart_series(records)

    assert [(point["month"], point["quantity"], point["unit"]) for point in series["electricity"]] == [
        ("2026-12", "290", "kWh"), ("2027-01", "200", "kWh")
    ]
    assert [(point["month"], point["quantity"], point["unit"]) for point in series["water"]] == [
        ("2026-12", "120", "L"), ("2027-01", "90", "L")
    ]
    assert [(point["month"], point["quantity"], point["unit"]) for point in series["waste"]] == [
        ("2026-12", "50", "kg"), ("2027-01", "30", "kg")
    ]


def test_chart_series_rejects_incompatible_transport_units_and_types():
    records = [
        _record("2026-12", transportation={
            "status": "provided", "quantity": "59.9978", "unit": "passenger_km",
            "activity_code": "transportation.public_intracity_bus_passenger_distance",
        }),
        _record("2027-01", transportation={
            "status": "provided", "quantity": "70", "unit": "vehicle_km",
            "activity_code": "transportation.personal_road_vehicle_distance",
        }),
    ]

    assert build_monthly_chart_series(records)["transportation"] == []


def test_chart_series_does_not_bridge_missing_months_and_keeps_explicit_zero():
    missing_gap = [
        _record("2026-11", water={"status": "provided", "quantity": "10", "unit": "L"}),
        _record("2026-12"),
        _record("2027-01", water={"status": "provided", "quantity": "0", "unit": "L"}),
    ]
    assert build_monthly_chart_series(missing_gap)["water"] == []

    zero_is_measured = [
        _record("2026-12", water={"status": "provided", "quantity": "0", "unit": "L"}),
        _record("2027-01", water={"status": "provided", "quantity": "5", "unit": "L"}),
    ]
    assert [point["quantity"] for point in build_monthly_chart_series(zero_is_measured)["water"]] == ["0", "5"]


def test_chart_series_requires_two_consecutive_periods():
    records = [_record("2027-01", waste={"status": "provided", "quantity": "12", "unit": "kg"})]
    assert build_monthly_chart_series(records)["waste"] == []
