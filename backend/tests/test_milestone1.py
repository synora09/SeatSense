"""Milestone 1 tests: database models, relationships, seed data, and core APIs."""

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Floor, Room, Seat, Student, StudyTable
from app.seed import seed_layout


def test_database_creation_and_relationships(db_session: Session) -> None:
    """Verify schema creation, sample layout counts, and ORM relationships."""
    floors = db_session.scalars(select(Floor).order_by(Floor.floor_number)).all()
    assert len(floors) == 2
    assert all(floor.is_sample_data for floor in floors)

    ground = floors[0]
    assert len(ground.rooms) == 2
    first_room = ground.rooms[0]
    assert len(first_room.tables) == 3

    capacities = [table.capacity for table in first_room.tables]
    assert capacities == [4, 6, 8]

    for table in first_room.tables:
        assert len(table.seats) == table.capacity
        for seat in table.seats:
            assert seat.room_id == first_room.id
            assert seat.table_id == table.id
            assert seat.status == "available"


def test_idempotent_seed_prevents_duplicates_and_preserves_tokens(db_session: Session) -> None:
    """Re-running seed_layout must not duplicate rows or change QR tokens."""
    seats_before = db_session.scalars(select(Seat).order_by(Seat.id)).all()
    tokens_before = {seat.seat_code: seat.qr_token for seat in seats_before}
    assert len(seats_before) == 54

    second_counts = seed_layout(db_session)
    assert second_counts == {
        "floors_created": 0,
        "rooms_created": 0,
        "tables_created": 0,
        "seats_created": 0,
        "students_created": 0,
    }

    seats_after = db_session.scalars(select(Seat).order_by(Seat.id)).all()
    tokens_after = {seat.seat_code: seat.qr_token for seat in seats_after}
    assert tokens_before == tokens_after


