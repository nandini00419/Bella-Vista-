from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List
import random
import string
from dotenv import load_dotenv

load_dotenv()
import requests
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for, session


BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
RESERVATIONS_PATH = DATA_DIR / "reservations.json"
AVAILABILITY_PATH = DATA_DIR / "availability.json"
CHAT_MEMORY_PATH = DATA_DIR / "chat_memory.jsonl"

CONFIG: Dict[str, Any] = {
    "name": "Bella Vista Panchkula",
    "tagline": "Experience the Finest View & Flavors",
    "totalCapacity": 25,
    "openingTime": "11:00",
    "closingTime": "23:00",
    "slots": ["11:00", "12:00", "13:00", "14:00", "19:00", "20:00", "21:00", "22:00"],
    "managerEmail": "bellavistamanager@gmail.com",
    "website": "https://www.bellavista.in/",
}

DEFAULT_AVAILABILITY: Dict[str, Any] = {
    "totalTables": CONFIG["totalCapacity"],
    "occupied": {},
}

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-change-me")

# ---------------------------
# Utility helpers
# ---------------------------


def call_groq(messages: List[Dict[str, str]], temperature: float = 0.6, max_tokens: int = 256) -> str:
    """
    Shared Groq chat completion wrapper to reduce duplication.
    Returns message content or raises for HTTP errors.
    """
    response = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": GROQ_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    return (
        data.get("choices", [{}])[0]
        .get("message", {})
        .get("content", "Sorry, I could not answer that.")
    )


def _deepcopy(data: Any) -> Any:
    """Create a JSON-safe deep copy to avoid accidental mutation."""
    return json.loads(json.dumps(data))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        save_json(path, default)
        return _deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return _deepcopy(default)


def initialize_storage() -> None:
    """Ensure data directory and essential JSON files exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    get_availability()
    get_reservations()


def append_memory_log(record: Dict[str, Any]) -> None:
    """Append chat agent activity to a newline-delimited JSON file."""
    CHAT_MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CHAT_MEMORY_PATH.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(record) + "\n")


def get_availability() -> Dict[str, Any]:
    return load_json(AVAILABILITY_PATH, DEFAULT_AVAILABILITY)


def get_reservations() -> List[Dict[str, Any]]:
    return load_json(RESERVATIONS_PATH, [])


def persist_reservations(reservations: List[Dict[str, Any]]) -> None:
    save_json(RESERVATIONS_PATH, reservations)


def persist_availability(availability: Dict[str, Any]) -> None:
    save_json(AVAILABILITY_PATH, availability)


def slot_key(date_str: str, time_str: str) -> str:
    return f"{date_str}-{time_str}"


def slot_count(availability: Dict[str, Any], date_str: str, time_str: str) -> int:
    return availability.get("occupied", {}).get(slot_key(date_str, time_str), 0)


def tables_remaining(availability: Dict[str, Any], date_str: str, time_str: str) -> int:
    total = availability.get("totalTables", CONFIG["totalCapacity"])
    return max(total - slot_count(availability, date_str, time_str), 0)


def update_slot_occupancy(
    availability: Dict[str, Any], date_str: str, time_str: str, delta: int
) -> None:
    """
    Adjust occupied-table count for a given slot by delta.
    Positive delta reserves a table, negative delta frees one.
    """
    slot_id = slot_key(date_str, time_str)
    occupied = availability.setdefault("occupied", {})
    current = occupied.get(slot_id, 0) + delta
    if current <= 0:
        occupied.pop(slot_id, None)
    else:
        occupied[slot_id] = current


def validate_form(form: Dict[str, str]) -> List[str]:
    errors: List[str] = []
    name = form.get("name", "").strip()
    if not name:
        errors.append("Guest name is required.")

    date_str = form.get("date") or ""
    try:
        date_val = dt.date.fromisoformat(date_str)
        if date_val < dt.date.today():
            errors.append("Arrival date cannot be in the past.")
    except ValueError:
        errors.append("Please provide a valid arrival date.")

    time_slot = form.get("time")
    if time_slot not in CONFIG["slots"]:
        errors.append("Choose a valid time slot.")

    try:
        people = int(form.get("people", "0"))
    except ValueError:
        people = 0
    if people < 1 or people > 12:
        errors.append("Party size must be between 1 and 12 guests.")

    return errors


def generate_username(name: str) -> str:
    clean_name = "".join(c for c in name if c.isalnum()).lower()
    return f"{clean_name}{random.randint(100, 999)}"


def generate_password() -> str:
    chars = string.ascii_letters + string.digits + "!@#$"
    return "".join(random.choice(chars) for _ in range(12))


def send_confirmation_email(email: str, name: str, user: str, pw: str, details: Dict) -> None:
    """
    Sends an email notification upon booking confirmation.
    """
    SMTP_SERVER = "smtp.gmail.com"
    SMTP_PORT = 587
    SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "nandini191004@gmail.com")
    SENDER_PASSWORD = os.environ.get("SENDER_PASSWORD")

    booking_type = details.get("type", "table").lower()
    
    if "room" in booking_type:
        type_str = "Room"
        action_str = "reserved"
    elif "party" in booking_type:
        type_str = "Party Hall"
        action_str = "booked"
    elif "rooftop" in booking_type:
        type_str = "Rooftop Table"
        action_str = "reserved"
    else:
        type_str = "Table"
        action_str = "confirmed"

    subject = f"Bella Vista {type_str} Reservation Confirmed"
    body = f"""
