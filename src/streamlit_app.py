import streamlit as st
from supervisor_agent import get_agent
import json
import base64
import re
from langchain_core.messages import AIMessage, ToolMessage
import uuid

st.set_page_config(page_title="Event Planner Assistant", page_icon="🎉")

st.title("🎉 Event Planner Assistant")

# Initialize chat history and cart in session_state
if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": "Hi! I'm your AI assistant. I can help you find products, plan your event, manage your cart, and place orders. How can I help you today?"
        }
    ]

# Generate a unique thread_id for this Streamlit session
if "thread_id" not in st.session_state:
    st.session_state.thread_id = f"streamlit_session_{str(uuid.uuid4())[:8]}"

# Initialize agent in session_state with thread_id
if "agent" not in st.session_state:
    # Pass the session-specific thread_id for database cart persistence
    st.session_state.agent = get_agent(thread_id=st.session_state.thread_id)

# Get the agent from session state
agent = st.session_state.agent

def display_pdf_download(pdf_url, order_id):
    """Helper function to display PDF download button in Streamlit"""
    st.success(f"✅ Invoice/Quote URL generated for Order {order_id}")
    
    # Create a download button that opens the PDF URL
    st.markdown(f"""
    <a href="{pdf_url}" target="_blank" style="text-decoration: none;">
        <button style="
            background-color: #4CAF50;
            border: none;
            color: white;
            padding: 15px 32px;
            text-align: center;
            text-decoration: none;
            display: inline-block;
            font-size: 16px;
            margin: 4px 2px;
            cursor: pointer;
            border-radius: 4px;
        ">
            📥 Download Invoice/Quote PDF
        </button>
    </a>
    """, unsafe_allow_html=True)

def extract_order_info(message_content):
    """Extract order number and PDF URL from place_order response message"""
    if isinstance(message_content, str):
        # Look for order number pattern (alphanumeric with possible dashes/underscores)
        order_match = re.search(r'Order Number: ([A-Z0-9_-]+)', message_content)
        # Look for URL pattern - more specific to avoid capturing extra characters
        url_match = re.search(r'https?://[^\s\)]+', message_content)
        
        if order_match and url_match:
            return {
                "order_number": order_match.group(1),
                "pdf_url": url_match.group(0)
            }
    return None

def display_order_result(order_info):
    """Helper function to display order placement result"""
    if order_info and "order_number" in order_info:
        st.success(f"✅ Order placed successfully! Order Number: {order_info['order_number']}")
        
        # Display download button for the PDF
        if "pdf_url" in order_info:
            display_pdf_download(order_info["pdf_url"], order_info["order_number"])
    else:
        st.error(f"❌ Could not extract order information from response")

# Display chat messages from history on app rerun
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        # Check if the message contains special data
        if isinstance(message["content"], dict):
            if "order_number" in message["content"]:
                # Handle legacy order result format
                display_order_result(message["content"])
            elif isinstance(message["content"], dict) and message["content"].get("type") == "error":
                st.error(f"❌ {message['content']['error_message']}")
            else:
                st.markdown(str(message["content"]))
        else:
            # Check if this is a place_order response
            order_info = extract_order_info(message["content"])
            if order_info:
                display_order_result(order_info)
            else:
                st.markdown(message["content"])

# React to user input
if prompt := st.chat_input("Ask about our products or your event..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    st.chat_message("user").markdown(prompt)

    with st.chat_message("assistant"):
        response_placeholder = st.empty()
        # Use a spinner to indicate that the agent is working.
        with st.spinner("Let me think..."):
            try:
                # For create_react_agent, we use invoke instead of stream
                # since the streaming structure is different
                result = agent.invoke({"messages": st.session_state.messages})
                
                # Extract the final response from create_react_agent result
                final_answer = ""
                if isinstance(result, dict) and "messages" in result:
                    # Look for the last AI message
                    for message in reversed(result["messages"]):
                        if hasattr(message, 'content') and message.content:
                            # Check if this is an AI message without tool calls (final response)
                            if hasattr(message, 'tool_calls') and not message.tool_calls:
                                final_answer = message.content
                                break
                            elif not hasattr(message, 'tool_calls'):
                                final_answer = message.content
                                break
                
                # Fallback: if no final answer found, try to get any content
                if not final_answer and isinstance(result, dict):
                    if "messages" in result and result["messages"]:
                        last_message = result["messages"][-1]
                        if hasattr(last_message, 'content'):
                            final_answer = last_message.content
                        elif isinstance(last_message, dict) and "content" in last_message:
                            final_answer = last_message["content"]
                
                # If still no answer, show a fallback message
                if not final_answer:
                    final_answer = "I apologize, but I'm having trouble processing your request right now. Please try rephrasing your question."
                
            except Exception as e:
                final_answer = f"I encountered an error while processing your request: {str(e)}. Please try again."
                st.error(f"Debug info: {e}")
            
            # Display the final answer once processing is complete.
            response_placeholder.markdown(final_answer)

    # Add the final answer to the session state for history
    if final_answer:
        st.session_state.messages.append({"role": "assistant", "content": final_answer})

# Display session info in sidebar
with st.sidebar:
    st.header("Session Info")
    st.write(f"**Thread ID:** {st.session_state.thread_id}")
    st.write("💾 Cart is automatically saved to database")
    
    if st.button("View Cart"):
        # Add a message to view cart
        st.session_state.messages.append({"role": "user", "content": "Show me my cart"})
        st.rerun()
