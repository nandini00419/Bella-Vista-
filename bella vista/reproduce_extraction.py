
import requests
import json
import time

def test_full_extraction():
    url = "http://localhost:5000/api/chat"
    # Complex single message containing ALL details
    complex_msg = "I'd like to book a rooftop table for 5 people on 27th December 2025 at 11:00 PM. My name is Test User, 9876543210, test@example.com."
    
    payload = {
        "messages": [
            {"role": "user", "content": complex_msg}
        ]
    }
    
    try:
        print(f"Sending complex request to {url}...")
        response = requests.post(url, json=payload, timeout=60)
        print(f"Status Code: {response.status_code}")
        
        data = response.json()
        print(f"Response Body: {json.dumps(data, indent=2)}")
        
        collected = data.get("collected_data", {})
        action = data.get("action")
        
        # Check normalization
        if "number_of_guests" in collected or "booking_type" in collected:
            print("❌ FAIL: Keys NOT normalized (found 'number_of_guests' or 'booking_type').")
        else:
            print("✅ PASS: Keys appear normalized (no 'number_of_guests' etc).")

        # Check Extraction
        if collected.get("people") == 5 and collected.get("type") == "rooftop" and collected.get("date") == "2025-12-27":
             print("✅ PASS: All entities extracted correctly.")
        else:
             print(f"❌ FAIL: Extraction incomplete. Got: {collected}")

        # Check Action
        if action == "finalize_booking" or action == "finalize_table":
            print("✅ PASS: Action is finalize_booking.")
        else:
            print(f"⚠️ WARNING: Action is '{action}'. AI might be asking for confirmation even if it has data.")


    except Exception as e:
        print(f"Request failed: {e}")

if __name__ == "__main__":
    test_full_extraction()