def test_db_rejects_invalid_table_capacity(db_session: Session) -> None:
    """SQLite CHECK constraint must reject capacities outside {4, 6, 8}."""
    room = db_session.scalar(select(Room))
    assert room is not None
    bad_table = StudyTable(
        room_id=room.id,
        table_code="BAD-5",
        label="Invalid Table",
        capacity=5,
    )
    db_session.add(bad_table)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_db_rejects_duplicate_seat_code(db_session: Session) -> None:
    """SQLite UNIQUE constraint must reject duplicate seat_code values."""
    existing_seat = db_session.scalar(select(Seat))
    assert existing_seat is not None
    duplicate = Seat(
        table_id=existing_seat.table_id,
        room_id=existing_seat.room_id,
        seat_code=existing_seat.seat_code,
        seat_number=99,
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_floors_rooms_tables_seats_and_occupancy_apis(client: TestClient) -> None:
    """Verify core Milestone 1 layout and occupancy REST APIs."""
    floors_resp = client.get("/api/floors")
    assert floors_resp.status_code == 200
    floors = floors_resp.json()
    assert len(floors) == 2
    assert floors[0]["total_seats"] == 28
    assert floors[1]["total_seats"] == 26

    rooms_resp = client.get(f"/api/floors/{floors[0]['id']}/rooms")
    assert rooms_resp.status_code == 200
    rooms = rooms_resp.json()
    assert len(rooms) == 2
    room_id = rooms[0]["room_id"]

    tables_resp = client.get(f"/api/rooms/{room_id}/tables")
    assert tables_resp.status_code == 200
    room_tables = tables_resp.json()
    assert room_tables["room"]["room_id"] == room_id
    assert len(room_tables["tables"]) == 3
    first_table = room_tables["tables"][0]
    assert first_table["capacity"] == 4
    assert first_table["available_seats"] == 4
    assert first_table["occupied_seats"] == 0

    table_occ = client.get(f"/api/tables/{first_table['table_id']}/occupancy")
    assert table_occ.status_code == 200
    assert table_occ.json()["total_seats"] == 4

    seat_id = first_table["seats"][0]["id"]
    seat_detail = client.get(f"/api/seats/{seat_id}")
    assert seat_detail.status_code == 200
    assert seat_detail.json()["room_id"] == room_id
    assert seat_detail.json()["table_id"] == first_table["table_id"]

    seat_avail = client.get(f"/api/seats/{seat_id}/availability")
    assert seat_avail.status_code == 200
    assert seat_avail.json()["is_available"] is True

    room_occ = client.get(f"/api/rooms/{room_id}/occupancy")
    assert room_occ.status_code == 200
    assert room_occ.json()["available_seats"] == 18

    summary = client.get("/api/occupancy/summary")
    assert summary.status_code == 200
    summary_data = summary.json()
    assert summary_data["total_floors"] == 2
    assert summary_data["total_rooms"] == 4
    assert summary_data["total_tables"] == 9
    assert summary_data["total_seats"] == 54
    assert summary_data["available_seats"] == 54
    assert summary_data["occupied_seats"] == 0
    assert summary_data["is_sample_layout"] is True


def test_api_validation_and_missing_records(client: TestClient) -> None:
    """Verify 422 on invalid capacities, 409 on duplicate seat IDs, and 404 on missing records."""
    assert client.get("/api/floors/9999/rooms").status_code == 404
    assert client.get("/api/rooms/9999/tables").status_code == 404
    assert client.get("/api/tables/9999/occupancy").status_code == 404
    assert client.get("/api/seats/9999").status_code == 404
    assert client.get("/api/seats/9999/availability").status_code == 404

    rooms = client.get("/api/rooms").json()
    room_id = rooms[0]["room_id"]

    invalid_cap = client.post(
        f"/api/rooms/{room_id}/tables",
        json={
            "table_code": "T-BAD",
            "label": "Bad 5 Seat Table",
            "capacity": 5,
        },
    )
    assert invalid_cap.status_code == 422

    seats = client.get("/api/seats").json()
    dup_seat = client.patch(
        f"/api/seats/{seats[1]['id']}",
        json={"seat_code": seats[0]["seat_code"]},
    )
    assert dup_seat.status_code == 409


def test_editable_layout_updates(client: TestClient) -> None:
    """Verify rooms, tables, and seat coordinates remain editable via API."""
    rooms = client.get("/api/rooms").json()
    room_id = rooms[0]["room_id"]

    updated_room = client.patch(
        f"/api/rooms/{room_id}",
        json={"name": "Updated Sample Reading Hall"},
    )
    assert updated_room.status_code == 200
    assert updated_room.json()["name"] == "Updated Sample Reading Hall"

    table_id = client.get(f"/api/rooms/{room_id}/tables").json()["tables"][0]["table_id"]
    updated_table = client.patch(
        f"/api/tables/{table_id}",
        json={"pos_x": 120.5, "pos_y": 88.0},
    )
    assert updated_table.status_code == 200
    assert updated_table.json()["pos_x"] == 120.5


def test_student_registration_and_login_hashes_passwords(
    client: TestClient,
    db_session: Session,
) -> None:
    """Verify prototype student registration, login, duplicate checks, and password hashing."""
    reg_resp = client.post(
        "/api/auth/register",
        json={
            "roll_number": "2026bcs099",
            "display_name": "Aarav Sharma",
            "password": "my-secret-password",
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["student"]["roll_number"] == "2026BCS099"
    assert "password_hash" not in reg_data["student"]

    stored = db_session.scalar(select(Student).where(Student.roll_number == "2026BCS099"))
    assert stored is not None
    assert stored.password_hash != "my-secret-password"
    assert stored.password_hash.startswith("pbkdf2_sha256$")

    dup_resp = client.post(
        "/api/auth/register",
        json={
            "roll_number": "2026BCS099",
            "display_name": "Duplicate",
            "password": "another-password",
        },
    )
    assert dup_resp.status_code == 409

    bad_login = client.post(
        "/api/auth/login",
        json={"roll_number": "2026BCS099", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/auth/login",
        json={"roll_number": "2026BCS099", "password": "my-secret-password"},
    )
    assert good_login.status_code == 200
    token = good_login.json()["access_token"]

    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["roll_number"] == "2026BCS099"


def test_configurable_layout_export_replace_and_custom_coordinates(
    client: TestClient,
    tmp_path,
) -> None:
    """Verify layout can be exported and replaced via JSON without schema changes."""
    summary_resp = client.get("/api/occupancy/summary")
    assert summary_resp.status_code == 200
    assert summary_resp.json()["is_sample_layout"] is True
    assert "SAMPLE DATA ONLY" in summary_resp.json()["data_notice"]

    export_resp = client.get("/api/layout")
    assert export_resp.status_code == 200
    exported = export_resp.json()
    assert exported["is_sample_data"] is True
    assert len(exported["floors"]) == 2
    first_table = exported["floors"][0]["rooms"][0]["tables"][0]
    assert first_table["pos_x"] == 40.0
    assert first_table["pos_y"] == 40.0
    assert len(first_table["seats"]) == first_table["capacity"]
    assert all("pos_x" in s and "pos_y" in s for s in first_table["seats"])

    # Replace sample layout with a custom actual-style layout (4-seat + 6-seat vertical + 8-seat custom coords).
    custom_layout = {
        "layout_name": "Custom Verified LRC Layout",
        "version": "2.0",
        "is_sample_data": False,
        "floors": [
            {
                "floor_number": 0,
                "name": "LRC Ground Floor",
                "description": "Custom configured reading floor.",
                "rooms": [
                    {
                        "room_code": "LRC-MAIN",
                        "name": "Main Reading Hall",
                        "is_active": True,
                        "tables": [
                            {
                                "table_code": "M1",
                                "label": "Vertical 6-Seat Table",
                                "capacity": 6,
                                "pos_x": 100.0,
                                "pos_y": 80.0,
                                "width": 90.0,
                                "height": 180.0,
                            },
                            {
                                "table_code": "M2",
                                "label": "Custom Coordinate 4-Seat Table",
                                "capacity": 4,
                                "pos_x": 300.0,
                                "pos_y": 80.0,
                                "width": 140.0,
                                "height": 90.0,
                                "seats": [
                                    {"seat_number": 1, "seat_code": "CUSTOM-S1", "pos_x": 310.0, "pos_y": 60.0},
                                    {"seat_number": 2, "seat_code": "CUSTOM-S2", "pos_x": 420.0, "pos_y": 60.0},
                                    {"seat_number": 3, "seat_code": "CUSTOM-S3", "pos_x": 310.0, "pos_y": 190.0},
                                    {"seat_number": 4, "seat_code": "CUSTOM-S4", "pos_x": 420.0, "pos_y": 190.0},
                                ],
                            },
                        ],
                    }
                ],
            }
        ],
    }

    replace_resp = client.put("/api/layout?replace=true", json=custom_layout)
    assert replace_resp.status_code == 200
    replace_data = replace_resp.json()
    assert replace_data["replaced"] is True
    assert replace_data["is_sample_data"] is False
    assert replace_data["floors_created"] == 1
    assert replace_data["rooms_created"] == 1
    assert replace_data["tables_created"] == 2
    assert replace_data["seats_created"] == 10

    new_summary = client.get("/api/occupancy/summary").json()
    assert new_summary["is_sample_layout"] is False
    assert new_summary["total_seats"] == 10
    assert new_summary["data_notice"] == "Configured LRC layout."

    rooms = client.get("/api/rooms").json()
    tables_payload = client.get(f"/api/rooms/{rooms[0]['room_id']}/tables").json()["tables"]
    # Vertical table places seats on left (100 - 18 = 82) and right (100 + 90 + 18 = 208).
    vertical_xs = {s["pos_x"] for s in tables_payload[0]["seats"]}
    assert vertical_xs == {82.0, 208.0}
    # Custom table preserves explicit seat coordinates and codes.
    assert [s["seat_code"] for s in tables_payload[1]["seats"]] == [
        "CUSTOM-S1",
        "CUSTOM-S2",
        "CUSTOM-S3",
        "CUSTOM-S4",
    ]
    assert tables_payload[1]["seats"][0]["pos_x"] == 310.0
    assert tables_payload[1]["seats"][0]["pos_y"] == 60.0

    # Also verify seed_layout can load directly from a custom JSON file path.
    config_file = tmp_path / "custom_layout.json"
    config_file.write_text(replace_resp.request.content.decode("utf-8"), encoding="utf-8")
    from app.seed import load_layout_config

    loaded = load_layout_config(config_file)
    assert loaded.layout_name == "Custom Verified LRC Layout"
    assert loaded.is_sample_data is False


def test_layout_replace_blocks_when_active_session_exists(client: TestClient) -> None:
    """Replacing layout fails with 409 when a student is checked in, unless force=true."""
    login = client.post(
        "/api/auth/login",
        json={"roll_number": "2026BCS001", "password": "seatsense-demo"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]

    qr_seat = client.get("/api/qr/seats").json()["seats"][0]
    checkin = client.post(
        "/api/sessions/check-in",
        json={"qr_token": qr_seat["qr_token"]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert checkin.status_code == 201

    current_layout = client.get("/api/layout").json()
    blocked = client.put("/api/layout?replace=true", json=current_layout)
    assert blocked.status_code == 409

    forced = client.put("/api/layout?replace=true&force=true", json=current_layout)
    assert forced.status_code == 200


def test_floor_room_and_table_crud_lifecycle(client: TestClient) -> None:
    """Verify incremental floor, room, and table creation and deletion APIs."""
    new_floor = client.post(
        "/api/floors",
        json={
            "floor_number": 2,
            "name": "Second Floor (Sample Extension)",
            "description": "Added dynamically via API",
            "is_sample_data": True,
        },
    )
    assert new_floor.status_code == 201
    floor_id = new_floor.json()["id"]

    updated_floor = client.patch(
        f"/api/floors/{floor_id}",
        json={"name": "Second Floor (Renamed Sample)"},
    )
    assert updated_floor.status_code == 200
    assert updated_floor.json()["name"] == "Second Floor (Renamed Sample)"

    new_room = client.post(
        f"/api/floors/{floor_id}/rooms",
        json={
            "room_code": "SAMPLE-SF-E",
            "name": "Sample Annex E",
            "description": "Dynamic sample room",
        },
    )
    assert new_room.status_code == 201
    room_id = new_room.json()["room_id"]
    assert new_room.json()["is_sample_data"] is True

    new_table = client.post(
        f"/api/rooms/{room_id}/tables",
        json={
            "table_code": "T-E1",
            "label": "Sample Table E1 (6-Seat)",
            "capacity": 6,
            "pos_x": 50.0,
            "pos_y": 60.0,
        },
    )
    assert new_table.status_code == 201
    table_id = new_table.json()["table_id"]
    assert len(new_table.json()["seats"]) == 6

    assert client.delete(f"/api/tables/{table_id}").status_code == 204
    assert client.delete(f"/api/rooms/{room_id}").status_code == 204
    assert client.delete(f"/api/floors/{floor_id}").status_code == 204
