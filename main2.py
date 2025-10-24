import os
import json
import base64
import http.client
from email.mime.text import MIMEText
from typing import TypedDict, List, Literal
from langgraph.graph import StateGraph, END

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# ===== CONFIG =====
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/chat.bot",
    "https://www.googleapis.com/auth/chat.spaces.readonly",
    "https://www.googleapis.com/auth/chat.messages.readonly",
]

# SCOPES = [
#     "https://www.googleapis.com/auth/gmail.readonly",
#     "https://www.googleapis.com/auth/gmail.send"
# ]
GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_MODEL = "gemini-2.5-flash-preview-09-2025"
GEMINI_API_KEY = "AIzaSyBPdicWC95YoCzokwS6V_pV8KR2lITyw1M"

# ===== AUTH =====
def get_credentials():
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open("token.json", "w") as token:
            token.write(creds.to_json())
    return creds

# ===== GEMINI CALL =====
def call_gemini(prompt):
    conn = http.client.HTTPSConnection(GEMINI_HOST)
    url = f"/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]})
    conn.request("POST", url, body=payload, headers={"Content-Type": "application/json"})
    data = conn.getresponse().read().decode()
    conn.close()
    try:
        return json.loads(data)["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return data

# ===== GMAIL TOOLS =====
def fetch_emails(service, query, max_results=5):
    results = service.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    messages = results.get("messages", [])
    emails = []
    for m in messages:
        msg = service.users().messages().get(userId="me", id=m["id"], format="metadata").execute()
        headers = msg["payload"]["headers"]
        subject = next((h["value"] for h in headers if h["name"] == "Subject"), "")
        sender = next((h["value"] for h in headers if h["name"] == "From"), "")
        snippet = msg.get("snippet", "")
        emails.append({"id": msg["id"], "subject": subject, "sender": sender, "snippet": snippet})
    return emails

def send_reply(service, to_email, subject, reply_text, thread_id=None):
    msg = MIMEText(reply_text)
    msg["To"] = to_email
    msg["Subject"] = "Re: " + subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    body = {"raw": raw}
    if thread_id:
        body["threadId"] = thread_id
    service.users().messages().send(userId="me", body=body).execute()
    print(f"✅ Reply sent to {to_email}")

# ===== LANGGRAPH STATE =====
class GmailState(TypedDict):
    user_prompt: str
    intent: Literal["read", "summarize", "reply", "reply_with_confirmation"]
    query: str
    emails: List[dict]
    summary: str
    ai_reply: str
    confirm_send: bool

# ===== NODES =====
def interpret_intent(state: GmailState) -> GmailState:
    system_prompt = """
    Interpret the user's Gmail intent.
    Output JSON only with these keys:
    {
      "intent": "read" | "summarize" | "reply" | "reply_with_confirmation",
      "query": "..."
    }
    Examples:
    "Get my latest emails" → {"intent":"read", "query":"in:inbox"}
    "Summarize mails from HR" → {"intent":"summarize", "query":"from:HR"}
    "Reply to the latest HR mail" → {"intent":"reply_with_confirmation","query":"from:HR"}
    """
    text = call_gemini(f"{system_prompt}\nUser: {state['user_prompt']}")
    try:
        js = json.loads(text[text.find("{"):text.rfind("}")+1])
        state["intent"] = js.get("intent", "read")
        state["query"] = js.get("query", "")
    except:
        state["intent"], state["query"] = "read", state["user_prompt"]
    return state

def fetch_emails_node(state: GmailState) -> GmailState:
    creds = get_credentials()
    service = build("gmail", "v1", credentials=creds)
    state["emails"] = fetch_emails(service, query=state["query"])
    return state

def summarize_node(state: GmailState) -> GmailState:
    emails = state["emails"]
    if not emails:
        state["summary"] = "No emails found."
        return state
    text = "\n---\n".join([f"From:{e['sender']} Subject:{e['subject']} Snippet:{e['snippet']}" for e in emails])
    prompt = f"Summarize these emails:\n{text}"
    state["summary"] = call_gemini(prompt)
    return state

def generate_reply_node(state: GmailState) -> GmailState:
    if not state["emails"]:
        state["ai_reply"] = "No emails found to reply to."
        return state
    email_text = state["emails"][0]["snippet"]
    prompt = f"Write a short professional reply to this email:\n{email_text}"
    state["ai_reply"] = call_gemini(prompt)
    return state

def confirm_reply_node(state: GmailState) -> GmailState:
    print("\n💬 Suggested reply:\n")
    print(state["ai_reply"])
    user_input = input("\nDo you want to send this reply? (yes/no): ").strip().lower()
    state["confirm_send"] = user_input in ["yes", "y"]
    return state

def send_reply_node(state: GmailState) -> GmailState:
    if not state.get("confirm_send"):
        print("❌ Reply cancelled.")
        return state
    creds = get_credentials()
    service = build("gmail", "v1", credentials=creds)
    first = state["emails"][0]
    send_reply(service, first["sender"], first["subject"], state["ai_reply"])
    return state

# ===== BUILD GRAPH =====
graph = StateGraph(GmailState)

graph.add_node("interpret_intent", interpret_intent)
graph.add_node("fetch_emails", fetch_emails_node)
graph.add_node("summarize", summarize_node)
graph.add_node("generate_reply", generate_reply_node)
graph.add_node("confirm_reply", confirm_reply_node)
graph.add_node("send_reply", send_reply_node)

# Entry & routes
graph.set_entry_point("interpret_intent")
graph.add_edge("interpret_intent", "fetch_emails")

# Conditional branching
def route_after_fetch(state: GmailState):
    intent = state["intent"]
    if intent == "summarize":
        return "summarize"
    elif intent in ["reply", "reply_with_confirmation"]:
        return "generate_reply"
    else:
        return END

graph.add_conditional_edges("fetch_emails", route_after_fetch)
graph.add_edge("summarize", END)
graph.add_edge("generate_reply", "confirm_reply")
graph.add_conditional_edges("confirm_reply", lambda s: "send_reply" if s.get("confirm_send") else END)
graph.add_edge("send_reply", END)

gmail_agent = graph.compile()

# ===== RUN =====
if __name__ == "__main__":
    user_input = input("🧠 Enter your Gmail query: ")
    final = gmail_agent.invoke({"user_prompt": user_input})
    if final.get("summary"):
        print("\n📬 Summary:\n", final["summary"])
