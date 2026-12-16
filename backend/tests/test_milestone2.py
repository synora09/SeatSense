"""Milestone 2 tests: QR generation, lookup, check-in/out, race prevention, and 2-hr expiry."""

from concurrent.futures import ThreadPoolExecutor
import io
import json
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.models import Seat, Student
from app.services.sessions import check_in_with_qr, expire_stale_sessions
from tests.conftest import ControllableClock


def _login_student(client: TestClient, roll_number: str, password: str = "seatsense-demo") -> str:
    resp = client.post(
        "/api/auth/login",
        json={"roll_number": roll_number, "password": password},
    )
    assert resp.status_code == 200
    return resp.json()["access_token"]


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_qr_generation_stability_lookup_and_downloads(client: TestClient) -> None:
    """QR generation must preserve existing tokens and serve valid images and ZIP bundles."""
    gen1 = client.post("/api/qr/generate")
    assert gen1.status_code == 200
    data1 = gen1.json()
    assert data1["total_seats"] == 54
    assert data1["tokens_created"] == 0

    first_seat = data1["seats"][0]
    qr_token = first_seat["qr_token"]

    # Repeating QR generation must never alter existing seat identities/tokens.
    gen2 = client.post("/api/qr/generate")
    assert gen2.status_code == 200
    assert gen2.json()["seats"][0]["qr_token"] == qr_token

    # Lookup via path parameter and query string (including full scan URL).
    lookup_path = client.get(f"/api/qr/lookup/{qr_token}")
    assert lookup_path.status_code == 200
    assert lookup_path.json()["seat_id"] == first_seat["seat_id"]
    assert lookup_path.json()["is_available"] is True

    lookup_url = client.get("/api/qr/lookup", params={"token": first_seat["scan_url"]})
    assert lookup_url.status_code == 200
    assert lookup_url.json()["seat_code"] == first_seat["seat_code"]

    # Invalid QR identifiers must return clean errors.
    assert client.get("/api/qr/lookup/SS-INVALIDTOKEN000").status_code == 404
    assert client.get("/api/qr/lookup", params={"token": "   "}).status_code == 422
    assert client.get("/api/qr/lookup", params={"token": "    "}).status_code == 400

    # Download individual PNG and SVG QR images.
    png_resp = client.get(f"/api/qr/seats/{first_seat['seat_id']}/image?format=png")
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"] == "image/png"
    assert png_resp.content.startswith(b"\x89PNG")

    svg_resp = client.get(f"/api/qr/seats/{first_seat['seat_id']}/image?format=svg")
    assert svg_resp.status_code == 200
    assert "image/svg+xml" in svg_resp.headers["content-type"]
    assert b"<svg" in svg_resp.content

    # Download ZIP archive containing QR images for all 54 configured seats.
    zip_resp = client.get("/api/qr/download-all?format=png")
    assert zip_resp.status_code == 200
    assert zip_resp.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(zip_resp.content), "r") as archive:
        names = archive.namelist()
        assert "qr_manifest.json" in names
        manifest = json.loads(archive.read("qr_manifest.json"))
        assert len(manifest) == 54


