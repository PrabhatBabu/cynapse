import pika
import psycopg2
import os
import time
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_openai import OpenAIEmbeddings # NEW
from dotenv import load_dotenv # NEW

load_dotenv()

QUEUE_NAME = "doc_queue"

DB_HOST = os.getenv("DB_HOST")
DB_NAME = os.getenv("DB_NAME")
DB_USER = os.getenv("DB_USER") 
DB_PASS = os.getenv("DB_PASS")

RABBIT_HOST = os.getenv("RABBIT_HOST")
RABBIT_USER = os.getenv("RABBITMQ_USER")
RABBIT_PASS = os.getenv("RABBITMQ_PASS")

default_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend-java", "uploads")
UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", default_path)
def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST, 
        database=DB_NAME, 
        user=DB_USER, 
        password=DB_PASS
    )

def process_file(ch, method, properties, body):
    file_id = int(body.decode())
    print(f"\n [x] Received Task: Process File ID {file_id}")

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("UPDATE documents SET status = %s WHERE id = %s", ('PROCESSING', file_id))
        conn.commit()

        cursor.execute("SELECT filename FROM documents WHERE id = %s", (file_id,))
        record = cursor.fetchone()
        if not record: return
        filename = record[0]
        file_path = os.path.join(UPLOAD_FOLDER, filename)
        
        print(f"     -> Reading file: {filename}")

        text_content = ""
        if filename.endswith(".pdf"):
            loader = PyPDFLoader(file_path)
            pages = loader.load()
            for page in pages: text_content += page.page_content + "\n"
        else:
            with open(file_path, "r", encoding="utf-8") as f:
                text_content = f.read()

        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        chunks = text_splitter.split_text(text_content)
        print(f"     -> Generated {len(chunks)} chunks.")

        print("     -> Contacting OpenAI to generate embeddings...")
        embeddings = OpenAIEmbeddings() 
        vectors = embeddings.embed_documents(chunks)

        print("     -> Saving to Database...")
        for index, (chunk_text, vector) in enumerate(zip(chunks, vectors)):
            cursor.execute(
                "INSERT INTO document_chunks (document_id, content, chunk_index, embedding) VALUES (%s, %s, %s, %s)",
                (file_id, chunk_text, index, vector)
            )
        
        cursor.execute("UPDATE documents SET status = %s WHERE id = %s", ('COMPLETED', file_id))
        conn.commit()
        print(" [x] Done! Document is now 'Smart' and searchable.")

    except Exception as e:
        print(f"     [!] Error: {e}")
        cursor.execute("UPDATE documents SET status = %s WHERE id = %s", ('FAILED', file_id))
        conn.commit()
    finally:
        cursor.close()
        conn.close()
        ch.basic_ack(delivery_tag=method.delivery_tag)


def main():
    print(f"[*] Worker connecting to RabbitMQ at {RABBIT_HOST}...")
    
    while True:
        try:
            credentials = pika.PlainCredentials(RABBIT_USER, RABBIT_PASS)
            parameters = pika.ConnectionParameters(host=RABBIT_HOST, credentials=credentials)
            connection = pika.BlockingConnection(parameters)
            break
        except pika.exceptions.AMQPConnectionError:
            print("[-] RabbitMQ not ready yet. Retrying in 5 seconds...")
            time.sleep(5)

    channel = connection.channel()
    channel.queue_declare(queue=QUEUE_NAME, durable=True)

    print(f"[*] Worker Service Started. Waiting for messages in '{QUEUE_NAME}'...")
    
    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=QUEUE_NAME, on_message_callback=process_file)
    
    channel.start_consuming()

if __name__ == "__main__":
    main()