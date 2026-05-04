
import requests
import json
import sys

def test_chat():
    url = "http://localhost:5000/api/chat"
    payload = {
        "messages": [
            {"role": "user", "content": "I am interested in Room Booking."},
            {"role": "assistant", "content": "Sure, I can help with that. What date and time?"},
            {"role": "user", "content": "fro 31st december 2025 for 6 members at 1:00 pm name- nandini, 7874632167, gungungupta1918@gmail.com"}
        ]
    }
    
    try:
        print(f"Sending request to {url}...")
        response = requests.post(url, json=payload, timeout=30)
        print(f"Status Code: {response.status_code}")
        print(f"Response Body: {response.text}")
    except Exception as e:
        print(f"Request failed: {e}")

if __name__ == "__main__":
    test_chat()
