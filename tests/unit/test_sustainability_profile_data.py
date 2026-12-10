from datetime import date, datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.services import sustainability_service


def _legacy_checkin(month: int, payload: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        period_start=date(2027, month, 1),
        period_end=date(2027, month, 28),
        created_at=datetime(2027, month, 1, tzinfo=timezone.utc),
        activity_data=[{"record_type": sustainability_service.MONTHLY_CHECKIN_TYPE, "payload": payload}],
        domain_results={},
        coverage_status="partial",
    )


def test_legacy_checkins_without_optional_fields_are_readable_by_profile_services(monkeypatch):
    records = [
        _legacy_checkin(2, {"answers": {"electricity": {"status": "provided", "quantity": "10", "unit": "kWh"}}}),
        _legacy_checkin(1, {"answers": {"electricity": {"status": "provided", "quantity": "12", "unit": "kWh"}}}),
    ]
    monkeypatch.setattr(sustainability_service, "list_sustainability_records", lambda *_args: records)

    checkins = sustainability_service.list_monthly_checkins(None, SimpleNamespace(id=uuid4()))
    comparison = sustainability_service.compare_monthly_checkins(None, SimpleNamespace(id=uuid4()))

    assert checkins[0]["answers"]["electricity"]["quantity"] == "10"
    assert checkins[0]["recommendation_statuses"] == {}
    assert checkins[0]["implementation_frequency"] is None
    assert checkins[0]["obstacles"] is None
    assert checkins[0]["progress_notes"] is None
    assert comparison["status"] == "compared"
    assert comparison["comparisons"]["electricity"]["status"] == "compared"
    for category in ("transportation", "water", "waste"):
        assert comparison["comparisons"][category]["status"] == "missing_data"


def test_empty_legacy_checkin_payload_is_treated_as_missing_not_zero(monkeypatch):
    records = [_legacy_checkin(2, {}), _legacy_checkin(1, {})]
    monkeypatch.setattr(sustainability_service, "list_sustainability_records", lambda *_args: records)

    comparison = sustainability_service.compare_monthly_checkins(None, SimpleNamespace(id=uuid4()))

    assert comparison["status"] == "compared"
    assert all(
        comparison["comparisons"][category]["status"] == "missing_data"
        for category in ("electricity", "transportation", "water", "waste")
    )
