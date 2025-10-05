import os
import base64
import email
import json
import time
import threading
from datetime import datetime, timezone
from typing import List, Dict, Optional, Callable, Tuple
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
import google.auth
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import dotenv
import sys
dotenv.load_dotenv()

class GmailService:
    """
    Gmail service for polling emails and sending responses.
    Uses polling instead of Google Watch for email monitoring.
    """
    
    def __init__(self, credentials_path: str = "credentials.json", token_path: str = "token.json"):
        """
        Initialize Gmail service with OAuth2 credentials.
        
        Args:
            credentials_path: Path to the OAuth2 credentials JSON file
            token_path: Path to store/load the access token
        """
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.service = None
        self.authenticated = False
        self.polling_interval = int(os.getenv("GMAIL_POLLING_INTERVAL", "60"))  # Default 60 seconds
        self.last_processed_email_id = None
        self.is_polling = False
        self.polling_thread = None
        self.message_handler = None
        
        # Gmail API scopes
        self.SCOPES = [
            'https://www.googleapis.com/auth/gmail.readonly',
            'https://www.googleapis.com/auth/gmail.send',
            'https://www.googleapis.com/auth/gmail.modify'
        ]
        
        self._authenticate()
    
    def _authenticate(self):
        """Authenticate with Gmail API using OAuth2."""
        creds = None
        
        # Load existing token
        if os.path.exists(self.token_path):
            try:
                creds = Credentials.from_authorized_user_file(self.token_path, self.SCOPES)
            except Exception as e:
                print(f"Error loading existing token: {e}")
                creds = None
        
        # If no valid credentials available, let user log in
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:
                    print(f"Error refreshing token: {e}")
                    creds = None
            
            if not creds:
                if not os.path.exists(self.credentials_path):
                    raise FileNotFoundError(
                        f"Credentials file not found: {self.credentials_path}. "
                        "Please download your OAuth2 credentials from Google Cloud Console."
                    )
                
                flow = InstalledAppFlow.from_client_secrets_file(self.credentials_path, self.SCOPES)
                creds = flow.run_local_server(port=0)
            
            # Save the credentials for the next run
            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())
        
        try:
            self.service = build('gmail', 'v1', credentials=creds)
            self.authenticated = True
            print("✅ Successfully authenticated with Gmail API")
        except Exception as e:
            print(f"❌ Failed to authenticate with Gmail API: {e}")
            self.authenticated = False
    
    def get_unread_emails(self, max_results: int = 10) -> List[Dict]:
        """
        Get unread emails from Gmail Primary inbox only.
        Excludes emails from Promotions, Social, and other categories.
        
        Args:
            max_results: Maximum number of emails to retrieve
            
        Returns:
            List of email dictionaries with id, subject, sender, body, etc.
        """
        if not self.authenticated or not self.service:
            print("❌ Not authenticated with Gmail API")
            return []
        
        try:
            # Get unread messages from Primary inbox only
            results = self.service.users().messages().list(
                userId='me',
                labelIds=['UNREAD', 'INBOX', 'CATEGORY_PERSONAL'],  # Only Primary category
                maxResults=max_results
            ).execute()
            
            messages = results.get('messages', [])
            emails = []
            
            for message in messages:
                msg = self.service.users().messages().get(
                    userId='me', 
                    id=message['id'],
                    format='full'
                ).execute()
                
                # Additional filter to ensure we only process Primary category emails
                if self._is_primary_category_email(msg):
                    email_data = self._parse_email_message(msg)
                    if email_data:
                        emails.append(email_data)
            
            return emails
            
        except HttpError as error:
            print(f"❌ Gmail API error: {error}")
            return []
        except Exception as e:
            print(f"❌ Error getting emails: {e}")
            return []
    
    def _is_primary_category_email(self, msg: Dict) -> bool:
        """
        Check if an email belongs to the Primary category.
        
        Args:
            msg: Gmail message object
            
        Returns:
            True if email is in Primary category, False otherwise
        """
        try:
            # Get the labels for this message
            label_ids = msg.get('labelIds', [])
            
            # Check if it has CATEGORY_PERSONAL (Primary) label
            has_primary = 'CATEGORY_PERSONAL' in label_ids
            
            # Check if it has any other category labels that we want to exclude
            excluded_categories = [
                'CATEGORY_PROMOTIONS',  # Promotions tab
                'CATEGORY_SOCIAL',      # Social tab
                'CATEGORY_UPDATES',     # Updates tab
                'CATEGORY_FORUMS'       # Forums tab
            ]
            
            has_excluded_category = any(cat in label_ids for cat in excluded_categories)
            
            # Return True only if it's in Primary category and not in excluded categories
            return has_primary and not has_excluded_category
            
        except Exception as e:
            print(f"❌ Error checking email category: {e}")
            return False
    
    def _parse_email_message(self, msg: Dict) -> Optional[Dict]:
        """
        Parse Gmail message into a structured format.
        
        Args:
            msg: Raw Gmail message object
            
        Returns:
            Parsed email data dictionary
        """
        try:
            headers = msg['payload']['headers']
            subject = next((h['value'] for h in headers if h['name'] == 'Subject'), 'No Subject')
            sender = next((h['value'] for h in headers if h['name'] == 'From'), 'Unknown Sender')
            date = next((h['value'] for h in headers if h['name'] == 'Date'), '')
            
            # Extract email body
            body = self._extract_email_body(msg['payload'])
            
            return {
                'id': msg['id'],
                'thread_id': msg['threadId'],
                'subject': subject,
                'sender': sender,
                'date': date,
                'body': body,
                'snippet': msg.get('snippet', '')
            }
            
        except Exception as e:
            print(f"❌ Error parsing email message: {e}")
            return None
    
    def _extract_email_body(self, payload: Dict) -> str:
        """
        Extract email body from Gmail message payload.
        
        Args:
            payload: Gmail message payload
            
        Returns:
            Email body text
        """
        try:
            if 'body' in payload and payload['body'].get('data'):
                data = payload['body']['data']
                return base64.urlsafe_b64decode(data).decode('utf-8')
            
            if 'parts' in payload:
                for part in payload['parts']:
                    if part['mimeType'] == 'text/plain':
                        if 'data' in part['body']:
                            data = part['body']['data']
                            return base64.urlsafe_b64decode(data).decode('utf-8')
                    elif part['mimeType'] == 'text/html':
                        if 'data' in part['body']:
                            data = part['body']['data']
                            return base64.urlsafe_b64decode(data).decode('utf-8')
            
            return ""
            
        except Exception as e:
            print(f"❌ Error extracting email body: {e}")
            return ""
    
    def send_email(self, to: str, subject: str, plain_body: str, html_body: str = None, reply_to_message_id: str = None, thread_id: str = None) -> bool:
        """
        Send an email via Gmail API with proper threading support and HTML support.
        
        Args:
            to: Recipient email address
            subject: Email subject
            plain_body: Plain text email body
            html_body: HTML email body (optional)
            reply_to_message_id: ID of message to reply to (for threading)
            thread_id: Gmail thread ID to maintain conversation
            
        Returns:
            True if email sent successfully, False otherwise
        """
        if not self.authenticated or not self.service:
            print("❌ Not authenticated with Gmail API")
            return False
        
        try:
            # Use multipart/alternative for HTML emails, multipart/mixed for plain text only
            if html_body:
                message = MIMEMultipart('alternative')
            else:
                message = MIMEMultipart()
            
            message['to'] = to
            message['subject'] = subject
            
            # Get the original message details for proper threading
            if reply_to_message_id:
                try:
                    original_msg = self.service.users().messages().get(
                        userId='me',
                        id=reply_to_message_id,
                        format='metadata',
                        metadataHeaders=['Message-ID', 'Subject', 'From']
                    ).execute()
                    
                    # Extract Message-ID from original message
                    headers = original_msg['payload']['headers']
                    original_message_id = next((h['value'] for h in headers if h['name'] == 'Message-ID'), None)
                    
                    if original_message_id:
                        # Set proper threading headers for customer's email client
                        message['In-Reply-To'] = original_message_id
                        message['References'] = original_message_id
                        
                        # Also set the Gmail thread ID for internal tracking
                        if thread_id:
                            message['X-Gmail-Thread-ID'] = thread_id
                    
                except Exception as e:
                    print(f"⚠️ Could not get original message details: {e}")
                    # Fallback: use the Gmail message ID as reference
                    if reply_to_message_id:
                        message['In-Reply-To'] = f"<{reply_to_message_id}@gmail.com>"
                        message['References'] = f"<{reply_to_message_id}@gmail.com>"
            
            # Add plain text part (always included)
            text_part = MIMEText(plain_body, 'plain', 'utf-8')
            message.attach(text_part)
            
            # Add HTML part if provided
            if html_body:
                html_part = MIMEText(html_body, 'html', 'utf-8')
                message.attach(html_part)
            
            # Encode the message
            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
            
            # Send the message with thread ID if available
            if thread_id:
                sent_message = self.service.users().messages().send(
                    userId='me',
                    body={'raw': raw_message, 'threadId': thread_id}
                ).execute()
            else:
                sent_message = self.service.users().messages().send(
                    userId='me',
                    body={'raw': raw_message}
                ).execute()
            
            print(f"✅ Email sent successfully: {sent_message['id']} (Thread: {sent_message.get('threadId', 'New')})")
            return True
            
        except HttpError as error:
            print(f"❌ Gmail API error sending email: {error}")
            return False
        except Exception as e:
            print(f"❌ Error sending email: {e}")
            return False
    
    def mark_as_read(self, message_id: str) -> bool:
        """
        Mark an email as read by removing the UNREAD label.
        
        Args:
            message_id: Gmail message ID
            
        Returns:
            True if successful, False otherwise
        """
        if not self.authenticated or not self.service:
            return False
        
        try:
            self.service.users().messages().modify(
                userId='me',
                id=message_id,
                body={'removeLabelIds': ['UNREAD']}
            ).execute()
            return True
        except Exception as e:
            print(f"❌ Error marking email as read: {e}")
            return False
    
    def start_polling(self, message_handler: Callable[[Dict], Optional[Tuple[str, str]]]):
        """
        Start polling for new emails.
        
        Args:
            message_handler: Function that takes email data and returns (plain_text, html_text) tuple or None
        """
        if self.is_polling:
            print("⚠️ Polling is already running")
            return
        
        self.message_handler = message_handler
        self.is_polling = True
        self.polling_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self.polling_thread.start()
        print(f"🔄 Started email polling (interval: {self.polling_interval}s)")
    
    def stop_polling(self):
        """Stop email polling."""
        self.is_polling = False
        if self.polling_thread:
            self.polling_thread.join(timeout=5)
        print("⏹️ Stopped email polling")
    
    def _poll_loop(self):
        """Main polling loop with enhanced threading support and HTML email support."""
        while self.is_polling:
            try:
                # Get unread emails
                emails = self.get_unread_emails(max_results=5)
                
                for email_data in emails:
                    # Skip if we've already processed this email
                    if self.last_processed_email_id == email_data['id']:
                        continue
                    
                    thread_id = email_data['thread_id']
                    print(f"📧 Processing email: {email_data['subject']} from {email_data['sender']} (Thread: {thread_id})")
                    
                    # Process the email with the handler
                    if self.message_handler:
                        try:
                            response_result = self.message_handler(email_data)
                            
                            if response_result:
                                # Handle both tuple (plain, html) and string (plain only) responses
                                if isinstance(response_result, tuple) and len(response_result) == 2:
                                    plain_text, html_text = response_result
                                else:
                                    # Fallback for string responses (backward compatibility)
                                    plain_text = response_result
                                    html_text = None
                                
                                # Send response with proper threading
                                sender_email = self._extract_email_address(email_data['sender'])
                                if sender_email:
                                    # Get proper Message-ID for threading
                                    original_message_id = self.get_message_id_for_threading(email_data['id'])
                                    
                                    # Determine subject line based on conversation state
                                    if self.is_new_conversation(thread_id):
                                        subject = f"Re: {email_data['subject']}"
                                    else:
                                        # For ongoing conversations, keep the original subject
                                        subject = email_data['subject']
                                        if not subject.startswith('Re:'):
                                            subject = f"Re: {subject}"
                                    
                                    success = self.send_email(
                                        to=sender_email,
                                        subject=subject,
                                        plain_body=plain_text,
                                        html_body=html_text,
                                        reply_to_message_id=email_data['id'],
                                        thread_id=thread_id
                                    )
                                    
                                    if success:
                                        # Mark as read only if response was sent successfully
                                        self.mark_as_read(email_data['id'])
                                        print(f"✅ Responded to email from {sender_email} in thread {thread_id}")
                                    else:
                                        print(f"❌ Failed to send response to {sender_email}")
                        
                        except Exception as e:
                            print(f"❌ Error processing email: {e}")
                    
                    # Update last processed email ID
                    self.last_processed_email_id = email_data['id']
                
                # Wait before next poll
                time.sleep(self.polling_interval)
                
            except Exception as e:
                print(f"❌ Error in polling loop: {e}")
                time.sleep(self.polling_interval)
    
    def _extract_email_address(self, sender_string: str) -> Optional[str]:
        """
        Extract email address from sender string.
        
        Args:
            sender_string: String like "John Doe <john@example.com>"
            
        Returns:
            Email address or None
        """
        import re
        # Extract email from format: "Name <email@domain.com>" or just "email@domain.com"
        email_match = re.search(r'<(.+?)>|([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', sender_string)
        if email_match:
            return email_match.group(1) or email_match.group(2)
        return None
    
    def get_thread_history(self, thread_id: str) -> List[Dict]:
        """
        Get the complete conversation history for a thread.
        
        Args:
            thread_id: Gmail thread ID
            
        Returns:
            List of messages in the thread
        """
        if not self.authenticated or not self.service:
            return []
        
        try:
            thread = self.service.users().threads().get(
                userId='me',
                id=thread_id
            ).execute()
            
            messages = thread.get('messages', [])
            thread_history = []
            
            for msg in messages:
                email_data = self._parse_email_message(msg)
                if email_data:
                    thread_history.append(email_data)
            
            return thread_history
            
        except HttpError as error:
            print(f"❌ Gmail API error getting thread: {error}")
            return []
        except Exception as e:
            print(f"❌ Error getting thread history: {e}")
            return []
    
    def is_new_conversation(self, thread_id: str) -> bool:
        """
        Check if this is a new conversation thread.
        
        Args:
            thread_id: Gmail thread ID
            
        Returns:
            True if new conversation, False if existing
        """
        thread_history = self.get_thread_history(thread_id)
        # If there's only one message, it's a new conversation
        return len(thread_history) <= 1
    
    def get_message_id_for_threading(self, message_id: str) -> Optional[str]:
        """
        Get the proper Message-ID for threading from a Gmail message.
        
        Args:
            message_id: Gmail message ID
            
        Returns:
            Proper Message-ID for threading or None
        """
        if not self.authenticated or not self.service:
            return None
        
        try:
            msg = self.service.users().messages().get(
                userId='me',
                id=message_id,
                format='metadata',
                metadataHeaders=['Message-ID', 'Subject', 'From']
            ).execute()
            
            headers = msg['payload']['headers']
            message_id_header = next((h['value'] for h in headers if h['name'] == 'Message-ID'), None)
            
            return message_id_header
            
        except Exception as e:
            print(f"❌ Error getting Message-ID: {e}")
            return None 