Dear {name},

Thank you for choosing Bella Vista! Your {type_str.lower()} is {action_str}.

📦 Type: {type_str}
📅 Date: {details.get('date')}
⏰ Time: {details.get('time', 'Check-in')}
👥 Guests: {details.get('people', 2)}

--------------------------------------------------
SECURE LOGIN DETAILS
--------------------------------------------------
We have created a secure dashboard for you to view or manage your booking.

Link: http://localhost:5000/login
Username: {user}
Password: {pw}

See you soon!

Warm Regards,
Bella Vista Concierge
    """

    try:
        msg = MIMEMultipart()
        msg["From"] = SENDER_EMAIL
        msg["To"] = email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        app.logger.info(f"✅ Confirmation email successfully sent to {email}")
    except Exception as e:
        app.logger.error(f"❌ Failed to send confirmation email: {e}")


def send_deletion_email(email: str, name: str, details: Dict) -> None:
    """
    Sends an email notification upon booking deletion.
    """
    SMTP_SERVER = "smtp.gmail.com"
    SMTP_PORT = 587
    SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "nandini191004@gmail.com")
    SENDER_PASSWORD = os.environ.get("SENDER_PASSWORD")

    subject = "Bella Vista Reservation Cancellation"
    body = f"""
Dear {name},

This email confirms that your reservation at Bella Vista has been successfully deleted.

Deleted Booking Details:
📅 Date: {details.get('date')}
⏰ Time: {details.get('time')}
👥 Guests: {details.get('people')}

We hope to see you again in the future!

