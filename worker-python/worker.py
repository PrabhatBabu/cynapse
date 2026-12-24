import contextvars
import functools
import logging
import random
import openai
import pika
import psycopg2
import os
import time
from concurrent.futures import ThreadPoolExecutor
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_openai import OpenAIEmbeddings # NEW
from dotenv import load_dotenv # NEW
from pypdf.errors import PyPdfError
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
RECONNECT_DELAY_SECONDS = 5

# Retries for temporary errors: attempt n waits about BASE * 2^(n-1) seconds
# (capped), with jitter so that several workers don't all retry at once.
MAX_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 5
BACKOFF_CAP_SECONDS = 60
# The OpenAI client also retries quickly on its own before we see an error
OPENAI_MAX_RETRIES = 3
OPENAI_TIMEOUT_SECONDS = 60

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


def backoff_delay(attempt):
    """Exponential backoff with jitter: a random wait between half and all of
    BASE * 2^(attempt-1) seconds, capped at BACKOFF_CAP_SECONDS."""
    ceiling = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
    return random.uniform(ceiling / 2, ceiling)


# --- Error sorting ---------------------------------------------------------

TRANSIENT = "transient"  # may work on a later try: retry with backoff
PERMANENT = "permanent"  # the document itself is the problem: fail now
CONFIG = "config"        # our setup is wrong (e.g. API key): fail now, needs a human

# Shown to the user through documents.last_error, so no internal details
MSG_NO_TEXT = "No readable text found. Scanned or handwritten documents are not supported."
MSG_UNREADABLE = "The file could not be read. It may be damaged or in an unsupported format."
MSG_MISSING = "The uploaded file could not be found. Please upload it again."
MSG_REJECTED = "The AI service could not process this document."
MSG_SERVICE = "The AI service is not set up correctly. Please try again later."
MSG_TEMPORARY = "A temporary error kept this document from being processed. Please try again later."
MSG_UNEXPECTED = "An unexpected error occurred while processing this document."
MSG_GAVE_UP = "Processing this document stopped unexpectedly several times. It may be too large or damaged."


class NoTextError(Exception):
    """The file was read but contains no extractable text."""


class GaveUpError(Exception):
    """Earlier tries never finished, e.g. the worker crashed on this document."""


def classify(exc):
    """Returns (kind, message for the user) for an error raised while processing."""
    if isinstance(exc, openai.RateLimitError):
        # Out of credit is reported as a rate limit, but waiting won't fix it
        if getattr(exc, "code", None) == "insufficient_quota":
            return CONFIG, MSG_SERVICE
        return TRANSIENT, MSG_TEMPORARY
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError, openai.NotFoundError)):
        return CONFIG, MSG_SERVICE
    if isinstance(exc, (openai.BadRequestError, openai.UnprocessableEntityError)):
        return PERMANENT, MSG_REJECTED
    if isinstance(exc, (openai.APIConnectionError, openai.InternalServerError, openai.ConflictError)):
        return TRANSIENT, MSG_TEMPORARY
    if isinstance(exc, (psycopg2.OperationalError, psycopg2.InterfaceError)):
        return TRANSIENT, MSG_TEMPORARY
    if isinstance(exc, NoTextError):
        return PERMANENT, MSG_NO_TEXT
    if isinstance(exc, GaveUpError):
        return PERMANENT, MSG_GAVE_UP
    if isinstance(exc, FileNotFoundError):
        return PERMANENT, MSG_MISSING
    if isinstance(exc, (PyPdfError, UnicodeDecodeError)):
        return PERMANENT, MSG_UNREADABLE
    # Unknown: most likely a bug or a rare outage. Retrying is capped by
    # MAX_ATTEMPTS, so this can't loop forever.
    return TRANSIENT, MSG_UNEXPECTED


# --- Processing ------------------------------------------------------------

# Its own span: the pika consumer span has already ended by the time this runs
# on the processing thread, so errors recorded on that one would be lost.
@tracer.start_as_current_span("process_document")
def process_file(file_id):
    """Processes one document. Returns None when the message is done with
    (ack), or a delay in seconds after which it should be tried again.

    Raises psycopg2.OperationalError/InterfaceError when the database can't be
    reached at all, so nothing could be recorded.
    """
    span = trace.get_current_span()
    span.set_attribute("document.id", file_id)
    started = time.monotonic()
    logger.info("Received task: process file ID %s", file_id)

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Only one worker at a time may process a document. The lock belongs
            # to this connection, so Postgres releases it if the worker dies.
            cursor.execute("SELECT pg_try_advisory_lock(%s)", (file_id,))
            got_lock = cursor.fetchone()[0]
            conn.commit()
            if not got_lock:
                logger.info("Document %s is being processed by another worker, skipping this copy", file_id)
                return None

            try:
                if index_document(conn, cursor, file_id, span):
                    record_outcome("completed", started)
                return None
            except Exception as e:
                conn.rollback()
                return handle_failure(conn, cursor, file_id, e, span, started)
    finally:
        # Closing the connection also releases the advisory lock
        conn.close()


