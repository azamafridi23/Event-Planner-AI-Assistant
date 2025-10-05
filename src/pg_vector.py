from psycopg import connect
from psycopg.rows import tuple_row
import os
from dotenv import load_dotenv
from tqdm import tqdm
from langchain_openai import OpenAIEmbeddings

# Load env
load_dotenv()
db_url = os.getenv("DATABASE_URL")
embedding_model = OpenAIEmbeddings(model="text-embedding-3-large")

# Fetch data
with connect(db_url) as conn:
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute("""
            SELECT itemmaster_pk_itemmaster, item_text_description
            FROM all_items_copy
            WHERE item_text_description IS NOT NULL
              AND embedding IS NULL
        """)
        rows = cur.fetchall()

ids = [r[0] for r in rows]
texts = [r[1] for r in rows]

# Batch process
batch_size = 10
print(f"Generating embeddings for {len(texts)} items...")

with connect(db_url) as conn:
    with conn.cursor() as cur:
        for i in tqdm(range(0, len(texts), batch_size)):
            batch_ids = ids[i:i+batch_size]
            batch_texts = texts[i:i+batch_size]
            batch_vectors = embedding_model.embed_documents(batch_texts)

            data = [(vector, item_id) for vector, item_id in zip(batch_vectors, batch_ids)]
            cur.executemany(
                "UPDATE all_items_copy SET embedding = %s WHERE itemmaster_pk_itemmaster = %s",
                data
            )
            conn.commit()

print("✅ Done embedding and storing.")
