# Event Planner AI Assistant

This project is a conversational AI-powered Streamlit application that helps users plan events by recommending products from a catalog, managing a shopping cart, and placing orders. The application is powered by a sophisticated AI agent that can understand natural language and perform various tasks.

## Features

*   **Conversational AI Assistant:** A friendly and intelligent AI assistant that can chat with users and help them with their event planning needs.
*   **Semantic Product Search:** Find the perfect products for your event using our powerful semantic search feature.
*   **Event-based Recommendations:** Get personalized product recommendations based on your event type and theme.
*   **Shopping Cart Management:** Easily add, remove, and update items in your shopping cart.
*   **Order Placement:** Place your order directly from the application.
*   **Email Integration:** The system can process orders and send confirmations via email.

## Screenshots

Here are some screenshots of the application:

*   **Main Interface:**
    ![Shopping Cart](screenshots/Untitled%20design.png)
    ![Main Interface](screenshots/Screenshot%20from%202025-07-13%2003-38-17.png)
    ![Chatting with the AI Assistant](screenshots/Screenshot%20from%202025-07-13%2003-38-25.png)
    ![Product Recommendations](screenshots/Screenshot%20from%202025-07-13%2003-38-32.png)


## Technologies Used

*   **Python:** The core programming language for the application.
*   **Streamlit:** For creating the web-based user interface.
*   **LangChain & LangGraph:** For building the AI agent and managing the conversational flow.
*   **OpenAI:** For accessing powerful large language models (LLMs) for natural language understanding and generation.
*   **PostgreSQL with pg_vector:** For storing and querying vector embeddings for semantic search.
*   **Docker:** For containerizing the application for easy deployment.

## Setup and Installation

1.  **Clone the repository:**
    ```bash
    git clone https://github.com/your-username/your-repository.git
    ```
2.  **Install the required dependencies:**
    ```bash
    pip install -r requirements.txt
    ```
3.  **Set up the environment variables:**
    Create a `.env` file in the root directory of the project and add the necessary environment variables. You can use the `.env.example` file as a template.
4.  **Set up the PostgreSQL database:**
    Make sure you have a PostgreSQL database running and accessible. Then, run the following script to create the necessary tables:
    ```bash
    python scripts/setup_cart_table.py
    ```
5.  **Generate embeddings for the product descriptions:**
    Run the following script to generate vector embeddings for the product descriptions and store them in the database:
    ```bash
    python src/pg_vector.py
    ```

## Usage

*   **Run the Streamlit app:**
    ```bash
    streamlit run src/streamlit_app.py
    ```
*   **Run the email handler:**
    ```bash
    python src/email_handler.py
    ```

## AI Techniques

This project showcases several advanced AI techniques to provide a seamless and intelligent user experience:

*   **AI Agent:** The core of the application is a sophisticated AI agent built using the **LangGraph** library. The agent is designed to be a conversational assistant that can understand user requests and perform actions using a set of tools. The agent uses a **ReAct (Reasoning and Acting)** framework to decide which tool to use to fulfill a user's request. This allows the agent to perform complex tasks such as adding items to a cart, searching for products, and placing orders.

*   **Semantic Search:** The application uses semantic search to find the most relevant products from the catalog based on the user's query. This is achieved by generating vector embeddings for the product descriptions using OpenAI's `text-embedding-3-large` model and storing them in a PostgreSQL database with the `pg_vector` extension. When a user searches for a product, the application generates an embedding for the query and uses **cosine similarity** to find the most similar products in the database. This provides more accurate and relevant results than traditional keyword-based search.

*   **Event-based Recommendations:** The AI agent can provide personalized product recommendations based on the user's event details. The agent uses its reasoning capabilities to identify the most relevant products for a given event type and theme. For example, if a user is planning a "beach wedding," the agent will recommend products that are suitable for that theme, such as light and airy fabrics and colors.

*   **Natural Language Understanding:** The AI agent uses a large language model (LLM) from **OpenAI** to understand and process natural language queries from the user. This allows users to interact with the application in a natural and intuitive way, without having to learn a specific set of commands.
