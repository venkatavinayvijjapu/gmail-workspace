import os
import json
import time
import http.client
import base64  # <-- 1. ADD THIS IMPORT
import re      # <-- 1. ADD THIS IMPORT
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# 2. CHANGE THE SCOPES TO GMAIL
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']


def get_credentials():
    """
    Authenticate the user and return OAuth credentials.
    (This function works as-is, but will use the new SCOPES)
    """
    creds = None
    # We use 'gmail_token.json' for clarity
    if os.path.exists('gmail_token.json'):
        creds = Credentials.from_authorized_user_file('gmail_token.json', SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('gmail_token.json', 'w') as token:
            token.write(creds.to_json())
    
    return creds

# 3. REPLACE THE ENTIRE list_recent_messages FUNCTION
def list_recent_messages(creds, max_results=10):
    """
    Lists the most recent chat messages from the Gmail API (Label: CHAT).
    """
    gmail_service = build("gmail", "v1", credentials=creds)

    print(f"Fetching {max_results} latest chat messages from Gmail (Chats label)...\n")
    messages_data = []

    try:
        # 1. List messages with the 'CHAT' label
        results = gmail_service.users().messages().list(
            userId='me', 
            labelIds=['CHAT'], 
            maxResults=max_results
        ).execute()
        
        messages_list = results.get("messages", [])

        if not messages_list:
            print("No chat messages found in your Gmail account.")
            return []

        # Process messages in reverse order to get oldest-to-newest for context
        messages_list.reverse() 

        for msg_stub in messages_list:
            # 2. Get the full message for each ID
            msg = gmail_service.users().messages().get(
                userId='me', 
                id=msg_stub['id']
            ).execute()

            # 3. Parse the sender
            headers = msg.get('payload', {}).get('headers', [])
            sender = "Unknown"
            for h in headers:
                if h['name'] == 'From':
                    # Clean up sender name, e.g., "John Doe <john.doe@gmail.com>" -> "John Doe"
                    match = re.search(r'^(.*?)\s*<', h['value'])
                    if match:
                        sender = match.group(1).strip('" ')
                    else:
                        sender = h['value']
                    break
            
            # 4. Parse the message body (it's base64 encoded)
            text = ""
            try:
                payload = msg.get('payload')
                if 'parts' in payload:
                    # Chat messages are usually simple text/plain
                    data = payload['parts'][0]['body']['data']
                else:
                    data = payload['body']['data']
                
                # Decode from base64
                text = base64.urlsafe_b64decode(data).decode('utf-8')

            except Exception as e:
                # Fallback to snippet if parsing fails (e.g., non-text message)
                text = msg.get('snippet', f"Could not parse message: {e}")

            messages_data.append(f"[{sender}]: {text}")

        if not messages_data:
            print("No parseable messages found.")
        else:
            for m in messages_data:
                print(m)

        return messages_data

    except Exception as e:
        print(f"An error occurred with the Gmail API: {e}")
        return []

def summarize_with_gemini(messages, user_prompt):
    """
    Sends chat messages to Gemini API for summarization or Q&A.
    (This function works as-is)
    """
    
    # --- SECURITY WARNING ---
    # You should not hardcode your API key in the script.
    # Use environment variables (os.environ.get('GEMINI_API_KEY')) instead.
    # apiKey = "AIzaSyBPdicWC95YoCzokwS6V_pV8KR2lITyw1M"
    
    # Using environment variable is safer:
    apiKey = os.environ.get('GEMINI_API_KEY')
    if not apiKey:
        print("Error: GEMINI_API_KEY environment variable not set.")
        print("Please set it: export GEMINI_API_KEY='Your_Key_Here'")
        return "Error: Missing Gemini API Key."

    print("\nSending chat data to Gemini for summarization...")
    
    host = "generativelanguage.googleapis.com"
    # Note: Model names can change. As of late 2024, gemini-1.5-flash-latest is preferred
    model = "gemini-1.5-flash-latest" 
    url = f"/v1beta/models/{model}:generateContent?key={apiKey}"

    combined_text = "\n".join(messages)
    full_prompt = f"{user_prompt}\n\nHere is the recent chat history:\n{combined_text}"

    payload = {
        "contents": [{"parts": [{"text": full_prompt}]}],
        "systemInstruction": {
            "parts": [{
                "text": "You are a helpful assistant. You will be given a list of chat messages. Answer the user's prompt based *only* on the chat messages provided."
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
    if not creds:
        print("Could not authenticate. Exiting.")
        return

    user_prompt = input("Enter your prompt (e.g., 'Summarize my chats', 'What did John say?'): ")

    chat_messages = list_recent_messages(creds, max_results=20) # Increased max_results

    if chat_messages:
        summary = summarize_with_gemini(chat_messages, user_prompt)
        print("\n===== Gemini Response =====")
        print(summary)
        print("===========================")
    else:
        print("No chat messages were found to summarize.")

if __name__ == "__main__":
    main()