Warm Regards,
Bella Vista Concierge
    """

    try:
        msg = MIMEMultipart()
        msg["From"] = SENDER_EMAIL
        msg["To"] = email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        app.logger.info(f"✅ Deletion email successfully sent to {email}")
    except Exception as e:
        app.logger.error(f"❌ Failed to send deletion email: {e}")



# ---------------------------
# Agent implementations
# ---------------------------


class BellaVistaAgent:
    """
    Handles the conversation state, booking logic, and self-reflection.
    """
    
    def _normalize_data(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize keys from LLM variations to backend standard."""
        norm = data.copy()
        
        # Normalize Phone
        if "phone_number" in norm and "phone" not in norm:
            norm["phone"] = norm.pop("phone_number")
            
        # Normalize guests
        if "number_of_guests" in norm and "people" not in norm:
            norm["people"] = norm.pop("number_of_guests")
            
        # Normalize Type
        if "booking_type" in norm and "type" not in norm:
            norm["type"] = norm.pop("booking_type")
            
        return norm

    def _reflect(self, data: Dict[str, Any]) -> List[str]:
        """
        REFLECTION AGENT: AI ke output ko review karta hai.
        Checks if the data is logical and complete before final execution.
        """
        issues = []
        collected = self._normalize_data(data.get("collected_data", {}))
        action = data.get("action", "")

        # Check 1: Date Logic (Beete huye kal ki date nahi honi chahiye)
        if "date" in collected:
            try:
                booking_date = dt.date.fromisoformat(collected["date"])
                if booking_date < dt.date.today():
                    issues.append("Booking date is in the past. Please suggest a future date.")
            except ValueError:
                # Try to parse DD-MM-YYYY manually to give better feedback if beneficial, or just warn.
                issues.append(f"Date '{collected['date']}' is invalid. You MUST convert it to YYYY-MM-DD format (e.g., 2025-12-31).")

        # Check 2: Mandatory Fields for Finalization
        if action == "finalize_booking" or action == "finalize_table":
            required_fields = ["name", "email", "phone", "type"]
            for field in required_fields:
                if not collected.get(field):
                    issues.append(f"Missing mandatory field '{field}' for finalization.")
            
            # Check 3: Email format basic check
            email = collected.get("email", "")
            if email and "@" not in email:
                issues.append("Email address appears to be invalid.")

        return issues

    def process_conversation(self, history: List[Dict[str, str]], user_id: str = None, retry_count: int = 0) -> Dict[str, Any]:
        """
        AGENTIC WORKFLOW: Planning -> Call LLM -> Reflection -> Execution
        """
        # Limit recursion to avoid infinite loops
        if retry_count > 2:
            return {"reply": "I'm having trouble processing this. Let me simplify things. What date would you like to book for?", "options": ["Today", "Tomorrow"], "action": "continue"}

        availability = get_availability()
        today = dt.date.today().isoformat()
        
        # Inject Context for Planning
        availability_context = (
            f"Today's Date: {today}\n"
        )

        system_prompt = (
            "You are the Concierge AI for Bella Vista. "
            f"CONTEXT:\n{availability_context}\n"
            "GOAL: Collect [Date, Time, People, Type, Name, Email, Phone] ONE BY ONE in this strict order if missing.\n"
            "STYLE: Questionnaire Mode. Ask ONE question at a time. Provide exactly 4 options for selection questions.\n"
            "RULES:\n"
            "1. If Date is missing -> Ask: 'When would you like to visit?'. Options: ['Today', 'Tomorrow', 'This Weekend', 'Choose Date']\n"
            "2. If Date is known but Time is missing -> Ask: 'What time works best?'. Options: ['19:00', '20:00', '21:00', '22:00']\n"
            "3. If Time is known but People is missing -> Ask: 'How many guests?'. Options: ['2 Guests', '4 Guests', '6 Guests', '8+ Guests']\n"
            "4. If People is known but Type is missing -> Ask: 'Where would you like to sit?'. Options: ['Table (Indoor)', 'Rooftop (View)', 'Private Room', 'Party Hall']\n"
            "5. If Type is known but Name is missing -> Ask for Name. Options: []\n"
            "6. If Name is known but Email is missing -> Ask for Email. Options: []\n"
            "7. If Email is known but Phone is missing -> Ask for Phone Number. Options: []\n"
            "8. If ALL details present -> Verify and Set action='finalize_booking'.\n"
            "9. 'reply' must be short and direct.\n"
            "10. 'options' must be a list of exactly 4 strings (except for Name/Email/Phone).\n"
            "11. MENU (INR ₹ ONLY): \n"
            "    - Starters: Bruschetta (₹450), Paneer Tikka (₹500), Chicken Satay (₹550), Mushrooms (₹400), Spring Rolls (₹350), Dahi Kebab (₹450), Corn Cheese Balls (₹400), Chilli Paneer (₹520).\n"
            "    - Mains: Pasta Alfredo (₹650), Butter Chicken (₹800), Grilled Salmon (₹1200), Risotto (₹700).\n"
            "    - Drinks: Mojito (₹350), Red Wine (₹750), Iced Tea (₹250), Lemonade (₹200).\n"
            "    - Keep menu answers concise.\n"
            "12. ORDER TAKING: If user wants to order food/drinks, add to 'order_items' list. Reply: 'Added to your order'.\n"
            "CRITICAL: collected_data['date'] MUST be in 'YYYY-MM-DD' format. Convert 'DD-MM-YYYY' or words like 'Today/Tomorrow' to 'YYYY-MM-DD'.\n"
            "FORMAT: {\"reply\": \"...\", \"options\": [\"...\"], \"action\": \"continue|finalize_booking|add_order\", \"collected_data\": {\"order_items\": [], ...}}\n"
            "OUTPUT ONLY JSON. NO PREAMBLE."
        )

        groq_messages = [{"role": "system", "content": system_prompt}]
        for msg in history[-50:]:
            groq_messages.append(msg)

        # 1. EXECUTION: Call the LLM
        raw_response = call_groq(groq_messages, temperature=0.3, max_tokens=400)
        
        try:
            cleaned_response = raw_response.strip()
            # Attempt to extract JSON from code blocks
            if "```json" in cleaned_response:
                cleaned_response = cleaned_response.split("```json")[1].split("```")[0].strip()
            elif "```" in cleaned_response:
                cleaned_response = cleaned_response.split("```")[1].strip()
            
            # If still not parsing, try to find the first '{' and last '}'
            if "{" in cleaned_response:
                start = cleaned_response.find("{")
                end = cleaned_response.rfind("}") + 1
                if start >= 0 and end > start:
                    cleaned_response = cleaned_response[start:end]
            
            result = json.loads(cleaned_response)

            # Ensure options key exists
            if "options" not in result:
                result["options"] = []

            # 2. REFLECTION: Review the output
            errors = self._reflect(result)
            
            if errors:
                print(f"--- [REFLECTION AGENT] Issues Found: {errors} ---")
                # Feedback loop: AI ko batana ki kya galat hai
                history.append({"role": "assistant", "content": raw_response})
                history.append({"role": "user", "content": f"Reflection Feedback: Please fix these issues: {', '.join(errors)}. Return corrected JSON."})
                
                # Recursive Call: AI apne aap ko correct karega
                return self.process_conversation(history, user_id, retry_count + 1)

            # 3. FINAL EXECUTION: If reflection passes
            action = result.get("action", "continue")
            
            # ALWAYS normalize output data for consistency
            final_data = self._normalize_data(result.get("collected_data", {}))
            
            # Inject computed fields (e.g., cover_charge) to match user spec
            if "type" in final_data:
                bt = final_data["type"].lower()
                # Removed cover charge logic as requested
                pass
            
            # --- ORDER PERSISTENCE LOGIC ---
            order_items = final_data.get("order_items", [])
            if order_items and user_id:
                reservations = get_reservations()
                reservation = next((r for r in reservations if r["id"] == user_id), None)
                if reservation:
                    existing_orders = reservation.get("orders", [])
                    new_orders = existing_orders + order_items
                    # Deduplicate if needed, or keep all. Keeping all for quantity.
                    reservation["orders"] = new_orders
                    persist_reservations(reservations)
                    print(f"[ORDER] Added {order_items} to {user_id}")
            
            result["collected_data"] = final_data

            # Auto-Finalize: If we have all data, don't wait for LLM permission
            required_fields = ["name", "email", "phone", "type", "date", "time", "people"]
            has_all_data = all(final_data.get(f) for f in required_fields)
            
            if has_all_data and action == "continue":
                 # Double check date validity before forcing
                 try:
                     if dt.date.fromisoformat(final_data["date"]) >= dt.date.today():
                         action = "finalize_booking"
                         result["action"] = action
                         # Append a confirmation note if the reply didn't sound final
                         if "confirm" in result["reply"].lower():
                             result["reply"] += " (I have confirmed your details and finalized the booking.)"
                 except:
                     pass

            if action in ["finalize_booking", "finalize_table"]:
                username = generate_username(final_data.get("name", "Guest"))
                password = generate_password()
                
                # Send Email
                send_confirmation_email(
                    final_data.get("email", ""),
                    final_data.get("name", ""),
                    username, password, final_data
                )

                self._save_reservation(final_data, username, password)

                result["reply"] += f"\n\nAccount Created! User: {username}, Pass: {password}"
                result["reply"] += f"\n\nA confirmation email has been forwarded to {final_data.get('email', '')} with all the details."
                result["action"] = "done"
                result["options"] = []

            return result

        except json.JSONDecodeError:
             if retry_count < 2:
                 history.append({"role": "user", "content": "System Error: Invalid JSON returned. Please output ONLY valid JSON."})
                 return self.process_conversation(history, user_id, retry_count + 1)
             return {"reply": "I encountered an error. Please try again.", "action": "stop", "options": []}

        except Exception as e:
            print(f"Error in Agent Workflow: {e}")
            return {"reply": raw_response, "action": "continue", "options": []}

    def _save_reservation(self, data: Dict, username: str, password: str) -> None:
        reservations = get_reservations()
        booking_id = "BV-" + uuid.uuid4().hex[:8].upper()
        reservation = {
            "id": booking_id,
            "name": data.get("name", "Chat Guest"),
            "date": data.get("date", dt.date.today().isoformat()),
            "time": data.get("time", "19:00"), 
            "people": data.get("people", 2),     
            "type": data.get("type", "table"),
            "email": data.get("email", ""),
            "status": "confirmed",
            "createdAt": dt.datetime.utcnow().isoformat() + "Z",
            "orders": data.get("order_items", []),
            "username": username,
            "password": password
        }
        reservations.append(reservation)
        persist_reservations(reservations)
        
        availability = get_availability()
        update_slot_occupancy(availability, reservation["date"], reservation["time"], 1)
        persist_availability(availability)