def test_checkin_checkout_and_occupancy_updates(
    client: TestClient,
    test_clock: ControllableClock,
) -> None:
    """Verify full check-in, occupancy updates, check-out, and duplicate prevention."""
    token1 = _login_student(client, "2026BCS001")
    token2 = _login_student(client, "2026BCS002")

    seats = client.get("/api/qr/seats").json()["seats"]
    seat_a = seats[0]
    seat_b = seats[1]

    # Check in using the full scan URL format.
    checkin = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat_a["scan_url"]},
        headers=_auth_headers(token1),
    )
    assert checkin.status_code == 201
    session_data = checkin.json()
    assert session_data["status"] == "active"
    assert session_data["seat_code"] == seat_a["seat_code"]
    assert session_data["remaining_seconds"] == 7200

    # Seat, table, room, and overall occupancy must all reflect 1 occupied seat.
    seat_avail = client.get(f"/api/seats/{seat_a['seat_id']}/availability").json()
    assert seat_avail["status"] == "occupied"
    assert seat_avail["is_available"] is False
    assert seat_avail["last_verified_at"] is not None

    table_occ = client.get(f"/api/tables/{seat_a['table_id']}/occupancy").json()
    assert table_occ["occupied_seats"] == 1
    assert table_occ["available_seats"] == table_occ["capacity"] - 1

    overall = client.get("/api/occupancy/summary").json()
    assert overall["occupied_seats"] == 1
    assert overall["available_seats"] == 53

    # Duplicate check-in by the same student on the same seat must fail.
    dup_same = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat_a["qr_token"]},
        headers=_auth_headers(token1),
    )
    assert dup_same.status_code == 409

    # One-active-seat-per-student: same student claiming seat_b must fail.
    dup_other = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat_b["qr_token"]},
        headers=_auth_headers(token1),
    )
    assert dup_other.status_code == 409

    # Another student attempting to claim occupied seat_a must fail.
    stolen = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat_a["qr_token"]},
        headers=_auth_headers(token2),
    )
    assert stolen.status_code == 409

    # Active session & detail retrieval.
    active_resp = client.get("/api/sessions/active", headers=_auth_headers(token1))
    assert active_resp.status_code == 200
    assert active_resp.json()["has_active_session"] is True
    assert active_resp.json()["session"]["id"] == session_data["id"]

    # Another student cannot view student 1's private session details.
    forbidden_detail = client.get(
        f"/api/sessions/{session_data['id']}",
        headers=_auth_headers(token2),
    )
    assert forbidden_detail.status_code == 403

    # Advance 10 minutes and check out.
    test_clock.advance(minutes=10)
    checkout = client.post(
        f"/api/sessions/{session_data['id']}/check-out",
        headers=_auth_headers(token1),
    )
    assert checkout.status_code == 200
    assert checkout.json()["status"] == "completed"
    assert checkout.json()["checked_out_at"] is not None

    # Repeated check-out must be rejected.
    repeat_checkout = client.post(
        f"/api/sessions/{session_data['id']}/check-out",
        headers=_auth_headers(token1),
    )
    assert repeat_checkout.status_code == 409

    # Occupancy must return to 0 occupied / 54 available.
    overall_after = client.get("/api/occupancy/summary").json()
    assert overall_after["occupied_seats"] == 0
    assert overall_after["available_seats"] == 54

    # Student 2 can now claim seat_a cleanly.
    claim_after = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat_a["qr_token"]},
        headers=_auth_headers(token2),
    )
    assert claim_after.status_code == 201


def test_concurrent_checkin_race_condition_allows_only_one_student(
    db_session_factory: sessionmaker,
    test_clock: ControllableClock,
) -> None:
    """Concurrent check-in attempts on the same seat must allow exactly one winner."""
    from app.seed import seed_layout

    setup_db = db_session_factory()
    seed_layout(setup_db)
    seat = setup_db.scalar(select(Seat).order_by(Seat.id))
    s1 = setup_db.scalar(select(Student).where(Student.roll_number == "2026BCS001"))
    s2 = setup_db.scalar(select(Student).where(Student.roll_number == "2026BCS002"))
    assert seat is not None and s1 is not None and s2 is not None
    qr_token = seat.qr_token
    s1_id, s2_id = s1.id, s2.id
    setup_db.close()

    def attempt_claim(student_id: int) -> str:
        local_db = db_session_factory()
        try:
            student = local_db.scalar(select(Student).where(Student.id == student_id))
            assert student is not None
            check_in_with_qr(local_db, student, qr_token, now=test_clock())
            return "claimed"
        except Exception as exc:
            return f"rejected:{getattr(exc, 'status_code', type(exc).__name__)}"
        finally:
            local_db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt_claim, [s1_id, s2_id]))

    assert sorted(results) == ["claimed", "rejected:409"]


