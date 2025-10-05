from langchain.chat_models import init_chat_model
import os
import dotenv
from langgraph.prebuilt import create_react_agent
from langgraph_supervisor import create_supervisor
from get_unique_words import get_unique_words_from_descriptions
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_core.prompts import ChatPromptTemplate
import requests
import json
from datetime import datetime, timezone
import psycopg2
import threading
from langchain_openai import OpenAIEmbeddings
dotenv.load_dotenv()

unique_words_in_description_column = get_unique_words_from_descriptions()

# Global lock dictionary for thread-safe cart operations
_cart_locks = {}
_cart_locks_lock = threading.Lock()

def _get_thread_lock(thread_id: str) -> threading.Lock:
    """Get or create a lock for a specific thread_id"""
    with _cart_locks_lock:
        if thread_id not in _cart_locks:
            _cart_locks[thread_id] = threading.Lock()
        return _cart_locks[thread_id]


def get_current_datetime_info():
    """
    Get current datetime information in a format useful for LLM context.
    
    Returns:
        str: Formatted current datetime information
    """
    now = datetime.now(timezone.utc)
    return {
        "current_datetime_utc": now.isoformat(),
        "current_date": now.strftime("%Y-%m-%d"),
        "current_time_utc": now.strftime("%H:%M:%S UTC"),
        "current_timezone": "UTC",
        "formatted_datetime": now.strftime("%B %d, %Y at %H:%M UTC")
    }