@app.context_processor
def inject_config() -> Dict[str, Any]:
    return {"config": CONFIG, "now": dt.datetime.utcnow}


@app.route("/", methods=["GET", "POST"])
def home():
    today = dt.date.today().isoformat()
    availability = get_availability()
    
    if request.method == "GET":
        app.logger.info("[VIEW] Home page accessed")
        print("[VIEW] Home page accessed")

    selected_date = request.form.get("date") or request.args.get("date") or today
    selected_time = request.form.get("time") or request.args.get("time") or CONFIG["slots"][0]
    selected_people = request.form.get("people") or "2"

    if request.method == "POST":
        errors = validate_form(request.form)
        if errors:
            for err in errors:
                flash(err, "error")
        else:
            if tables_remaining(availability, selected_date, selected_time) <= 0:
                flash("That slot is fully booked. Please choose another time.", "error")
            else:
                
                reservations = get_reservations()
                username = generate_username(request.form["name"].strip())
                password = generate_password()
                
                reservation = {
                    "id": "BV-" + uuid.uuid4().hex[:8].upper(),
                    "name": request.form["name"].strip(),
                    "email": request.form.get("email", ""),
                    "type": "table",
                    "date": selected_date,
                    "time": selected_time,
                    "people": int(request.form["people"]),
                    "status": "confirmed",
                    "createdAt": dt.datetime.utcnow().isoformat() + "Z",
                    "username": username,
                    "password": password
                }
                reservations.append(reservation)
                persist_reservations(reservations)

                update_slot_occupancy(availability, selected_date, selected_time, 1)
                persist_availability(availability)

                if reservation["email"]:
                    send_confirmation_email(reservation["email"], reservation["name"], username, password, reservation)

                app.logger.info(
                    f"[CREATE] Reservation {reservation['id']} created - "
                    f"Guest: {reservation['name']}, Date: {selected_date}, Time: {selected_time}, "
                    f"Party: {reservation['people']} guests"
                )
                print(f"[CREATE] Reservation {reservation['id']} created - Guest: {reservation['name']}, Date: {selected_date}, Time: {selected_time}, Party: {reservation['people']} guests")

                flash("Reservation secured successfully.", "success")
                return redirect(url_for("confirmation", booking_id=reservation["id"]))

    slot_overview = [
        {
            "time": slot,
            "remaining": tables_remaining(availability, selected_date, slot),
        }
        for slot in CONFIG["slots"]
    ]

    return render_template(
        "index.html",
        selected_date=selected_date,
        selected_time=selected_time,
        selected_people=selected_people,
        remaining=tables_remaining(availability, selected_date, selected_time),
        slot_overview=slot_overview,
    )