def test_reconfirmation_and_two_hour_expiry_auto_release(
    client: TestClient,
    test_clock: ControllableClock,
) -> None:
    """Verify 2-hour reconfirmation extension and automatic expiry release."""
    token1 = _login_student(client, "2026BCS001")
    token2 = _login_student(client, "2026BCS002")
    seat = client.get("/api/qr/seats").json()["seats"][0]

    # T = 0 min: check in (valid until +120 min).
    checkin = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat["qr_token"]},
        headers=_auth_headers(token1),
    )
    assert checkin.status_code == 201
    session_id = checkin.json()["id"]

    # T = +90 min: student reconfirms presence -> extends validity to +210 min.
    test_clock.advance(minutes=90)
    reconfirm = client.post(
        f"/api/sessions/{session_id}/reconfirm",
        json={"qr_token": seat["qr_token"]},
        headers=_auth_headers(token1),
    )
    assert reconfirm.status_code == 200
    assert reconfirm.json()["remaining_seconds"] == 7200

    # T = +150 min (only 60 min since reconfirm): seat must STILL be occupied!
    test_clock.advance(minutes=60)
    still_active = client.get("/api/sessions/active", headers=_auth_headers(token1)).json()
    assert still_active["has_active_session"] is True
    assert still_active["session"]["remaining_seconds"] == 3600
    assert client.get("/api/occupancy/summary").json()["occupied_seats"] == 1

    # T = +211 min (121 min since reconfirm -> past the 2-hour limit): auto-expires!
    test_clock.advance(minutes=61)
    summary_after_expiry = client.get("/api/occupancy/summary").json()
    assert summary_after_expiry["occupied_seats"] == 0
    assert summary_after_expiry["available_seats"] == 54

    # Student 1's active session is now empty, and session status is 'expired'.
    active_after = client.get("/api/sessions/active", headers=_auth_headers(token1)).json()
    assert active_after["has_active_session"] is False

    detail_after = client.get(
        f"/api/sessions/{session_id}",
        headers=_auth_headers(token1),
    ).json()
    assert detail_after["status"] == "expired"

    # Reconfirming or checking out an expired session must fail with 409.
    assert (
        client.post(
            f"/api/sessions/{session_id}/reconfirm",
            headers=_auth_headers(token1),
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/sessions/{session_id}/check-out",
            headers=_auth_headers(token1),
        ).status_code
        == 409
    )

    # Student 2 can now claim the automatically released seat.
    reclaim = client.post(
        "/api/sessions/check-in",
        json={"qr_token": seat["qr_token"]},
        headers=_auth_headers(token2),
    )
    assert reclaim.status_code == 201


def test_direct_background_expiry_reaper_releases_seats(
    db_session_factory: sessionmaker,
    test_clock: ControllableClock,
) -> None:
    """Verify expire_stale_sessions directly releases expired seats."""
    from app.seed import seed_layout

    db = db_session_factory()
    try:
        seed_layout(db)
        seat = db.scalar(select(Seat).order_by(Seat.id))
        student = db.scalar(select(Student).where(Student.roll_number == "2026IMT003"))
        assert seat is not None and student is not None

        check_in_with_qr(db, student, seat.qr_token, now=test_clock())
        db.refresh(seat)
        assert seat.status == "occupied"

        # Before 2 hours: nothing expires.
        test_clock.advance(minutes=119)
        assert expire_stale_sessions(db, now=test_clock()) == 0

        # At +120 minutes: session expires and seat becomes available.
        test_clock.advance(minutes=1)
        released_count = expire_stale_sessions(db, now=test_clock())
        assert released_count == 1
        db.refresh(seat)
        assert seat.status == "available"
    finally:
        db.close()
