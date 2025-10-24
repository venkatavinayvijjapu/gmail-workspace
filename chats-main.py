import os
import json
import time
import http.client
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Google Chat API Scope
# SCOPES = ['https://www.googleapis.com/auth/chat.messages.readonly']
SCOPES = [
    'https://www.googleapis.com/auth/chat.messages.readonly',
    'https://www.googleapis.com/auth/chat.spaces.readonly'
]


def get_credentials():
    """
    Authenticate the user and return OAuth credentials.
    """
    creds = None
    if os.path.exists('chat_token.json'):
        creds = Credentials.from_authorized_user_file('chat_token.json', SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('chat_token.json', 'w') as token:
            token.write(creds.to_json())
    
    return creds

def list_recent_messages(creds, max_results=10):
    """
    Lists the most recent messages from Google Chat.
    """
    from googleapiclient.discovery import build
    chat_service = build("chat", "v1", credentials=creds)

    print(f"Fetching {max_results} latest chat messages...\n")
    messages_data = []

    # 'spaces' are like chat rooms or DMs
    spaces = chat_service.spaces().list().execute()
    spaces_list = spaces.get("spaces", [])

    if not spaces_list:
        print("No chat spaces found.")
        return []

    for space in spaces_list[:3]:  # Limit to a few spaces for demo
        space_name = space.get("name")
        space_display = space.get("displayName", "Direct Message")

        # Fetch messages
        messages = chat_service.spaces().messages().list(space=space_name, pageSize=max_results).execute()
        for msg in messages.get("messages", []):
            text = msg.get("text", "")
            sender = msg.get("sender", {}).get("displayName", "Unknown")
            messages_data.append(f"[{space_display}] {sender}: {text}")

    if not messages_data:
        print("No messages found.")
    else:
        for m in messages_data:
            print(m)

    return messages_data

def summarize_with_gemini(messages, user_prompt):
    """
    Sends chat messages to Gemini API for summarization or Q&A.
    """
    print("\nSending chat data to Gemini for summarization...")

    apiKey = "AIzaSyBPdicWC95YoCzokwS6V_pV8KR2lITyw1M"
    host = "generativelanguage.googleapis.com"
    model = "gemini-2.5-flash-preview-09-2025"
    url = f"/v1beta/models/{model}:generateContent?key={apiKey}"

    combined_text = "\n".join(messages)
    full_prompt = f"{user_prompt}\n\nChat messages:\n{combined_text}"

    payload = {
        "contents": [{"parts": [{"text": full_prompt}]}],
        "systemInstruction": {
            "parts": [{
                "text": "You are an assistant analyzing Google Chat messages. Respond only using the provided chat data."
            }]
        }
    }

    headers = {'Content-Type': 'application/json'}
    body = json.dumps(payload)

    for attempt in range(5):
        try:
            conn = http.client.HTTPSConnection(host)
            conn.request("POST", url, body, headers)
            response = conn.getresponse()
            response_data = response.read().decode('utf-8')
            conn.close()

            if response.status == 200:
                response_json = json.loads(response_data)
                candidate = response_json.get('candidates', [{}])[0]
                parts = candidate.get('content', {}).get('parts', [{}])
                return parts[0].get('text', 'No response text found.')
            else:
                print(f"Error {response.status}: {response_data}")
                time.sleep(2 ** attempt)
        except Exception as e:
            print(f"Error calling Gemini: {e}")
            time.sleep(2 ** attempt)

    return "Error: Failed after retries."

def main():
    creds = get_credentials()
    user_prompt = input("Enter your prompt (e.g., 'Summarize chats with John', 'Find meeting updates'): ")

    chat_messages = list_recent_messages(creds, max_results=10)

    if chat_messages:
        summary = summarize_with_gemini(chat_messages, user_prompt)
        print("\n===== Gemini Response =====")
        print(summary)
        print("===========================")
    else:
        print("No chat messages found.")

if __name__ == "__main__":
    main()