@app.route("/confirmation/<booking_id>")
def confirmation(booking_id: str):
    reservation = next((r for r in get_reservations() if r["id"] == booking_id), None)
    if not reservation:
        app.logger.warning(f"[VIEW] Confirmation page accessed for non-existent reservation {booking_id}")
        print(f"[VIEW] Confirmation page accessed for non-existent reservation {booking_id}")
        flash("Reservation not found. Please create a new booking.", "error")
        return redirect(url_for("home"))

    app.logger.info(f"[VIEW] Confirmation page accessed for reservation {booking_id} - Guest: {reservation['name']}")
    print(f"[VIEW] Confirmation page accessed for reservation {booking_id} - Guest: {reservation['name']}")

    note = (
        f"Your table for {reservation['people']} is confirmed for "
        f"{reservation['date']} at {reservation['time']}. "
        "Ask for terrace seating to enjoy the hillside view."
    )

    return render_template("confirmation.html", reservation=reservation, note=note)


@app.route("/cancel/<booking_id>", methods=["POST"])
def cancel(booking_id: str):
    """Cancel an existing reservation and free up its table slot."""
    reservations = get_reservations()
    reservation = next((r for r in reservations if r["id"] == booking_id), None)
    if not reservation:
        flash("Reservation not found. Please create a new booking.", "error")
        return redirect(url_for("home"))

    if reservation.get("status") == "cancelled":
        flash("This reservation is already cancelled.", "info")
        return redirect(url_for("confirmation", booking_id=booking_id))

    availability = get_availability()
    update_slot_occupancy(availability, reservation["date"], reservation["time"], -1)
    reservation["status"] = "cancelled"

    persist_reservations(reservations)
    persist_availability(availability)

    app.logger.info(
        f"[CANCEL] Reservation {booking_id} cancelled - "
        f"Guest: {reservation['name']}, Date: {reservation['date']}, Time: {reservation['time']}"
    )
    print(f"[CANCEL] Reservation {booking_id} cancelled - Guest: {reservation['name']}, Date: {reservation['date']}, Time: {reservation['time']}")

    flash("Your reservation has been cancelled.", "success")
    return redirect(url_for("confirmation", booking_id=booking_id))


