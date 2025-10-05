import os
import psycopg2
import re

def get_unique_words_from_descriptions():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        return "Error: DATABASE_URL is not set."

    try:
        # Connect to the database
        conn = psycopg2.connect(database_url)
        cur = conn.cursor()

        # Query the itemmaster_description column
        cur.execute("SELECT itemmaster_description FROM all_items")
        rows = cur.fetchall()

        # Collect all words
        unique_words = set()
        for row in rows:
            if row[0]:  # Make sure the description is not None
                words = re.findall(r'\b\w+\b', row[0].lower())
                unique_words.update(words)

        # Close connection
        cur.close()
        conn.close()

        return list(unique_words)

    except Exception as e:
        return f"Database error: {str(e)}"

# mylist = get_unique_words_from_descriptions()
# print(mylist)
# print(len(mylist))