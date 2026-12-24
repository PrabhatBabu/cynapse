import contextvars
import functools
import logging
import pika
import psycopg2
import os
import time
from concurrent.futures import ThreadPoolExecutor
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_openai import OpenAIEmbeddings # NEW
from dotenv import load_dotenv # NEW
from logging_config import setup_logging
from opentelemetry import metrics, trace
from opentelemetry.trace import Status, StatusCode

load_dotenv()
setup_logging()
logger = logging.getLogger("worker")

tracer = trace.get_tracer("worker")
meter = metrics.get_meter("worker")
documents_processed = meter.create_counter(
    "cynapse.documents.processed", description="Documents processed, by final status"
)
processing_duration = meter.create_histogram(
    "cynapse.document.processing.duration",
    unit="s",
    description="Time to process one document",
    explicit_bucket_boundaries_advisory=[0.5, 1, 2, 5, 10, 30, 60, 120, 300, 600],
)
document_chunks = meter.create_histogram(
    "cynapse.document.chunks",
    description="Chunks generated per document",
    explicit_bucket_boundaries_advisory=[1, 5, 10, 25, 50, 100, 250, 500, 1000],
)
# Report failed as 0 from startup. Without a starting value, Prometheus sees the
# first failure as a new series rather than an increase, and the alert misses it.
for status in ("completed", "failed"):
    documents_processed.add(0, {"status": status})

QUEUE_NAME = "doc_queue"
RETRY_DELAY_SECONDS = 5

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

def record_outcome(status, started):
    documents_processed.add(1, {"status": status})
    processing_duration.record(time.monotonic() - started, {"status": status})


# Its own span: the pika consumer span has already ended by the time this runs
# on the processing thread, so errors recorded on that one would be lost.
@tracer.start_as_current_span("process_document")
def process_file(file_id):
    span = trace.get_current_span()
    span.set_attribute("document.id", file_id)
    started = time.monotonic()
    logger.info("Received task: process file ID %s", file_id)

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        # The same document can be queued more than once (the sweeper re-sends
        # stuck ones), so skip it if it is already done instead of paying to
        # embed it again.
        cursor.execute(
            "UPDATE documents SET status = 'PROCESSING', updated_at = now() "
            "WHERE id = %s AND status <> 'COMPLETED' RETURNING file_path",
            (file_id,),
        )
        record = cursor.fetchone()
        conn.commit()
        if not record:
            logger.info("Document %s is already completed or no longer exists, skipping", file_id)
            return
        # The stored name, e.g. "<uuid>.pdf". Older rows store the original name here.
        filename = record[0]
        file_path = os.path.join(UPLOAD_FOLDER, filename)

        logger.info("Reading file: %s", filename)

        text_content = ""
        with tracer.start_as_current_span("read_document"):
            if filename.lower().endswith(".pdf"):
                loader = PyPDFLoader(file_path)
                pages = loader.load()
                for page in pages: text_content += page.page_content + "\n"
            else:
                with open(file_path, "r", encoding="utf-8") as f:
                    text_content = f.read()

        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        chunks = text_splitter.split_text(text_content)
        logger.info("Generated %d chunks", len(chunks))
        if not chunks:
            # e.g. a scanned PDF: without this it would be COMPLETED but unsearchable
            raise ValueError(f"No readable text found in {filename}")

        logger.info("Contacting OpenAI to generate embeddings")
        with tracer.start_as_current_span("generate_embeddings"):
            embeddings = OpenAIEmbeddings()
            vectors = embeddings.embed_documents(chunks)

        logger.info("Saving to database")
        # A message can be redelivered after its work was committed (the broker
        # connection dropped before the ack), so replace chunks, never append.
        cursor.execute("DELETE FROM document_chunks WHERE document_id = %s", (file_id,))
        # executemany, not execute_values: that inlines the values into the SQL,
        # which would copy document text into the span's db.statement.
        cursor.executemany(
            "INSERT INTO document_chunks (document_id, content, chunk_index, embedding) VALUES (%s, %s, %s, %s)",
            [(file_id, chunk_text, index, vector) for index, (chunk_text, vector) in enumerate(zip(chunks, vectors))]
        )

        cursor.execute("UPDATE documents SET status = 'COMPLETED', updated_at = now() WHERE id = %s", (file_id,))
        conn.commit()
        logger.info("Document %s is now searchable", file_id)
        span.set_attribute("document.chunks", len(chunks))
        document_chunks.record(len(chunks))
        record_outcome("completed", started)

    except psycopg2.OperationalError:
        raise
    except Exception as e:
        logger.exception("Failed to process document %s", file_id)
        span.record_exception(e)
        span.set_status(Status(StatusCode.ERROR, type(e).__name__))
        conn.rollback()
        cursor.execute("UPDATE documents SET status = 'FAILED', updated_at = now() WHERE id = %s", (file_id,))
        conn.commit()
        record_outcome("failed", started)
    finally:
        cursor.close()
        conn.close()


def handle_delivery(connection, channel, delivery_tag, body):
    """Runs on the processing thread, so the main thread stays free to send
    RabbitMQ heartbeats however long a document takes.

    pika channels are not thread-safe: the ack/nack has to be handed back to
    the connection's thread with add_callback_threadsafe.
    """
    settle = functools.partial(channel.basic_ack, delivery_tag=delivery_tag)
    try:
        process_file(int(body.decode()))
    except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
        logger.warning("Database unavailable, requeueing: %s", e)
        time.sleep(RETRY_DELAY_SECONDS)
        settle = functools.partial(channel.basic_nack, delivery_tag=delivery_tag, requeue=True)
    except Exception:
        logger.exception("Dropping unprocessable message %r", body)

    try:
        connection.add_callback_threadsafe(settle)
    except pika.exceptions.AMQPError as e:
        logger.warning("Connection closed before ack, broker will redeliver: %s", e)


def on_message(executor, connection, channel, method, properties, body):
    # copy_context so tracing context follows the work onto the processing thread
    context = contextvars.copy_context()
    executor.submit(context.run, handle_delivery, connection, channel, method.delivery_tag, body)


def main():
    logger.info("Worker connecting to RabbitMQ at %s", RABBIT_HOST)

    # One thread, so a redelivered message waits for any older run of the same
    # document to finish rather than racing it.
    executor = ThreadPoolExecutor(max_workers=1)
    credentials = pika.PlainCredentials(RABBIT_USER, RABBIT_PASS)
    parameters = pika.ConnectionParameters(host=RABBIT_HOST, credentials=credentials)

    while True:
        try:
            connection = pika.BlockingConnection(parameters)
            channel = connection.channel()
            channel.queue_declare(queue=QUEUE_NAME, durable=True)

            logger.info("Worker started, waiting for messages in %s", QUEUE_NAME)

            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(
                queue=QUEUE_NAME,
                on_message_callback=functools.partial(on_message, executor, connection),
            )
            channel.start_consuming()
        except pika.exceptions.AMQPError as e:
            logger.warning("RabbitMQ unavailable (%r), retrying in %s seconds", e, RETRY_DELAY_SECONDS)
            time.sleep(RETRY_DELAY_SECONDS)

if __name__ == "__main__":
    main()
