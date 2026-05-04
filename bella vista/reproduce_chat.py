
import requests
import time
import sys

BASE_URL = "http://localhost:5000"

def test_menu():
    print("\n[TEST] Testing Menu Query...")
    try:
        # 1. Ask for Menu
        resp = requests.post(f"{BASE_URL}/api/chat", json={
            "messages": [{"role": "user", "content": "Show me the menu"}]
        })
        data = resp.json()
        reply = data.get("reply", "")
        
        print(f"Reply: {reply}")
        
        if "₹" in reply:
            print("PASS: INR symbol found.")
        else:
            print("FAIL: INR symbol NOT found.")
            
        if "$" in reply:
             print("FAIL: Dollar symbol found.")
        else:
             print("PASS: Dollar symbol NOT found.")

    except Exception as e:
        print(f"ERROR: {e}")

def test_options_flow():
    print("\n[TEST] Testing Options Flow...")
    try:
        # 1. Start Booking
        resp = requests.post(f"{BASE_URL}/api/chat", json={
            "messages": [{"role": "user", "content": "I want to book a table"}]
        })
        data = resp.json()
        options = data.get("options", [])
        print(f"Q1 Options ({len(options)}): {options}")
        
        if len(options) == 4:
            print("PASS: Exactly 4 options returned.")
        else:
            print(f"FAIL: Expected 4 options, got {len(options)}.")

    except Exception as e:
        print(f"ERROR: {e}")

if __name__ == "__main__":
    # Wait for server to be ready
    print("Waiting for server...")
    for _ in range(5):
        try:
            requests.get(BASE_URL)
            break
        except:
            time.sleep(1)
            
    test_menu()
    test_options_flow()
