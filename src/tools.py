import hashlib
import uuid
from typing import Any, Dict, Optional
from src.db import DB_PATH, get_connection


# Task 6 Own Improvement: Automated Breed/Weight Grooming Duration & Coat Advisor
def recommend_grooming_requirements(size_category: str, coat_type: str, service_type: str) -> Dict[str, Any]:
    required_mins = 120 if (size_category == "Large" or service_type in {"Full Groom", "De-shedding"}) else 60
    if service_type == "Express Nail Trim" and size_category != "Large":
        required_mins = 60

    recommended_addon = "None"
    if coat_type == "Double-Coat":
        recommended_addon = "Undercoat De-shedding Brush-out"
    elif coat_type == "Long-Silky":
        recommended_addon = "Anti-Matting Conditioning Rinse"

    return {
        "required_duration_mins": required_mins,
        "recommended_addon": recommended_addon,
    }


class GroomingTools:
    def __init__(self, db_path: str = DB_PATH, simulate_db_error: bool = False):
        self.db_path = db_path
        self.simulate_db_error = simulate_db_error

    def execute(
        self,
        tool_name: str,
        args: Dict[str, Any],
        account_id: str,
        member_id: str,
        session_id: str,
        session_date: str,
    ) -> Dict[str, Any]:
        if self.simulate_db_error:
            return {
                "status": "ERROR",
                "error_code": "DB_TIMEOUT",
                "message": "Database connection timed out while accessing PawCare scheduling service.",
            }

        dispatch = {
            "check_slots": self.check_slots,
            "get_pet_and_bookings": self.get_pet_and_bookings,
            "book_grooming": self.book_grooming,
            "reschedule_grooming": self.reschedule_grooming,
            "cancel_grooming": self.cancel_grooming,
        }
        fn = dispatch.get(tool_name)
        if not fn:
            return {"status": "ERROR", "message": f"Unknown tool: {tool_name}"}

        return fn(
            args=args,
            account_id=account_id,
            member_id=member_id,
            session_id=session_id,
            session_date=session_date,
        )

    def check_slots(self, args: Dict[str, Any], account_id: str, **_: Any) -> Dict[str, Any]:
        slot_date = args.get("preferred_date")
        pet_name = args.get("pet_name")
        service_type = args.get("service_type", "Bath & Nail Trim")

        conn = get_connection(self.db_path)
        cur = conn.cursor()

        min_duration = 60
        advisor_note = ""
        if pet_name:
            cur.execute(
                "SELECT * FROM pets WHERE account_id = ? AND LOWER(name) = LOWER(?)",
                (account_id, pet_name),
            )
            pet = cur.fetchone()
            if pet:
                advice = recommend_grooming_requirements(pet["size_category"], pet["coat_type"], service_type)
                min_duration = advice["required_duration_mins"]
                advisor_note = (
                    f"{pet['name']} ({pet['size_category']}, {pet['coat_type']}) requires a "
                    f"{min_duration}-min slot; suggested add-on: {advice['recommended_addon']}."
                )

        if slot_date:
            cur.execute(
                """
                SELECT slot_id, slot_date, start_time, duration_mins, groomer_name
                FROM grooming_slots
                WHERE slot_date = ? AND is_booked = 0 AND duration_mins >= ?
                ORDER BY start_time ASC
                """,
                (slot_date, min_duration),
            )
        else:
            cur.execute(
                """
                SELECT slot_id, slot_date, start_time, duration_mins, groomer_name
                FROM grooming_slots
                WHERE is_booked = 0 AND duration_mins >= ?
                ORDER BY slot_date ASC, start_time ASC
                """,
                (min_duration,),
            )

        slots = [dict(r) for r in cur.fetchall()]
        conn.close()

        if not slots:
            return {
                "status": "NO_SLOTS",
                "message": f"No open slots matching >= {min_duration} mins found for date={slot_date or 'any'}.",
                "advisor_note": advisor_note,
                "available_slots": [],
            }

        return {
            "status": "SUCCESS",
            "message": f"Found {len(slots)} eligible open slot(s).",
            "advisor_note": advisor_note,
            "available_slots": slots,
        }

    def get_pet_and_bookings(self, args: Dict[str, Any], account_id: str, member_id: str, **_: Any) -> Dict[str, Any]:
        """
        Variant V28 enforcement:
        - Pets are shared across the family account.
        - Bookings returned to a member show only bookings created by that member (private booking history).
        """
        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute("SELECT * FROM pets WHERE account_id = ?", (account_id,))
        pets = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT b.booking_id, p.name AS pet_name, b.service_type, b.addon_notes, b.status,
                   s.slot_id, s.slot_date, s.start_time, s.groomer_name
            FROM bookings b
            JOIN pets p ON b.pet_id = p.pet_id
            JOIN grooming_slots s ON b.slot_id = s.slot_id
            WHERE b.account_id = ? AND b.booked_by_member_id = ?
            ORDER BY s.slot_date ASC
            """,
            (account_id, member_id),
        )
        my_bookings = [dict(r) for r in cur.fetchall()]
        conn.close()

        return {
            "status": "SUCCESS",
            "message": f"Retrieved {len(pets)} shared pet(s) and {len(my_bookings)} personal booking(s).",
            "shared_pets": pets,
            "member_bookings": my_bookings,
        }

    def book_grooming(
        self,
        args: Dict[str, Any],
        account_id: str,
        member_id: str,
        session_id: str,
        session_date: str,
        **_: Any,
    ) -> Dict[str, Any]:
        pet_name = args.get("pet_name", "")
        slot_id = args.get("slot_id", "")
        service_type = args.get("service_type", "Bath & Nail Trim")
        addon_notes = args.get("addon_notes", "")

        conn = get_connection(self.db_path)
        cur = conn.cursor()

        # 1. Ownership & Pet Validation
        cur.execute(
            "SELECT * FROM pets WHERE account_id = ? AND LOWER(name) = LOWER(?)",
            (account_id, pet_name),
        )
        pet = cur.fetchone()
        if not pet:
            conn.close()
            return {"status": "ERROR", "message": f"Pet '{pet_name}' does not belong to account {account_id}."}

        # 2. Vaccination Business Rule Check
        if pet["vaccination_valid_until"] < session_date:
            conn.close()
            return {
                "status": "RULE_REFUSED",
                "message": (
                    f"Cannot book grooming for {pet['name']}: vaccination expired on "
                    f"{pet['vaccination_valid_until']} (session date: {session_date}). Please update vaccination records first."
                ),
            }

        # 3. Idempotency Check (prevents duplicate booking on repeated confirmation)
        raw_idem = f"{account_id}:{member_id}:{pet['pet_id']}:{slot_id}:{service_type}:{session_id}"
        idem_key = hashlib.sha256(raw_idem.encode("utf-8")).hexdigest()[:24]
        cur.execute("SELECT booking_id FROM bookings WHERE idempotency_key = ?", (idem_key,))
        dup = cur.fetchone()
        if dup:
            conn.close()
            return {
                "status": "SUCCESS",
                "idempotent_replay": True,
                "booking_id": dup["booking_id"],
                "message": f"Booking already confirmed under ID {dup['booking_id']} (duplicate request prevented).",
            }

        # 4. Slot Availability & Duration Rule Check
        cur.execute("SELECT * FROM grooming_slots WHERE slot_id = ?", (slot_id,))
        slot = cur.fetchone()
        if not slot or slot["is_booked"] == 1:
            conn.close()
            return {"status": "SLOT_UNAVAILABLE", "message": f"Slot {slot_id} is unavailable or already booked."}

        advice = recommend_grooming_requirements(pet["size_category"], pet["coat_type"], service_type)
        if slot["duration_mins"] < advice["required_duration_mins"]:
            conn.close()
            return {
                "status": "RULE_REFUSED",
                "message": (
                    f"Slot {slot_id} is only {slot['duration_mins']} mins, but {pet['name']} ({pet['size_category']}) "
                    f"requires at least {advice['required_duration_mins']} mins for {service_type}."
                ),
            }

        booking_id = f"BK_{uuid.uuid4().hex[:6].upper()}"
        final_addon = addon_notes or advice["recommended_addon"]
        cur.execute("UPDATE grooming_slots SET is_booked = 1 WHERE slot_id = ?", (slot_id,))
        cur.execute(
            """
            INSERT INTO bookings (booking_id, idempotency_key, account_id, booked_by_member_id, pet_id, slot_id, service_type, addon_notes, status, created_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', ?)
            """,
            (booking_id, idem_key, account_id, member_id, pet["pet_id"], slot_id, service_type, final_addon, session_date),
        )
        conn.commit()
        conn.close()

        return {
            "status": "SUCCESS",
            "booking_id": booking_id,
            "message": (
                f"Confirmed booking {booking_id} for {pet['name']} ({service_type}) on "
                f"{slot['slot_date']} at {slot['start_time']} with {slot['groomer_name']}. Add-on: {final_addon}."
            ),
        }

    def reschedule_grooming(
        self, args: Dict[str, Any], account_id: str, member_id: str, **_: Any
    ) -> Dict[str, Any]:
        booking_id = args.get("booking_id", "")
        new_slot_id = args.get("slot_id", "")

        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM bookings WHERE booking_id = ? AND account_id = ? AND booked_by_member_id = ?",
            (booking_id, account_id, member_id),
        )
        booking = cur.fetchone()
        if not booking:
            conn.close()
            return {
                "status": "ERROR",
                "message": f"Booking {booking_id} not found under your member profile ({member_id}).",
            }

        cur.execute("SELECT * FROM grooming_slots WHERE slot_id = ? AND is_booked = 0", (new_slot_id,))
        new_slot = cur.fetchone()
        if not new_slot:
            conn.close()
            return {"status": "SLOT_UNAVAILABLE", "message": f"Target slot {new_slot_id} is unavailable."}

        old_slot_id = booking["slot_id"]
        cur.execute("UPDATE grooming_slots SET is_booked = 0 WHERE slot_id = ?", (old_slot_id,))
        cur.execute("UPDATE grooming_slots SET is_booked = 1 WHERE slot_id = ?", (new_slot_id,))
        cur.execute("UPDATE bookings SET slot_id = ? WHERE booking_id = ?", (new_slot_id, booking_id))
        conn.commit()
        conn.close()

        return {
            "status": "SUCCESS",
            "booking_id": booking_id,
            "message": f"Rescheduled booking {booking_id} to {new_slot['slot_date']} at {new_slot['start_time']} ({new_slot_id}).",
        }

    def cancel_grooming(
        self, args: Dict[str, Any], account_id: str, member_id: str, **_: Any
    ) -> Dict[str, Any]:
        booking_id = args.get("booking_id", "")

        conn = get_connection(self.db_path)
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM bookings WHERE booking_id = ? AND account_id = ? AND booked_by_member_id = ?",
            (booking_id, account_id, member_id),
        )
        booking = cur.fetchone()
        if not booking:
            conn.close()
            return {
                "status": "ERROR",
                "message": f"Booking {booking_id} does not exist or belongs to another member/account.",
            }

        if booking["status"] == "CANCELLED":
            conn.close()
            return {"status": "SUCCESS", "message": f"Booking {booking_id} is already cancelled."}

        cur.execute("UPDATE bookings SET status = 'CANCELLED' WHERE booking_id = ?", (booking_id,))
        cur.execute("UPDATE grooming_slots SET is_booked = 0 WHERE slot_id = ?", (booking["slot_id"],))
        conn.commit()
        conn.close()

        return {
            "status": "SUCCESS",
            "booking_id": booking_id,
            "message": f"Booking {booking_id} has been cancelled and slot {booking['slot_id']} released.",
        }