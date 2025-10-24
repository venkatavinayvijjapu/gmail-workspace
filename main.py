import os.path
import http.client
import json
import time
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Define the SCOPES (what permissions you're asking for).
# 'readonly' is perfect for "getting" chats/messages.
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

def get_credentials():
    """
    Handles user authentication and returns valid credentials.
    """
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

def list_latest_messages(service, max_results=5):
    """
    Lists the latest messages/chats and returns them as a list of strings.
    """
    print(f"Getting the latest {max_results} messages...\n")
    
    # Call the Gmail API to list messages
    # To get 'Chats', change labelIds to ['CHAT']
    results = service.users().messages().list(
        userId='me', 
        labelIds=['INBOX'],  # <-- Change this to ['CHAT'] for chats
        maxResults=max_results
    ).execute()
    
    messages = results.get('messages', [])

    if not messages:
        print("No messages found in 'INBOX'.")
        print("Tip: If you wanted chats, edit app.py and change 'INBOX' to 'CHAT'.")
        return []

    email_content_list = []
    print("--- Fetched Messages ---")
    for msg_stub in messages:
        msg_id = msg_stub['id']
        
        # Get the full message, but only the metadata (headers + snippet)
        msg = service.users().messages().get(
            userId='me', 
            id=msg_id, 
            format='metadata'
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

        # Format for the AI
        email_text = (
            f"From: {from_sender}\n"
            f"Subject: {subject}\n"
            f"Snippet: {snippet.strip()}\n"
        )
        email_content_list.append(email_text)
        
        # Also print to user
        print("-------------------------------------------------")
        print(email_text)
        print("-------------------------------------------------\n")

    return email_content_list

def get_summary_from_gemini(email_content_list, user_prompt):
    """
    Sends the email content and a user prompt to the Gemini API for summarization.
    Implements exponential backoff for retries.
    """
    print("Sending emails to AI for summarization...")
    
    # As per instructions, apiKey is an empty string
    apiKey = "AIzaSyBPdicWC95YoCzokwS6V_pV8KR2lITyw1M" 
    host = "generativelanguage.googleapis.com"
    model = "gemini-2.5-flash-preview-09-2025"
    url = f"/v1beta/models/{model}:generateContent?key={apiKey}"

    # Combine the user prompt and the email data
    combined_emails = "\n---\n".join(email_content_list)
    full_prompt = f"{user_prompt}\n\nHere are the emails:\n\n{combined_emails}"

    # Construct the payload
    payload = {
        "contents": [{
            "parts": [{
                "text": full_prompt
            }]
        }],
        "systemInstruction": {
            "parts": [{
                "text": "You are a helpful assistant. A user will provide you with a list of email snippets and a prompt. Your job is to answer the user's prompt based *only* on the provided email snippets."
            }]
        }
    }
    
    headers = {'Content-Type': 'application/json'}
    body = json.dumps(payload)
    
    max_retries = 5
    delay = 1  # Start with 1 second delay
    
    for attempt in range(max_retries):
        try:
            conn = http.client.HTTPSConnection(host)
            conn.request("POST", url, body, headers)
            response = conn.getresponse()
            
            response_body = response.read().decode('utf-8')
            response_json = json.loads(response_body)

            if response.status == 200:
                # Successfully got a response
                candidate = response_json.get('candidates', [{}])[0]
                content = candidate.get('content', {}).get('parts', [{}])[0]
                summary = content.get('text', 'Error: Could not parse summary from response.')
                conn.close()
                return summary
            
            elif response.status in (429, 500, 503):
                # Rate limited or server error, time to retry
                print(f"Attempt {attempt + 1}: Received status {response.status}. Retrying in {delay}s...")
                time.sleep(delay)
                delay *= 2  # Exponential backoff
            
            else:
                # Some other error
                print(f"Error: Received status {response.status}")
                print(response_body)
                conn.close()
                return f"Error: Failed to get summary. Status: {response.status}\nBody: {response_body}"
        
        except Exception as e:
            print(f"An error occurred during API call: {e}")
            if attempt < max_retries - 1:
                print(f"Retrying in {delay}s...")
                time.sleep(delay)
                delay *= 2
            else:
                return f"Error: All retry attempts failed. Last error: {e}"
        finally:
            if 'conn' in locals() and conn:
                conn.close()

    return "Error: All retry attempts failed."

def main():
    """
    The main function to run our application.
    """
    creds = get_credentials()
    
    try:
        service = build('gmail', 'v1', credentials=creds)

        # Get the user's prompt
        user_prompt = input("Enter your prompt (e.g., 'Summarize these emails', 'What is the main topic?'): ")
        
        # Get email data
        email_data = list_latest_messages(service, max_results=5)

        if email_data:
            # Get summary from Gemini
            summary = get_summary_from_gemini(email_data, user_prompt)
            
            print("\n========== AI Summary ==========")
            print(summary)
            print("================================\n")
        else:
            print("No emails to summarize.")

    except HttpError as error:
        print(f'An error occurred: {error}')

if __name__ == '__main__':
    main()