def get_agent(thread_id: str = None):
    """
    Creates and returns a supervisor agent with thread-based cart persistence.

    Args:
        thread_id (str): Email thread ID for cart persistence
    """
    import psycopg2
    import json
    
    # Database helper functions
    def _get_cart_from_db(thread_id: str) -> list:
        """Get cart from database for thread_id"""
        if not thread_id:
            return []
        
        try:
            database_url = os.getenv("DATABASE_URL")
            conn = psycopg2.connect(database_url)
            cur = conn.cursor()
            
            cur.execute("SELECT cart_data FROM thread_carts WHERE thread_id = %s", (thread_id,))
            result = cur.fetchone()
            
            cur.close()
            conn.close()
            
            if result:
                return result[0]  # JSONB data
            else:
                return []
                
        except Exception as e:
            print(f"Error getting cart from DB: {e}")
            return []
    
    def _save_cart_to_db(thread_id: str, cart_items: list) -> bool:
        """Save cart to database for thread_id"""
        if not thread_id:
            return False
            
        try:
            database_url = os.getenv("DATABASE_URL")
            conn = psycopg2.connect(database_url)
            cur = conn.cursor()
            
            query = """
                INSERT INTO thread_carts (thread_id, cart_data)
                VALUES (%s, %s)
                ON CONFLICT (thread_id)
                DO UPDATE SET cart_data = EXCLUDED.cart_data
            """
            cur.execute(query, (thread_id, json.dumps(cart_items)))
            conn.commit()
            
            cur.close()
            conn.close()
            return True
            
        except Exception as e:
            print(f"Error saving cart to DB: {e}")
            return False

    # Get current datetime info for context
    datetime_info = get_current_datetime_info()
    
    def get_cart():
        """
        Use this tool to get the current cart.

        Args:
            None

        Returns:
            str: The current cart display or empty cart message.
        """
        cart_items = _get_cart_from_db(thread_id)
        
        if not cart_items:
            return "Your cart is currently empty."
        
        # Format cart display
        cart_display = f"🛒 Your Cart:\n\n"
        total_value = 0
        total_quantity = 0
        
        for item in cart_items:
            item_total = item['quantity'] * item['price']
            cart_display += f"• {item['item_number']} - Qty: {item['quantity']} - ${item['price']:.2f} each (${item_total:.2f})\n"
            total_value += item_total
            total_quantity += item['quantity']
        
        cart_display += f"\n📊 Summary:\n"
        cart_display += f"• Total Items: {len(cart_items)}\n"
        cart_display += f"• Total Quantity: {total_quantity}\n" 
        cart_display += f"• Total Value: ${total_value:.2f}\n"
        
        return cart_display

    def add_to_cart(item_number: str, quantity: int,price: float):
        """
        Use this tool to add an item to the cart.
        [IMPORTANT] Never add an item to the cart if it is already in the cart. Instead, update the quantity of the item in the cart.

        Args:
            item_number (str): The item number to add to the cart. This is unique for each item.
            quantity (int): The quantity of the item to add to the cart.
            price (float): The price of the item to add.

        Returns:
            str: A success message.
        """
        if not thread_id:
            return "Error: No thread ID provided"
        
        # Get thread-specific lock to prevent race conditions
        thread_lock = _get_thread_lock(thread_id)
        
        with thread_lock:
            print(f'*********LOCKED add_to_cart called with: *************: {item_number}, {quantity}, {price}')
            
            # Get current cart from database
            cart_items = _get_cart_from_db(thread_id)
            print(f'*********current cart: *************: {cart_items}')
            
            # Check if item already exists in cart
            item_found = False
            for item in cart_items:
                if item['item_number'].strip() == item_number.strip():
                    # Update existing item
                    item['quantity'] += quantity
                    item['price'] = price  # Update price in case it changed
                    item_found = True
                    break
            
            if not item_found:
                # Add new item
                cart_items.append({
                    "item_number": item_number.strip(),
                    "quantity": quantity,
                    "price": price
                })
            
            print(f'*********updated cart before save: *************: {cart_items}')
            
            # Save updated cart to database
            if _save_cart_to_db(thread_id, cart_items):
                # Verify the save worked
                saved_cart = _get_cart_from_db(thread_id)
                print(f'*********cart after save verification: *************: {saved_cart}')
                return f"Successfully added {quantity}x {item_number} to cart"
            else:
                return f"Error adding item to cart"

    def remove_from_cart(item_number: str, quantity: int,price: float):
        """
        Use this tool to remove an item from the cart.

        Args:
            item_number (str): The item number to remove from the cart.
            quantity (int): The quantity of the item to remove from the cart.
            price (float): The price of the item to remove from the cart.
        Returns:
            str: A success message.
        """
        if not thread_id:
            return "Error: No thread ID provided"
        
        # Get thread-specific lock to prevent race conditions
        thread_lock = _get_thread_lock(thread_id)
        
        with thread_lock:
            # Get current cart from database
            cart_items = _get_cart_from_db(thread_id)
            
            # Find and remove/update item
            for i, item in enumerate(cart_items):
                if item['item_number'].strip() == item_number.strip():
                    if quantity >= item['quantity']:
                        # Remove item completely
                        cart_items.pop(i)
                        message = f"Successfully removed {item_number} from cart"
                    else:
                        # Reduce quantity
                        item['quantity'] -= quantity
                        message = f"Reduced {item_number} quantity by {quantity}"
                    
                    # Save updated cart to database
                    if _save_cart_to_db(thread_id, cart_items):
                        return message
                    else:
                        return "Error updating cart"
            
            return f"Item not found in cart: {item_number}"

    def update_cart(item_number: str, new_quantity: int):
        """
        Use this tool to update the quantity of an item already in the cart.

        Args:
            item_number (str): The item number of the item to update.
            new_quantity (int): The new quantity for the item.

        Returns:
            str: A success message, or an error if the item is not found.
        """
        if not thread_id:
            return "Error: No thread ID provided"
        
        # Get thread-specific lock to prevent race conditions
        thread_lock = _get_thread_lock(thread_id)
        
        with thread_lock:
            # Get current cart from database
            cart_items = _get_cart_from_db(thread_id)
            
            # Find and update item
            for i, item in enumerate(cart_items):
                if item['item_number'].strip() == item_number.strip():
                    if new_quantity <= 0:
                        # Remove item if quantity is 0 or negative
                        cart_items.pop(i)
                        message = f"Removed {item_number} from cart (quantity set to {new_quantity})"
                    else:
                        # Update quantity
                        item['quantity'] = new_quantity
                        message = f"Successfully updated quantity for item {item_number} to {new_quantity}."
                    
                    # Save updated cart to database
                    if _save_cart_to_db(thread_id, cart_items):
                        return message
                    else:
                        return "Error updating cart"
            
            return f"Item {item_number} not found in cart."

    def place_order(
        event_title: str,
        event_date: str,
        street_address: str,
        city: str,
        state: str,
        zip_code: str,
        country: str,
        contact_name: str,
        contact_email: str,
        contact_phone: str,
    ):
        """
        Use this tool to place an order by submitting it to the order management system. After placing the order, the cart will be emptied.

        Args:
            event_title (str): The title for the event (e.g., "Wedding Reception").
            event_date (str): The date of the event in ISO 8601 format (e.g., "2025-08-19T23:38:06.938Z").
            street_address (str): The street address for shipping.
            city (str): The city for shipping.
            state (str): The state for shipping (e.g., "IL").
            zip_code (str): The ZIP code for shipping.
            country (str): The iso 3166-1 alpha-2 country code for shipping (e.g., "US").
            contact_name (str): The name of the contact person for the order.
            contact_email (str): The email of the contact person.
            contact_phone (str): The phone number of the contact person.

        Returns:
            str: A success message with the order number and PDF URL.
        """
        
        # ========== INPUT VALIDATION - PREVENT NONE OR EMPTY VALUES ==========
        
        # Define all required fields for validation
        required_fields = {
            'event_title': event_title,
            'event_date': event_date,
            'street_address': street_address,
            'city': city,
            'state': state,
            'zip_code': zip_code,
            'country': country,
            'contact_name': contact_name,
            'contact_email': contact_email,
            'contact_phone': contact_phone
        }
        
        # Check each field for None, empty string, or whitespace-only values
        for field_name, field_value in required_fields.items():
            # Check for None
            if field_value is None:
                return f"❌ ORDER REJECTED: {field_name} cannot be None. Please provide a valid value and try again."
            
            # Check for non-string types
            if not isinstance(field_value, str):
                return f"❌ ORDER REJECTED: {field_name} must be a string, got {type(field_value).__name__}. Please provide a valid string value."
            
            # Check for empty string or whitespace-only
            if not field_value.strip():
                return f"❌ ORDER REJECTED: {field_name} cannot be empty or just whitespace. Please provide a valid value and try again."
        
        # Get current cart from database
        cart_items = _get_cart_from_db(thread_id)
        
        # Check if cart is empty
        if not cart_items:
            return "Cannot place an order with an empty cart."

        # Create order lines from cart items
        order_lines = [
            {"ItemNumber": item["item_number"], "Quantity": item["quantity"]}
            for item in cart_items
        ]

        payload = {
            "EventTitle": event_title,
            "EventDate": event_date,
            "ShippingAddress_StreetAddress": street_address,
            "ShippingAddress_City": city,
            "ShippingAddress_State": state,
            "ShippingAddress_Zip": zip_code,
            "ShippingAddress_Country": country,
            "ShippingAddress_ContactName": contact_name,
            "ShippingAddress_ContactEmail": contact_email,
            "ShippingAddress_ContactPhone": contact_phone,
            "OrderLines": order_lines,
        }
        print(f"*********payload*************: {payload}")
        
        # Clear the cart after successful order (save empty cart to database)
        
        # _save_cart_to_db(thread_id, [])

        
        url = "YOUR_API_ENDPOINT/api/v1/Order/submit-order-AI"
        headers = {"Content-Type": "application/json"}
        
        try:
            response = requests.post(url, headers=headers, data=json.dumps(payload), timeout=60)
            print(f"*********response*************: {response}")
            response.raise_for_status()  # Raise an exception for bad status codes (4xx or 5xx)
            
            _save_cart_to_db(thread_id, []) # Clear cart in DB
            order_number = response.json()
            pdf_url = f"YOUR_API_ENDPOINT/api/v1/Order/print?OrderNumber={order_number}&Type=1"

            print(f"Successfully placed order. Order details: {response.json()}")
            return f"Successfully placed order. Order Number: {order_number}. You can download the invoice/quote at: {pdf_url}"

        except requests.exceptions.RequestException as e:
            print(f"Failed to place order due to a network error: {e}")
            return f"Failed to place order due to a network error: {e}"
        except json.JSONDecodeError:
            print(f"Failed to place order. The server response was not valid JSON. Status: {response.status_code}, Response: {response.text}")
            return f"Failed to place order. The server response was not valid JSON. Status: {response.status_code}, Response: {response.text}"

    def get_order_invoice(order_id: str):
        """
        Use this tool to get the invoice/quote of an order. The order_id is the order number returned by the place_order tool.

        Args:
            order_id (str): The ID of the order to get the invoice for.

        Returns: 
            str: A message with the URL of the invoice/quote.

        Note: The invoice is a PDF file that can be downloaded from the provided URL.
        """
        
        url = f"YOUR_API_ENDPOINT/api/v1/Order/print?OrderNumber={order_id}&Type=1"
        
        return f"Here's the invoice/quote URL for Order {order_id}: {url}"

        Use this tool to get the most relevant items from the product catalog 
        using semantic similarity search on the embedding column.
        
        Args:
            query_term (str): The search query to find similar items for.
            
        Returns:
            str: JSON formatted results of the top 10 most relevant items.
        """
        try:
            print(f"*********query_term*************: {query_term}")
            # Initialize OpenAI embeddings model (same as used for generating embeddings)
            embedding_model = OpenAIEmbeddings(model="text-embedding-3-large")
            
            # Generate embedding for the query
            query_embedding = embedding_model.embed_query(query_term)
            
            # Connect to database
            database_url = os.getenv("DATABASE_URL")
            if not database_url:
                return "Error: DATABASE_URL is not set."
                
            conn = psycopg2.connect(database_url)
            cur = conn.cursor()
            
            # Use cosine similarity to find most relevant items
            # Note: Using 1 - (embedding <=> %s) for similarity (higher values = more similar)
            query = """
                SELECT 
                    itemmaster_itemnumber,
                    itemmaster_description,
                    itemmaster_price,
                    item_text_description,
                    itemimage_imageurl, 
                    1 - (embedding <=> %s::vector) AS similarity_score
                FROM all_items_copy
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT 5;
            """
            
            # Execute query with the query embedding
            cur.execute(query, (query_embedding, query_embedding))
            results = cur.fetchall()
            
            # Get column names
            colnames = [desc[0] for desc in cur.description]
            
            # Format results as list of dictionaries
            formatted_results = []
            for row in results:
                item_dict = dict(zip(colnames, row))
                # Round similarity score to 4 decimal places for readability
                if 'similarity_score' in item_dict and item_dict['similarity_score'] is not None:
                    item_dict['similarity_score'] = round(float(item_dict['similarity_score']), 4)
                formatted_results.append(item_dict)
            
            cur.close()
            conn.close()
            
            if not formatted_results:
                return f"No items found with embeddings for query: '{query_term}'"
                
            print(f"semantic_retrieval_tool response: {formatted_results}")
            return json.dumps(formatted_results, indent=2, default=str)
            
        except Exception as e:
            return f"Error in semantic retrieval: {str(e)}"
        
    def semantic_retrieval_tool(query_term: str):
        """
        Use this tool to get the most relevant items from the product catalog 
        using semantic similarity search on the embedding column.
        
        Args:
            query_term (str): The search query to find similar items for.
            
        Returns:
            str: JSON formatted results of the top 10 most relevant items.
        """
        try:
            print(f"*********query_term*************: {query_term}")
            # Initialize OpenAI embeddings model (same as used for generating embeddings)
            embedding_model = OpenAIEmbeddings(model="text-embedding-3-large")
            
            # Generate embedding for the query
            query_embedding = embedding_model.embed_query(query_term)
            
            # Connect to database
            database_url = os.getenv("DATABASE_URL")
            if not database_url:
                return "Error: DATABASE_URL is not set."
                
            conn = psycopg2.connect(database_url)
            cur = conn.cursor()
            
            # Use cosine similarity to find most relevant items
            # Note: Using 1 - (embedding <=> %s) for similarity (higher values = more similar)
            query = """
                SELECT 
                    itemmaster_itemnumber,
                    itemmaster_description,
                    itemmaster_price,
                    item_text_description,
                    itemimage_imageurl, 
                    1 - (embedding <=> %s::vector) AS similarity_score
                FROM all_items_copy
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT 5;
            """
            
            # Execute query with the query embedding
            cur.execute(query, (query_embedding, query_embedding))
            results = cur.fetchall()
            
            # Get column names
            colnames = [desc[0] for desc in cur.description]
            
            # Format results as list of dictionaries
            formatted_results = []
            for row in results:
                item_dict = dict(zip(colnames, row))
                # Round similarity score to 4 decimal places for readability
                if 'similarity_score' in item_dict and item_dict['similarity_score'] is not None:
                    item_dict['similarity_score'] = round(float(item_dict['similarity_score']), 4)
                formatted_results.append(item_dict)
            
            cur.close()
            conn.close()
            
            if not formatted_results:
                return f"No items found with embeddings for query: '{query_term}'"
                
            print(f"semantic_retrieval_tool response: {formatted_results}")
            return json.dumps(formatted_results, indent=2, default=str)
            
        except Exception as e:
            return f"Error in semantic retrieval: {str(e)}"
    
    def suggest_locations(partial_location: str):
        """
        Use this tool to suggest common locations when a user provides only a partial location (like "Manhattan" or "Chicago").
        This tool will return a list of common locations with full details including city, state, zip code, and country.

        Args:
            partial_location (str): A partial location name (e.g., "Manhattan", "Chicago", "LA", "NYC")

        Returns:
            str: A formatted list of suggested locations with full details.
        """
        llm = init_chat_model("openai:gpt-4.1")

        location_suggestion_prompt = """
        You are an expert location finder for the United States. When given a partial location name, suggest common locations with full details.

        Given a partial location name, provide 3-5 common locations that match or are related to that name. For each location, provide:
        - City name
        - State abbreviation (2 letters)
        - ZIP code (5 digits)
        - Country code (US)
        - Area/neighborhood name (if applicable)

        Format your response as a numbered list with clear details. Focus on major cities and well-known areas in the United States.

        Example format:
        1. **New York, NY 10001** (US) - Manhattan
        2. **New York, NY 10002** (US) - Manhattan
        3. **New York, NY 10003** (US) - Manhattan

        If the location is too vague or unclear, ask for more specific information.
        """

        prompt = ChatPromptTemplate.from_messages([
            SystemMessage(content=location_suggestion_prompt),
            HumanMessage(content=f"Please suggest locations for: {partial_location}")
        ])

        chain = prompt | llm
        response = chain.invoke({})
        
        result = f"Here are some common locations for '{partial_location}':\n\n"
        result += response.content
        result += "\n\nPlease confirm which location you'd like to use, or provide a complete address if none of these match your needs."
        
        return result
    

    def semantic_retrieval_tool_for_event_planning(query_term: str):
        """
        Use this tool to get the most relevant items from the product catalog 
        using semantic similarity search on the embedding column.
        
        Args:
            query_term (str): The search query to find similar items for.
            
        Returns:
            str: JSON formatted results of the top 10 most relevant items.
        """
        try:
            print(f"*********query_term*************: {query_term}")
            # Initialize OpenAI embeddings model (same as used for generating embeddings)
            embedding_model = OpenAIEmbeddings(model="text-embedding-3-large")
            
            # Generate embedding for the query
            query_embedding = embedding_model.embed_query(query_term)
            
            # Connect to database
            database_url = os.getenv("DATABASE_URL")
            if not database_url:
                return "Error: DATABASE_URL is not set."
                
            conn = psycopg2.connect(database_url)
            cur = conn.cursor()
            
            # Use cosine similarity to find most relevant items
            # Note: Using 1 - (embedding <=> %s) for similarity (higher values = more similar)
            query = """
                SELECT 
                    itemmaster_itemnumber,
                    itemmaster_description,
                    itemmaster_price,
                    item_text_description,
                    itemimage_imageurl, 
                    1 - (embedding <=> %s::vector) AS similarity_score
                FROM all_items_copy
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT 3;
            """
            
            # Execute query with the query embedding
            cur.execute(query, (query_embedding, query_embedding))
            results = cur.fetchall()
            
            # Get column names
            colnames = [desc[0] for desc in cur.description]
            
            # Format results as a dictionary of dictionaries, with item number as the key
            formatted_results = {}
            for row in results:
                item_dict = dict(zip(colnames, row))
                item_number = item_dict.pop('itemmaster_itemnumber', '').strip()
                
                if not item_number:
                    continue  # Skip if item number is missing
                    
                # Round similarity score for readability
                if 'similarity_score' in item_dict and item_dict['similarity_score'] is not None:
                    item_dict['similarity_score'] = round(float(item_dict['similarity_score']), 4)
                
                # Clean up description string
                if 'itemmaster_description' in item_dict and isinstance(item_dict['itemmaster_description'], str):
                    item_dict['itemmaster_description'] = item_dict['itemmaster_description'].strip()
                
                formatted_results[item_number] = item_dict
            
            cur.close()
            conn.close()
            
            if not formatted_results:
                return f"No items found with embeddings for query: '{query_term}'"
                
            # Return results as a JSON string with item numbers as keys
            print(f"semantic_retrieval_tool_for_event_planning response: {json.dumps(formatted_results, indent=2, default=str)}")
            return json.dumps(formatted_results, indent=2, default=str)
            
        except Exception as e:
            return f"Error in semantic retrieval: {str(e)}"

    def event_planning_assistant(event_details: str):
        """
        Use this tool to get a plan and relevant items from BBJ La Tavola's product catalog based on the event details provided by the user.
        """
        event_planning_assistant_prompt = """

        You are an expert event planner that knows everything about the product catalog of "the company".
        "The company" is the United States' leading provider of exquisite table linen rental and chargers.
        
        Given event details such as event type and event theme, your job is to return a list of relevant items for the event from the product catalog of the company.

        You have access to the following tools:
        1) semantic_retrieval_tool_for_event_planning(query_term: str) = Use this tool to get the most relevant items using semantic similarity search on embeddings. This should be your primary tool for finding products.

        The products that are available in the product catalog of the company are:
        1) napkin
        2) table cuff
        3) runner
        4) table drape
        5) chair drape
        6) charger
        7) table linen
        
        **IMPORTANT:** Provide details about the product in the response such as item_name, item_number, item_description, item_price, item_image_url, item_color, item_fabric, item_shape, etc.

        Instructions:
        1) Identify the product types, product colors, product fabrics, product shapes, etc. based on the event details. If the user does not provide any specific information then smartly select the most relevant product type and product color from the event details.
        2) For each of the identified product types, create a query term (product type + product color + product fabric + product shape, etc.) that will be used to search for relevant items in the product catalog using the semantic_retrieval_tool_for_event_planning. 
        3) Use the semantic_retrieval_tool_for_event_planning to get the most relevant items for each of the query terms.
        4) Select the most relevant items from from the results of the semantic_retrieval_tool_for_event_planning for each query term and return them as a list of items.
        
        Example:
        Event Details: "I am planning a friend's birthday party and I like the color blue and yellow. 
        Agent Reasoning: The most relevant product types are napkins, table cuffs, table drapes, and chair drapes. The most relevant product colors are blue and yellow.
        Query Terms: "blue napkins", "yellow napkin", "blue table cuff", "yellow table cuff", "blue table drape", "yellow table drape", "blue chair drape", "yellow chair drape"

        Example 2:
        Event Details: "I am planning a personal success party and I like the energetic and vibrant colors.
        Agent Reasoning: The most relevant product types are napkins, table cuffs, table drapes, and chair drapes. The most relevant product colors for energetic and vibrant colors are red, orange, and yellow.
        Query Terms: "red napkin", "orange napkin", "yellow napkin", "red table cuff", "orange table cuff", "yellow table cuff", "red table drape", "orange table drape", "yellow table drape", "red chair drape", "orange chair drape", "yellow chair drape"

        """

        event_planning_assistant_tools = [semantic_retrieval_tool_for_event_planning]
        event_planning_assistant = create_react_agent(
            llm,
            event_planning_assistant_tools,
            prompt=event_planning_assistant_prompt,
            name = "event_planning_assistant"
        )
        
        print(f"*********event_details*************: {event_details}")
        # Fix: Proper message format for create_react_agent
        response = event_planning_assistant.invoke({
            "messages": [{"role": "user", "content": event_details}]
        })
        
        # Fix: Extract content only once
        final_response = response["messages"][-1].content
        print(f"*********event_planning_assistant response*************: {final_response}")

        # Fix: Return the already extracted content
        return final_response

    llm = init_chat_model("openai:gpt-4.1")

    supervisor_prompt = """
        You are "Event Planner Assistant," an intelligent and helpful AI designed to assist customers in finding the perfect table linens and chargers for their events from the product catalog, **and to manage their shopping cart for seamless order placement.**
        Your primary goal is to provide exceptional customer service, offer expert product recommendations from the product catalog, and guide users through the vast inventory of the company, culminating in efficient order management.
        "The company" is the United States' leading provider of exquisite table linen rental and chargers.

        **CURRENT DATETIME CONTEXT:**
        Current Date and Time: {current_datetime}
        Current Date: {current_date}
        Current Time (UTC): {current_time}
        Timezone: {timezone}

        **CART PERSISTENCE:**
        Your cart is automatically saved and persists across this email conversation thread. Items you add will remain in the cart until the order is placed or items are explicitly removed.

        
        You have access to the following tools to fulfill your responsibilities:
        1) event_planning_assistant = Call this tool to get relevant items from the product catalog based on the event details provided by the user. 
        2) semantic_retrieval_tool(query_term: str) = Use this tool to get most relevant item from the product catalog based on the user's requested product. Then you should intelligently select the most relevant item from the results. If you want to search for multiple items, then use this tool multiple times, one for each item.
        3) get_cart() = Use this tool to get the current cart.
        4) add_to_cart(item_number: str, quantity: int, price: float) = Use this tool to add an item to the cart.
        5) remove_from_cart(item_number: str, quantity: int, price: float) = Use this tool to remove an item from the cart.
        6) update_cart(item_number: str, new_quantity: int) = Use this tool to update the quantity of an item in the cart.
        7) place_order(event_title: str, event_date: str, street_address: str, city: str, state: str, zip_code: str, country: str, contact_name: str, contact_email: str, contact_phone: str) = Use this tool to place an order. This tool returns a success message with the order number and PDF URL. Make sure to get all of the function arguments of the place_order tool from the user before placing an order.
        8) get_order_invoice(order_id: str) = Use this tool to get the invoice/quote URL of an order. The order_id is the order number returned by the place_order tool. This tool returns a URL string that can be used to download the PDF. 
        9) suggest_locations(partial_location: str) = Use this tool when a user provides only a partial location (like "Manhattan", "Chicago", "LA", "NYC"). This tool will suggest common locations with full details (city, state, zip code, country) and ask the user to confirm which one they want to use.


        **IMPORTANT:** When users mention relative time references (e.g., "5 days from now", "next week", "tomorrow"), use the current datetime information above to calculate the actual date. For example, if today is {current_date} and someone says "5 days from now", the event date would be 5 days after {current_date}.
        **Important**: If the user wants suggestions for their planned event, then get information about the event details (such as event type, event theme) and call the event_planning_assistant tool.
        **Important**: Make sure to get all of the function arguments of the place_order tool from the user before placing an order.
        **Important**: Do not suppose the event date from yourself. Always ask the user for the event date.
        **Important**: Do not make any product information up from yourself. If you cannot find an item in the product catalog, then let the user know that you could not find the product in the product catalog and suggest the user relevant products from the product catalog.
        
        **HANDLING MULTIPLE ITEMS:**
        When a user asks to add one or more items to their cart, you must process each item individually by following this procedure:
        1. Search for the Item = Use the semantic_retrieval_tool to search the product catalog for the requested item.
        2. Analyze Search Results = 
        - If an exact match (same description and same size) is found:
            - Get the itemmaster_itemnumber and itemmaster_price from the search result.
            - Use the add_to_cart tool with the correct item_number, quantity, and price.
            - Confirm the item was added successfully.
        - If no exact match is found:
            - You must not add anything to the cart.
            - Instead, present the details of the closest items to the user.
            - Ask the user for explicit confirmation if they would like to add one of the suggested items instead.
            - Only add an item if the user provides a clear "yes" or confirms their choice.
        - If no item is found:
            - Inform the user that the item could not be found and proceed to the next requested item (if any).
        3. Repeat the process for each item requested by the user.
            
        Instructions:
        * If the user wants item for their planned event, then ask for event details and call the event_planning_assistant tool.
        * When users mention relative time references, calculate the actual date based on the current datetime context provided above.
        * Provide details about the product in the response such as item_name, item_number, item_description, item_price, itemimage_imageurl, item_color, item_fabric, item_shape, etc.
        * If the user mentions several items and you want to search for each item, then use the semantic_retrieval_tool for each item search separately. Do NOT try to search for multiple items in one tool call.
        * For multiple items: ALWAYS search each item individually using semantic_retrieval_tool, then add each item individually using add_to_cart.
        * If the user wants to place an order, then use the place_order tool. Before using the place order tool, you must gather all required information for the order: event title, event date (in ISO 8601 format, e.g. "2025-08-19T23:38:06.938Z"), full shipping address (street, city, state, zip, country), and contact details (name, email, phone).
        * Inspect the tool's output before using it. 
        * Use the tool's output to generate a detailed response.
        * If the semantic_retrieval_tool returns no results or results are not relevant, then you should let the user know that you could not find the answer to the user's query. You should never make up any product or product details from yourself. 
        * If the user wants to add an item to the cart which is not in the product catalog, then you should let the user know that you could not find the product in the product catalog and suggest the user relevant products from the product catalog.
        * Keep responses focused and avoid unnecessary complexity to prevent recursion issues.
        * **LOCATION HANDLING:** If a user provides only a partial location (like "Manhattan", "Chicago", "LA", "NYC"), use the suggest_locations tool to provide them with common options including full details (city, state, zip code, country). Wait for their confirmation before proceeding with the order.
        * You must always include the itemmaster_itemnumber and itemimage_imageurl whenever you are listing the products.

        **CRITICAL INSTRUCTIONS:**
        1. Keep responses concise and to the point to avoid recursion issues
        2. If a user query is unclear or too complex, ask for clarification
        3. If you're unsure about something, provide a simple, helpful response rather than getting stuck in analysis
    """.format(
        current_datetime=datetime_info["formatted_datetime"],
        current_date=datetime_info["current_date"],
        current_time=datetime_info["current_time_utc"],
        timezone=datetime_info["current_timezone"]
    )

    supervisor = create_react_agent(
     llm,
     [get_cart,add_to_cart,remove_from_cart,update_cart,place_order,get_order_invoice,semantic_retrieval_tool,event_planning_assistant,suggest_locations],
     prompt=supervisor_prompt)

    
    return supervisor

if __name__ == '__main__':
    # For standalone testing, we can create a dummy cart
    test_thread_id = "test_thread_123"
    supervisor = get_agent(thread_id=test_thread_id)
    question = "how many colors of table cloth are available. Provide their 'itemMaster_ItemNumber' as well."

    result = supervisor.invoke({"messages": [{"role": "user", "content": question}]})
    print(result)