#!/usr/bin/env python3
"""
Setup script to create simple cart table.
"""

import os
import psycopg2
import dotenv

dotenv.load_dotenv()

def create_cart_table():
    """Create the simple cart table."""
    
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("❌ DATABASE_URL environment variable is required")
        return False
    
    try:
        conn = psycopg2.connect(db_url)
        cur = conn.cursor()
        
        print("🚀 Creating simple cart table...")
        
        # Create table
        sql = """
        CREATE TABLE IF NOT EXISTS thread_carts (
            thread_id VARCHAR(255) PRIMARY KEY,
            cart_data JSONB NOT NULL DEFAULT '[]'
        );
        """
        
        cur.execute(sql)
        conn.commit()
        print("✅ Simple cart table created successfully!")
        
        cur.close()
        conn.close()
        return True
        
    except Exception as e:
        print(f"❌ Error creating cart table: {e}")
        return False

if __name__ == "__main__":
    create_cart_table() 