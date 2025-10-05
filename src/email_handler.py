import os
import logging
import threading
import re
import requests
from typing import Dict, Optional, List, Tuple
from datetime import datetime
import dotenv
from gmail_service import GmailService
from supervisor_agent import get_agent

# Load environment variables
dotenv.load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('email_handler.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class EmailHandler:
    """
    Main email handler that integrates Gmail polling with the agent.
    Processes incoming emails and sends responses using the agent.
    """
    
    def __init__(self):
        """Initialize the email handler with Gmail service and thread-based cart persistence."""
        self.gmail_service = GmailService()
        
        # Cart persistence is now handled per email thread in the database
        # Each email thread maintains its own cart that persists across conversations
        
        # Track conversation history per email thread
        self.conversation_history = {}
        
        logger.info("✅ Email handler initialized with thread-based cart persistence")
    
    def process_email(self, email_data: Dict) -> Optional[Tuple[str, str]]:
        """
        Process an incoming email and generate a response using the agent.
        Enhanced with better conversation context management and recursion limits.
        Only processes emails from whitelisted addresses.
        
        Returns:
            Tuple of (plain_text_response, html_response) or None
        """
        try:
            email_id = email_data['id']
            thread_id = email_data['thread_id']
            sender = email_data['sender']
            subject = email_data['subject']
            body = email_data['body']
            
            logger.info(f"📧 Processing email from {sender}: {subject} (Thread: {thread_id})")
            
            # Check if sender is in the whitelist
            sender_email = self._extract_email_address(sender)
            if not self._is_whitelisted_sender(sender_email):
                logger.info(f"⚠️ Email from {sender_email} not in whitelist - skipping")
                return None
            
            # Extract the user query from the email body
            user_query = self._extract_user_query(body)
            if not user_query:
                logger.warning(f"⚠️ No query found in email from {sender}")
                return None
            
            # Limit query length to prevent recursion issues
            if len(user_query) > 2000:
                user_query = user_query[:2000] + "..."
                logger.warning(f"⚠️ Query truncated to prevent recursion issues")
            
            # Get conversation history for this thread
            if thread_id not in self.conversation_history:
                self.conversation_history[thread_id] = []
                logger.info(f"🆕 Starting new conversation thread: {thread_id}")
            else:
                logger.info(f"🔄 Continuing conversation thread: {thread_id} ({len(self.conversation_history[thread_id])} previous messages)")
            
            # Add user message to conversation history
            self.conversation_history[thread_id].append({
                "role": "user",
                "content": user_query
            })
            
            # Create agent with thread-based cart persistence
            email_agent = get_agent(thread_id=thread_id)
            
            # Invoke the agent with the conversation history and recursion limits
            logger.info(f"🤖 Invoking agent with query: {user_query[:100]}...")
            
            # Add recursion limit configuration
            config = {"recursion_limit": 50}
            
            response = email_agent.invoke(
                {"messages": self.conversation_history[thread_id]},
                config=config
            )
            
            # Extract the final response from the agent
            response_text = self._extract_final_response(response)
            
            if response_text:
                # Add assistant response to conversation history
                self.conversation_history[thread_id].append({
                    "role": "assistant",
                    "content": response_text
                })
                
                # Process the response to make it email-friendly
                plain_text_response, html_response = self._process_response_for_email(
                    response_text, sender, thread_id
                )
                
                logger.info(f"✅ Generated response for {sender} in thread {thread_id}")
                return plain_text_response, html_response
            else:
                logger.error(f"❌ No response generated for {sender}")
                return None
                
        except Exception as e:
            logger.error(f"❌ Error processing email from {email_data.get('sender', 'unknown')}: {e}")
            
            # Send a fallback response for errors
            try:
                fallback_response = self._generate_fallback_response(email_data)
                return fallback_response, fallback_response
            except Exception as fallback_error:
                logger.error(f"❌ Failed to generate fallback response: {fallback_error}")
                return None
    
    def _process_response_for_email(self, response_text: str, recipient: str, thread_id: str) -> Tuple[str, str]:
        """
        Process the agent's response to make it email-friendly with HTML formatting.
        
        Args:
            response_text: The raw response from the agent
            recipient: The recipient's email address
            thread_id: The conversation thread ID
            
        Returns:
            Tuple of (plain_text_response, html_response)
        """
        # Extract recipient name if available
        recipient_name = self._extract_name_from_email(recipient)
        
        # Get conversation context
        thread_messages = self.conversation_history.get(thread_id, [])
        is_new_conversation = len(thread_messages) <= 2  # User message + this response
        
        # Format the greeting and signature
        if is_new_conversation:
            greeting = f"Hello {recipient_name}," if recipient_name else "Hello,"
            signature = (
                f"Best regards,\n"
                f"Event Planner Assistant\n\n"
                f"---\n"
                f"This is an automated response from AI assistant. "
                f"For immediate assistance, please contact our customer service team."
            )
        else:
            greeting = f"Hi {recipient_name}," if recipient_name else "Hi there,"
            signature = (
                f"Best regards,\n"
                f"Event Planner Assistant"
            )
        
        # Process the response content for images and links
        processed_content = self._process_content_for_email(response_text)
        
        # Create plain text version
        plain_text_response = (
            f"{greeting}\n\n"
            f"{processed_content['plain_text']}\n\n"
            f"{signature}"
        )
        
        # Create HTML version
        html_response = self._create_html_email(
            greeting, processed_content['html'], signature, recipient_name
        )
        
        return plain_text_response, html_response
    
    def _process_content_for_email(self, content: str) -> Dict[str, str]:
        """
        Process content to handle images and download links for email.
        
        Args:
            content: Raw content from the agent
            
        Returns:
            Dictionary with 'plain_text' and 'html' versions
        """
        # Start with the original content
        plain_text = content
        html_content = content
        
        # Process images - convert image URLs to embedded HTML
        html_content = self._process_images_in_content(html_content)
        
        # Process download links - make them clickable
        html_content = self._process_download_links(html_content)
        
        # Convert line breaks to HTML
        html_content = html_content.replace('\n', '<br>')
        
        return {
            'plain_text': plain_text,
            'html': html_content
        }
    
    def _process_images_in_content(self, content: str) -> str:
        """
        Convert image URLs to embedded HTML images.
        
        Args:
            content: Content that may contain image URLs
            
        Returns:
            Content with embedded HTML images
        """
        # Pattern to match image URLs (common image extensions)
        image_pattern = r'https?://[^\s<>"]+\.(?:jpg|jpeg|png|gif|webp|bmp)(?:\?[^\s<>"]*)?'
        
        def replace_image_url(match):
            image_url = match.group(0)
            # Create an embedded image with proper styling
            return f'<img src="{image_url}" alt="Product Image" style="max-width: 100%; height: auto; border-radius: 8px; margin: 10px 0; box-shadow: 0 2px 4px rgba(0,0,0,0.1);" />'
        
        return re.sub(image_pattern, replace_image_url, content, flags=re.IGNORECASE)
    
    def _process_download_links(self, content: str) -> str:
        """
        Convert download links to clickable buttons with plain text URLs as backup.
        
        Args:
            content: Content that may contain download URLs
            
        Returns:
            Content with clickable download buttons and plain text URLs
        """
        # Pattern to match PDF download URLs - exclude trailing parentheses
        pdf_pattern = r'(https?://[^\s<>"]+\.pdf(?:\?[^\s<>"]*)?)(?:\s*[\)\]\}]?)'
        
        def replace_pdf_link(match):
            pdf_url = match.group(1)
            # Create a styled download button with plain text URL as backup
            return f'''
            <div style="margin: 15px 0; padding: 15px; background-color: #f8f9fa; border-radius: 8px; border-left: 4px solid #007bff;">
                <p style="margin: 0 0 10px 0; font-weight: bold; color: #333;">📥 Download Available</p>
                <a href="{pdf_url}" target="_blank" style="
                    display: inline-block;
                    background-color: #007bff;
                    color: white;
                    padding: 10px 20px;
                    text-decoration: none;
                    border-radius: 5px;
                    font-weight: bold;
                    margin: 5px 0;
                ">📥 Download PDF</a>
                <p style="margin: 10px 0 5px 0; font-size: 12px; color: #666;">If the button above doesn't work, copy and paste this URL into your browser:</p>
                <p style="margin: 5px 0 0 0; font-size: 11px; color: #007bff; word-break: break-all; background-color: #e3f2fd; padding: 8px; border-radius: 4px; font-family: monospace;">{pdf_url}</p>
            </div>
            '''
        
        # Also look for invoice/quote URLs in the text - exclude trailing parentheses
        invoice_pattern = r'https?://YOUR_API_ENDPOINT/api/v1/Order/print\?OrderNumber=\w+&Type=1'
        
        def replace_invoice_link(match):
            invoice_url = match.group(0) # The full URL is the match
            print(f'invoice_url before: {invoice_url}')
            # Strip trailing punctuation from the URL
            invoice_url = invoice_url.rstrip('.,)เป็')
            print(f'invoice_url after: {invoice_url}')
            
            return f'''
            <div style="margin: 15px 0; padding: 15px; background-color: #f8f9fa; border-radius: 8px; border-left: 4px solid #28a745;">
                <p style="margin: 0 0 10px 0; font-weight: bold; color: #333;">📋 Invoice/Quote Ready</p>
                <a href="{invoice_url}" target="_blank" style="
                    display: inline-block;
                    background-color: #28a745;
                    color: white;
                    padding: 10px 20px;
                    text-decoration: none;
                    border-radius: 5px;
                    font-weight: bold;
                    margin: 5px 0;
                ">📥 Download Invoice/Quote</a>
                <p style="margin: 10px 0 5px 0; font-size: 12px; color: #666;">If the button above doesn't work, copy and paste this URL into your browser:</p>
                <p style="margin: 5px 0 0 0; font-size: 11px; color: #28a745; word-break: break-all; background-color: #e8f5e8; padding: 8px; border-radius: 4px; font-family: monospace;">{invoice_url}</p>
            </div>
            '''
        
        # Apply both patterns
        content = re.sub(pdf_pattern, replace_pdf_link, content, flags=re.IGNORECASE)
        content = re.sub(invoice_pattern, replace_invoice_link, content, flags=re.IGNORECASE)
        
        return content
    
    def _create_html_email(self, greeting: str, content: str, signature: str, recipient_name: str) -> str:
        """
        Create a complete HTML email with proper styling.
        
        Args:
            greeting: Email greeting
            content: Main email content (already processed for HTML)
            signature: Email signature
            recipient_name: Recipient's name
            
        Returns:
            Complete HTML email
        """
        # Convert signature line breaks to HTML
        signature_html = signature.replace('\n', '<br>')
        
        html_template = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>AI Assistant Response</title>
        </head>
        <body style="
            font-family: Arial, sans-serif;
            line-height: 1.6;
            color: #333;
            max-width: 600px;
            margin: 0 auto;
            padding: 20px;
            background-color: #f9f9f9;
        ">
            <div style="
                background-color: white;
                padding: 30px;
                border-radius: 10px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            ">
                <div style="margin-bottom: 20px;">
                    <h2 style="color: #2c3e50; margin: 0 0 10px 0;">🎉 Event Planner Assistant</h2>
                    <p style="margin: 0; color: #7f8c8d; font-size: 14px;">Event Planner Assistant</p>
                </div>
                
                <div style="margin-bottom: 20px;">
                    <p style="margin: 0; font-size: 16px;">{greeting}</p>
                </div>
                
                <div style="margin-bottom: 30px; line-height: 1.8;">
                    {content}
                </div>
                
                <div style="
                    border-top: 1px solid #ecf0f1;
                    padding-top: 20px;
                    margin-top: 30px;
                    color: #7f8c8d;
                    font-size: 14px;
                ">
                    {signature_html}
                </div>
            </div>
        </body>
        </html>
        """
        
        return html_template
    
    def _extract_user_query(self, email_body: str) -> Optional[str]:
        """
        Extract the user query from email body, removing email signatures and quotes.
        
        Args:
            email_body: Raw email body text
            
        Returns:
            Cleaned user query or None
        """
        if not email_body:
            return None
        
        lines = email_body.split('\n')
        query_lines = []
        
        # Common email signature patterns to stop at
        signature_patterns = [
            '--',
            '---',
            'Best regards',
            'Sincerely',
            'Thanks,',
            'Thank you,',
            'Regards,',
            'Kind regards,',
            'Yours truly,',
            'Sent from my iPhone',
            'Sent from my iPad',
            'Sent from my Android',
            'Get Outlook for',
            'Sent from Mail for Windows',
            'Sent from Yahoo Mail',
            'Sent from Gmail'
        ]
        
        # Common email headers to skip
        header_patterns = [
            'From:',
            'To:',
            'Subject:',
            'Date:',
            'Cc:',
            'Bcc:',
            'Reply-To:',
            'X-Mailer:',
            'X-Priority:',
            'X-MSMail-Priority:',
            'X-Report-Abuse:'
        ]
        
        in_signature = False
        
        for line in lines:
            line = line.strip()
            
            # Skip empty lines at the beginning
            if not line and not query_lines:
                continue
            
            # Check for signature patterns
            for pattern in signature_patterns:
                if line.startswith(pattern):
                    in_signature = True
                    break
            
            if in_signature:
                break
            
            # Skip header patterns
            skip_line = False
            for pattern in header_patterns:
                if line.startswith(pattern):
                    skip_line = True
                    break
            
            if not skip_line:
                query_lines.append(line)
        
        query = "\n".join(query_lines).strip()
        return query if query else None
    
    def _extract_final_response(self, response: dict) -> Optional[str]:
        """
        Extract the final response text from the agent's output.
        
        Args:
            response: The agent's response dictionary
            
        Returns:
            The assistant's reply as a string, or None
        """
        try:
            # The response structure from your supervisor agent
            if isinstance(response, dict):
                # Look for messages in the response
                if "messages" in response:
                    messages = response["messages"]
                    # Find the last assistant message
                    for message in reversed(messages):
                        if isinstance(message, dict) and message.get("role") == "assistant":
                            content = message.get("content")
                            if content:
                                return content
                        elif hasattr(message, 'content') and hasattr(message, 'tool_calls'):
                            # Handle AIMessage objects
                            if not message.tool_calls:  # Final response without tool calls
                                return message.content
                
                # Fallback: look for direct content
                if "content" in response:
                    return response["content"]
            
            logger.warning(f"⚠️ Could not extract response from agent output: {response}")
            return None
            
        except Exception as e:
            logger.error(f"❌ Error extracting response: {e}")
            return None
    
    def _extract_name_from_email(self, email_string: str) -> Optional[str]:
        """
        Extract name from email string like "John Doe <john@example.com>".
        
        Args:
            email_string: Email string
            
        Returns:
            Name or None
        """
        import re
        
        # Extract name from format: "Name <email@domain.com>"
        name_match = re.match(r'^([^<]+?)\s*<[^>]+>$', email_string.strip())
        if name_match:
            name = name_match.group(1).strip()
            return name if name else None
        
        # If no name found, return None
        return None
    
    def _extract_email_address(self, sender_string: str) -> Optional[str]:
        """
        Extract email address from sender string.
        
        Args:
            sender_string: String like "John Doe <john@example.com>" or just "john@example.com"
            
        Returns:
            Email address or None
        """
        import re
        # Extract email from format: "Name <email@domain.com>" or just "email@domain.com"
        email_match = re.search(r'<(.+?)>|([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', sender_string)
        if email_match:
            return email_match.group(1) or email_match.group(2)
        return None
    
    def _is_whitelisted_sender(self, email_address: str) -> bool:
        """
        Check if the sender email is in the whitelist.
        
        Args:
            email_address: Email address to check
            
        Returns:
            True if whitelisted, False otherwise
        """
        if not email_address:
            return False
        
        # Whitelist of allowed email addresses
        whitelist = [
            "your_email@example.com",
        ]
        
        # Case-insensitive comparison
        return email_address.lower() in [email.lower() for email in whitelist]
    
    def cleanup_old_conversations(self, max_age_hours: int = 24):
        """
        Clean up old conversation history to prevent memory bloat.
        
        Args:
            max_age_hours: Maximum age of conversations to keep
        """
        current_time = datetime.now()
        threads_to_remove = []
        
        for thread_id, messages in self.conversation_history.items():
            if messages:
                # Check if the conversation is old (you might want to add timestamps to messages)
                # For now, we'll just limit the number of messages per thread
                if len(messages) > 20:  # Keep only last 20 messages per thread
                    self.conversation_history[thread_id] = messages[-20:]
        
        logger.info(f"🧹 Cleaned up conversation history")
    
    def run(self):
        """Start the Gmail polling loop."""
        if not self.gmail_service.authenticated:
            logger.error("❌ Gmail service not authenticated. Cannot start polling.")
            return
        
        logger.info("🚀 Starting email handler polling loop")
        self.gmail_service.start_polling(self.process_email)
        
        # Start a background thread for cleanup
        cleanup_thread = threading.Thread(target=self._cleanup_loop, daemon=True)
        cleanup_thread.start()
    
    def _cleanup_loop(self):
        """Background loop for cleaning up old conversations."""
        import time
        while True:
            try:
                time.sleep(3600)  # Run cleanup every hour
                self.cleanup_old_conversations()
            except Exception as e:
                logger.error(f"❌ Error in cleanup loop: {e}")
    
    def stop(self):
        """Stop the email handler."""
        logger.info("🛑 Stopping email handler")
        self.gmail_service.stop_polling()

    def _generate_fallback_response(self, email_data: Dict) -> str:
        """
        Generate a fallback response when the agent fails.
        
        Args:
            email_data: The email data that caused the error
            
        Returns:
            Fallback response text
        """
        sender = email_data.get('sender', 'there')
        sender_name = self._extract_name_from_email(sender)
        
        fallback_message = (
            f"Hello {sender_name if sender_name else 'there'},\n\n"
            f"I apologize, but I'm experiencing some technical difficulties processing your request at the moment. "
            f"Please try sending your message again, or if the issue persists, "
            f"contact our customer service team directly for immediate assistance.\n\n"
            f"Best regards,\n"
            f"Event Planner Assistant\n\n"
            f"---\n"
            f"This is an automated response. For immediate assistance, please contact our customer service team."
        )
        
        return fallback_message

def main():
    """Main function to run the email handler."""
    try:
        handler = EmailHandler()
        handler.run()
        
        # Keep the main thread alive
        import time
        logger.info("📧 Email handler is running. Press Ctrl+C to stop.")
        
        while True:
            time.sleep(10)
            
    except KeyboardInterrupt:
        logger.info("🛑 Received interrupt signal")
        handler.stop()
        logger.info("✅ Email handler stopped gracefully")
    except Exception as e:
        logger.error(f"❌ Fatal error in email handler: {e}")
        raise

if __name__ == "__main__":
    main() 