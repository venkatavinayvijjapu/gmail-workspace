import os.path
import http.client
import json
import time
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

# Your Gemini API key
GEMINI_API_KEY = "AIzaSyBPdicWC95YoCzokwS6V_pV8KR2lITyw1M"
GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_MODEL = "gemini-2.5-flash-preview-09-2025"

# ---------- AUTH ----------

def get_credentials():
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
        
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                'credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.json', 'w') as token:
            token.write(creds.to_json())
    return creds

# ---------- GEMINI CALL HELPERS ----------

def call_gemini_api(prompt_text):
    """Calls Gemini with a text prompt and returns JSON output if possible."""
    conn = http.client.HTTPSConnection(GEMINI_HOST)
    url = f"/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "systemInstruction": {
            "parts": [{"text": "You are an assistant that outputs clear, structured JSON for Gmail search queries."}]
        }
    }

    headers = {'Content-Type': 'application/json'}
    body = json.dumps(payload)
    conn.request("POST", url, body, headers)
    response = conn.getresponse()
    data = response.read().decode()
    conn.close()

    try:
        response_json = json.loads(data)
        text = response_json['candidates'][0]['content']['parts'][0]['text']
        return text
    except Exception:
        return data

# ---------- INTENT DETECTION VIA GEMINI ----------
def get_gmail_intent_from_gemini(user_prompt):
    """
    Uses Gemini to interpret the user query into Gmail search intent.
    Handles API errors and returns safe defaults.
    """
    system_prompt = f"""
    The user will ask you something related to their Gmail inbox.
    Output ONLY a JSON object with:
    - "query": Gmail search query (e.g., "from:john", "subject:project")
    - "label": always "INBOX"
    - "max_results": integer (default 5)

    Example:
    Input: "Show me recent mails from HR about policy changes"
    Output: {{"query": "from:HR policy changes", "label": "INBOX", "max_results": 5}}
    """

    prompt = f"{system_prompt}\nUser Query: {user_prompt}"

    try:
        response_text = call_gemini_api(prompt)

        # If Gemini returned an error object
        if isinstance(response_text, dict) and "error" in response_text:
            print("⚠️ Gemini API returned an error:", response_text["error"]["message"])
            return {"query": "", "label": "INBOX", "max_results": 5}

        # Try to extract JSON from text response
        start = response_text.find("{")
        end = response_text.rfind("}") + 1
        if start == -1 or end == -1:
            raise ValueError("No valid JSON found in response")

        json_text = response_text[start:end]
        intent = json.loads(json_text)

        # Ensure required keys exist
        intent.setdefault("label", "INBOX")
        intent.setdefault("query", "")
        intent.setdefault("max_results", 5)

        return intent

    except Exception as e:
        print("⚠️ Could not interpret intent from Gemini. Using default.")
        print("Error details:", e)
        return {"query": "", "label": "INBOX", "max_results": 5}

# ---------- GMAIL FETCH ----------

def list_messages(service, label_id, search_query="", max_results=5):
    print(f"\n🔍 Fetching messages for query: '{search_query}'\n")
    results = service.users().messages().list(
        userId='me', 
        labelIds=[label_id], 
        q=search_query, 
        maxResults=max_results
    ).execute()

    messages = results.get('messages', [])
    if not messages:
        print(f"No messages found for query: '{search_query}'")
        return []

    email_content_list = []
    for msg_stub in messages:
        msg = service.users().messages().get(
            userId='me', id=msg_stub['id'], format='metadata'
        ).execute()
        snippet = msg.get('snippet', 'No snippet available.')
        headers = msg['payload']['headers']
        subject = "No Subject"
        from_sender = "Unknown Sender"
        for header in headers:
            if header['name'] == 'Subject':
                subject = header['value']
            if header['name'] == 'From':
                from_sender = header['value'].split('<')[0].strip()
        text = f"From: {from_sender}\nSubject: {subject}\nSnippet: {snippet.strip()}\n"
        email_content_list.append(text)
    return email_content_list

# ---------- GEMINI SUMMARIZATION ----------

def get_summary_from_gemini(email_content_list, user_prompt):
    combined_emails = "\n---\n".join(email_content_list)
    full_prompt = f"{user_prompt}\n\nHere are the emails:\n\n{combined_emails}"

    conn = http.client.HTTPSConnection(GEMINI_HOST)
    url = f"/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

    payload = {
        "contents": [{"parts": [{"text": full_prompt}]}],
        "systemInstruction": {
            "parts": [{"text": "You are a helpful assistant that summarizes Gmail email snippets based only on given content."}]
        }
    }

    headers = {'Content-Type': 'application/json'}
    body = json.dumps(payload)
    conn.request("POST", url, body, headers)
    response = conn.getresponse()
    data = response.read().decode()
    conn.close()

    try:
        response_json = json.loads(data)
        text = response_json['candidates'][0]['content']['parts'][0]['text']
        return text
    except Exception as e:
        return f"Error parsing Gemini summary response: {data}"

# ---------- MAIN ----------

def main():
    creds = get_credentials()
    service = build('gmail', 'v1', credentials=creds)

    user_prompt = input("Enter your query (e.g., 'Get latest mails from HR'): ")

    # Step 1: Ask Gemini to interpret the intent
    intent = get_gmail_intent_from_gemini(user_prompt)
    print("\n🧠 Gemini Intent:", intent)

    # Step 2: Fetch messages from Gmail
    emails = list_messages(service, label_id=intent["label"], search_query=intent["query"], max_results=intent["max_results"])

    # Step 3: Summarize
    if emails:
        summary = get_summary_from_gemini(emails, user_prompt)
        print("\n========== ✉️ AI Summary ==========")
        print(summary)
        print("===================================\n")
    else:
        print("No emails found matching your query.")

if __name__ == '__main__':
    main()