@app.route("/reservations")
def reservations():
    records = sorted(
        get_reservations(),
        key=lambda r: r.get("createdAt", ""),
        reverse=True,
    )
    availability = get_availability()
    app.logger.info(f"[VIEW] Reservations page accessed - {len(records)} total reservations")
    print(f"[VIEW] Reservations page accessed - {len(records)} total reservations")
    return render_template(
        "reservations.html",
        reservations=records,
        memory=availability,
    )


@app.route("/delete/<booking_id>", methods=["POST"])
def delete(booking_id: str):
    """Delete an existing reservation completely from the system."""
    reservations = get_reservations()
    reservation = next((r for r in reservations if r["id"] == booking_id), None)
    if not reservation:
        app.logger.warning(f"[DELETE] Reservation {booking_id} not found")
        print(f"[DELETE] Reservation {booking_id} not found")
        flash("Reservation not found.", "error")
        return redirect(url_for("reservations"))

    # Free up the table slot if reservation was confirmed
    if reservation.get("status") != "cancelled":
        availability = get_availability()
        update_slot_occupancy(availability, reservation["date"], reservation["time"], -1)
        persist_availability(availability)

    # Send deletion email
    if reservation.get("email"):
        send_deletion_email(reservation["email"], reservation["name"], reservation)

    # Remove reservation from list
    reservations = [r for r in reservations if r["id"] != booking_id]
    persist_reservations(reservations)

    app.logger.info(
        f"[DELETE] Reservation {booking_id} deleted - "
        f"Guest: {reservation['name']}, Date: {reservation['date']}, Time: {reservation['time']}"
    )
    print(f"[DELETE] Reservation {booking_id} deleted - Guest: {reservation['name']}, Date: {reservation['date']}, Time: {reservation['time']}")

    flash("Reservation has been permanently deleted.", "success")
    return redirect(url_for("reservations"))


