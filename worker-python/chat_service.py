from flask import Flask, request, jsonify
import logging
import psycopg2
import os
from langchain_openai import OpenAIEmbeddings, ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from dotenv import load_dotenv
from logging_config import setup_logging
from opentelemetry import trace

load_dotenv()
setup_logging()
logger = logging.getLogger("chat_service")
tracer = trace.get_tracer("chat_service")

app = Flask(__name__)

DB_HOST = os.getenv("DB_HOST")
DB_NAME = os.getenv("DB_NAME")
DB_USER = os.getenv("DB_USER") 
DB_PASS = os.getenv("DB_PASS")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")

def get_db_connection():
    return psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)

@app.route('/chat', methods=['POST'])
def chat_with_document():
    data = request.json
    question = data.get('question')

    if not question:
        return jsonify({"error": "Question is required"}), 400

    # Length only: user questions must not end up in stored logs
    logger.info("Received question (%d characters)", len(question))

    try:
        with tracer.start_as_current_span("embed_question"):
            embeddings = OpenAIEmbeddings()
            query_vector = embeddings.embed_query(question)

        conn = get_db_connection()
        cursor = conn.cursor()
        
        sql = """
            SELECT content 
            FROM document_chunks 
            ORDER BY embedding <-> %s::vector 
            LIMIT 3;
        """
        cursor.execute(sql, (query_vector,))
        results = cursor.fetchall()
        
        context_text = "\n\n".join([row[0] for row in results])
        conn.close()

        if not context_text:
            return jsonify({"answer": "I couldn't find any relevant information in the documents."})

        # Ask OpenAI
        llm = ChatOpenAI(model_name=OPENAI_CHAT_MODEL, temperature=0)
        
        prompt_template = ChatPromptTemplate.from_template("""
        You are a helpful assistant. Answer the question based ONLY on the following context:
        
        {context}
        
        Question: {question}
        """)
        
        prompt = prompt_template.format_messages(context=context_text, question=question)
        with tracer.start_as_current_span("generate_answer"):
            response = llm.invoke(prompt)

        return jsonify({"answer": response.content})

    except Exception as e:
        logger.exception("Chat request failed")
        trace.get_current_span().record_exception(e)
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)