def index_document(conn, cursor, file_id, span):
    """Reads, embeds and stores one document. Returns False if there was
    nothing to do."""
    # The same document can be queued more than once (the sweeper re-sends
    # stuck ones), so skip it if it is already done instead of paying to
    # embed it again.
    # The attempt is counted here, before the work, so that tries which crash
    # the worker count too. Otherwise such a document would cycle forever
    # between the dead letter queue and the sweeper.
    cursor.execute(
        "UPDATE documents SET status = 'PROCESSING', attempts = COALESCE(attempts, 0) + 1, "
        "updated_at = now() WHERE id = %s AND status <> 'COMPLETED' RETURNING file_path, attempts",
        (file_id,),
    )
    record = cursor.fetchone()
    conn.commit()
    if not record:
        logger.info("Document %s is already completed or no longer exists, skipping", file_id)
        return False
    # The stored name, e.g. "<uuid>.pdf". Older rows store the original name here.
    filename, attempts = record
    if attempts > MAX_ATTEMPTS:
        # Failed tries end in FAILED at MAX_ATTEMPTS, so getting here means
        # earlier tries never finished
        raise GaveUpError(f"Document {file_id} reached attempt {attempts} without finishing")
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

    # Postgres text can't hold NUL characters, which some PDFs contain
    text_content = text_content.replace("\x00", "")
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
    chunks = text_splitter.split_text(text_content)
    logger.info("Generated %d chunks", len(chunks))
    if not chunks:
        # e.g. a scanned PDF: without this it would be COMPLETED but unsearchable
        raise NoTextError(f"No readable text found in {filename}")

    logger.info("Contacting OpenAI to generate embeddings")
    with tracer.start_as_current_span("generate_embeddings"):
        embeddings = OpenAIEmbeddings(max_retries=OPENAI_MAX_RETRIES, timeout=OPENAI_TIMEOUT_SECONDS)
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

    cursor.execute(
        "UPDATE documents SET status = 'COMPLETED', last_error = NULL, updated_at = now() WHERE id = %s",
        (file_id,),
    )
    conn.commit()
    logger.info("Document %s is now searchable", file_id)
    span.set_attribute("document.chunks", len(chunks))
    document_chunks.record(len(chunks))
    return True


def handle_failure(conn, cursor, file_id, error, span, started):
    """Records a failed try. Returns a retry delay, or None once the document
    is marked FAILED."""
    kind, message = classify(error)
    span.record_exception(error)
    span.set_attribute("error.kind", kind)

    if kind == TRANSIENT:
        # Back to PENDING while it waits for the next try. The attempt was
        # already counted when it started.
        cursor.execute(
            "UPDATE documents SET status = 'PENDING', last_error = %s, updated_at = now() "
            "WHERE id = %s RETURNING attempts",
            (message, file_id),
        )
        row = cursor.fetchone()
        conn.commit()
        attempts = row[0] if row else MAX_ATTEMPTS
        if attempts < MAX_ATTEMPTS:
            delay = backoff_delay(attempts)
            logger.warning(
                "Temporary error on document %s (attempt %d of %d), retrying in %.0fs: %r",
                file_id, attempts, MAX_ATTEMPTS, delay, error,
            )
            return delay
        logger.error("Document %s failed after %d attempts: %r", file_id, attempts, error)
    elif kind == CONFIG:
        # Every document will fail until someone fixes the setup. It is marked
        # FAILED so the user can retry later; the failure alert fires.
        logger.error("Configuration problem, check the OpenAI API key and account: %r", error)
    else:
        logger.warning("Document %s can't be processed: %r", file_id, error)

    span.set_status(Status(StatusCode.ERROR, type(error).__name__))
    cursor.execute(
        "UPDATE documents SET status = 'FAILED', last_error = %s, updated_at = now() WHERE id = %s",
        (message, file_id),
    )
    conn.commit()
    record_outcome("failed", started)
    return None


def handle_delivery(connection, channel, delivery_tag, body):
    """Runs on the processing thread, so the main thread stays free to send
    RabbitMQ heartbeats however long a document takes.

    pika channels are not thread-safe: the ack/nack has to be handed back to
    the connection's thread with add_callback_threadsafe.
    """
    retry_after = None
    dead_letter = False
    try:
        file_id = int(body.decode())
    except (UnicodeDecodeError, ValueError):
        logger.error("Unprocessable message %r, moving it to the dead letter queue", body)
        dead_letter = True
    else:
        try:
            retry_after = process_file(file_id)
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
            # Nothing could be recorded, so this doesn't count as an attempt
            retry_after = backoff_delay(3)
            logger.warning("Database unavailable, retrying document %s in %.0fs: %s", file_id, retry_after, e)
        except Exception:
            # A failure while recording a failure; keep the message
            retry_after = backoff_delay(3)
            logger.exception("Unexpected error handling document %s, retrying in %.0fs", file_id, retry_after)

    if dead_letter:
        # Rejected without requeue: RabbitMQ moves it to doc_queue.dlq
        settle = functools.partial(channel.basic_reject, delivery_tag=delivery_tag, requeue=False)
    elif retry_after is None:
        settle = functools.partial(channel.basic_ack, delivery_tag=delivery_tag)
    else:
        # Held while waiting; with prefetch 1 this worker takes nothing else
        # meanwhile, but other replicas keep working
        time.sleep(retry_after)
        settle = functools.partial(channel.basic_nack, delivery_tag=delivery_tag, requeue=True)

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
            # passive: only check it exists. The backend declares it with its
            # dead letter settings, and a plain declaration here would conflict.
            channel.queue_declare(queue=QUEUE_NAME, passive=True)

            logger.info("Worker started, waiting for messages in %s", QUEUE_NAME)

            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(
                queue=QUEUE_NAME,
                on_message_callback=functools.partial(on_message, executor, connection),
            )
            channel.start_consuming()
        # OSError too: when the RabbitMQ container is stopped its hostname stops
        # resolving, and pika raises socket.gaierror rather than an AMQPError
        except (pika.exceptions.AMQPError, OSError) as e:
            logger.warning("RabbitMQ unavailable (%r), retrying in %s seconds", e, RECONNECT_DELAY_SECONDS)
            time.sleep(RECONNECT_DELAY_SECONDS)

if __name__ == "__main__":
    main()