@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    # Expecting 'messages' list from frontend: [{"role": "user", "content": "..."}, ...]
    history = data.get("messages", [])
    if not history:
        # Fallback for single message
        user_message = (data.get("message") or "").strip()
        if user_message:
            history = [{"role": "user", "content": user_message}]

    if not history:
        return jsonify({"error": "Message is required."}), 400

    if not GROQ_API_KEY:
        return jsonify({"error": "Groq API key not configured."}), 500

    # New single agent for the chat flow
    agent = BellaVistaAgent()
    
    # Check if this is a 'concierge' chat (from my_booking) or 'booking' chat
    # We can infer this if the user is asking about menu or if the history has the specific system prompt.
    # For now, we'll let the agent handle it generally, but we could pass a 'mode' flag in the future.
    # The updated Prompt in app.py now covers both cases (booking flow + menu queries).
    
    try:
        response_data = agent.process_conversation(history, user_id=session.get("user_id"))
        
        # Log to memory (simplified for history)
        append_memory_log(
            {
                "ts": dt.datetime.utcnow().isoformat() + "Z",
                "history_length": len(history),
                "last_user_message": history[-1].get("content") if history else "",
                "response": response_data,
            }
        )

        # Structure response for frontend: { "reply": "...", ... }
        return jsonify(response_data)
    except requests.RequestException as exc:  # pragma: no cover
        return jsonify({"error": f"Upstream error: {exc}"}), 502
    except Exception as exc:  # pragma: no cover
        app.logger.error(f"Agent Error: {exc}")
        return jsonify({"error": "Internal agent error."}), 500


@app.route("/api/email", methods=["POST"])
def email_stub():
    """
    Placeholder email process endpoint.
    In production, replace this with real SMTP or transactional email service.
    """
    data = request.get_json(silent=True) or {}
    guest = (data.get("name") or "Guest").strip()
    email = (data.get("email") or "").strip()
    message = data.get("message") or "Bella Vista reservation confirmation."

    if not email or "@" not in email:
        return jsonify({"error": "Valid email is required."}), 400

    # Simulate sending by logging to server stdout
    app.logger.info("Email dispatch requested for %s to %s: %s", guest, email, message)
    return jsonify({"ok": True, "status": "queued"})


def initialize_storage() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    if not RESERVATIONS_PATH.exists():
        save_json(RESERVATIONS_PATH, [])
    if not AVAILABILITY_PATH.exists():
        save_json(AVAILABILITY_PATH, DEFAULT_AVAILABILITY)
    if not CHAT_MEMORY_PATH.exists():
        CHAT_MEMORY_PATH.touch()


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        
        reservations = get_reservations()
        # Find user with matching credentials and active booking
        user = next((r for r in reservations if r.get("username") == username and r.get("password") == password), None)
        
        if user:
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("my_booking"))
        else:
            flash("Invalid username or password.", "error")
            
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))


@app.route("/my-booking")
def my_booking():
    user_id = session.get("user_id")
    if not user_id:
        flash("Please log in to view your booking.", "error")
        return redirect(url_for("login"))
    
    reservations = get_reservations()
    reservation = next((r for r in reservations if r["id"] == user_id), None)
    
    if not reservation:
        session.clear()
        flash("Booking not found.", "error")
        return redirect(url_for("login"))
        
    return render_template("my_booking.html", reservation=reservation)


@app.route("/client-cancel/<booking_id>", methods=["POST"])
def client_cancel(booking_id: str):
    """Allow client to cancel their own booking."""
    # Security check: ensure the cancelled booking matches the logged-in user
    if session.get("user_id") != booking_id:
         flash("Unauthorized action.", "error")
         return redirect(url_for("my_booking"))

    reservations = get_reservations()
    reservation = next((r for r in reservations if r["id"] == booking_id), None)
    
    if not reservation:
        flash("Booking not found.", "error")
        return redirect(url_for("my_booking"))

    if reservation.get("status") == "cancelled":
        flash("This booking is already cancelled.", "info")
        return redirect(url_for("my_booking"))

    # Free up the table slot
    availability = get_availability()
    update_slot_occupancy(availability, reservation["date"], reservation["time"], -1)
    persist_availability(availability)

    # Update status to cancelled
    reservation["status"] = "cancelled"
    
    # Send cancellation email (using existng function for now, or adapt if needed)
    if reservation.get("email"):
         # We can reuse send_deletion_email logic but maybe rename/adjust text later or just use it as "Cancellation"
         # Ideally we should have a `send_cancellation_email` but the user asked for "Cancel" in place of "Delete"
         # existing send_deletion_email says "Reservation Cancellation" in subject/body so it works fine.
         send_deletion_email(reservation["email"], reservation["name"], reservation)

    persist_reservations(reservations)
    
    app.logger.info(f"[CLIENT-CANCEL] Booking {booking_id} cancelled by user.")
    flash("Your booking has been cancelled.", "success")
    # DO NOT logout the user
    return redirect(url_for("my_booking"))


@app.route("/update-booking/<booking_id>", methods=["POST"])
def update_booking(booking_id: str):
    """Allow client to update Booking Name, Date, or Time."""
    if session.get("user_id") != booking_id:
        flash("Unauthorized action.", "error")
        return redirect(url_for("my_booking"))

    reservations = get_reservations()
    reservation = next((r for r in reservations if r["id"] == booking_id), None)
    
    if not reservation:
         flash("Booking not found.", "error")
         return redirect(url_for("my_booking"))

    updates_made = False
    
    # 1. Update Name
    new_name = request.form.get("guest_name", "").strip()
    if new_name and new_name != reservation["name"]:
        reservation["name"] = new_name
        # Update session name too if needed
        session["user_name"] = new_name
        updates_made = True

    # 2. Update Date/Time
    new_date = request.form.get("date")
    new_time = request.form.get("time")
    
    if new_date and new_time:
         # Check if changed
         if new_date != reservation["date"] or new_time != reservation["time"]:
             # Check validity
             try:
                 date_val = dt.date.fromisoformat(new_date)
                 if date_val < dt.date.today():
                     flash("Cannot move booking to the past.", "error")
                     return redirect(url_for("my_booking"))
                 
                 if new_time not in CONFIG["slots"]:
                     flash("Invalid time slot selected.", "error")
                     return redirect(url_for("my_booking"))

                 # Check availability for NEW slot
                 availability = get_availability()
                 
                 # First, free the OLD slot temporarily
                 update_slot_occupancy(availability, reservation["date"], reservation["time"], -1)
                 
                 # Check new slot capacity
                 if tables_remaining(availability, new_date, new_time) <= 0:
                     # Revert old slot occupancy
                     update_slot_occupancy(availability, reservation["date"], reservation["time"], 1)
                     flash("Selected slot is fully booked. Please choose another.", "error")
                     persist_availability(availability) # Just in case
                     return redirect(url_for("my_booking"))
                 
                 # Book NEW slot
                 update_slot_occupancy(availability, new_date, new_time, 1)
                 
                 reservation["date"] = new_date
                 reservation["time"] = new_time
                 persist_availability(availability)
                 updates_made = True
                 
             except ValueError:
                 flash("Invalid date format.", "error")
                 return redirect(url_for("my_booking"))

    if updates_made:
        persist_reservations(reservations)
        flash("Your booking details have been updated.", "success")
    else:
        # flash("No changes made.", "info")
        pass

    return redirect(url_for("my_booking"))


if __name__ == "__main__":
    initialize_storage()
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))

