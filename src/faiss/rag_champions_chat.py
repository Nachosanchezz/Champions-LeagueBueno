import json
from pathlib import Path
from typing import List, Dict, Any
import os

import faiss
import requests
from sentence_transformers import SentenceTransformer

# ==========================
# RUTAS Y CONFIGURACIÓN
# ==========================

BASE_DIR = Path(__file__).resolve().parents[2]
INDEX_DIR = BASE_DIR / "index"

INDEX_PATH = INDEX_DIR / "faiss_index_champions.bin"
META_PATH = INDEX_DIR / "metadatos_champions.json"

EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

OLLAMA_URL = "http://localhost:11434/api/chat"
LLM_MODEL = "deepseek-r1:7b"   # modelo que tienes en Ollama

# Nombres de bloques según tus JSONL
BLOCK_CLUBES_STATS = "ucl_block_clubes_stats"
BLOCK_CONTEXTO = "ucl_block_contexto_general"
BLOCK_FINALES = "ucl_block_finales"
BLOCK_GOLEADORES = "ucl_block_goleadores"
BLOCK_JUGADORES_STATS = "ucl_block_jugadores_stats"  # OJO: una sola 's'
BLOCK_PARTIDOS = "ucl_block_partidos"


# ==========================
# CARGA ÍNDICE + EMBEDDER
# ==========================

print("[INFO] Cargando índice FAISS y metadatos de Champions...")
if not INDEX_PATH.exists():
    raise FileNotFoundError(f"No se encuentra el índice: {INDEX_PATH}")
if not META_PATH.exists():
    raise FileNotFoundError(f"No se encuentran los metadatos: {META_PATH}")

index = faiss.read_index(str(INDEX_PATH))

with META_PATH.open("r", encoding="utf-8") as f:
    METADATOS: List[Dict[str, Any]] = json.load(f)

print(f"[INFO] Chunks en índice: {index.ntotal}")
print("[INFO] Cargando modelo de embeddings...")
os.environ["HF_HUB_OFFLINE"] = "0"  # pon "1" si ya tienes el modelo descargado y quieres offline
embedder = SentenceTransformer(EMBEDDING_MODEL_NAME)


# ==========================
# RETRIEVAL CON FILTRO POR BLOQUES
# ==========================

def retrieve_context(
    question: str,
    k: int = 5,
    allowed_blocks: List[str] | None = None,
    fetch_k: int = 200,
) -> List[Dict[str, Any]]:
    """
    Dada una pregunta, devuelve los k chunks más parecidos.
    Si allowed_blocks no es None, solo devuelve chunks cuyo 'block'
    contenga alguno de esos textos (por ejemplo: 'ucl_block_goleadores').
    """
    q_vec = embedder.encode([question]).astype("float32")

    # Pedimos más vecinos de los que vamos a usar para poder filtrar luego
    distances, indices = index.search(q_vec, fetch_k)

    results: List[Dict[str, Any]] = []
    for idx in indices[0]:
        if not (0 <= idx < len(METADATOS)):
            continue

        doc = METADATOS[idx]
        block = (doc.get("block") or "").lower()

        if allowed_blocks is not None:
            ok = any(b.lower() in block for b in allowed_blocks)
            if not ok:
                continue

        results.append(doc)
        if len(results) >= k:
            break

    return results


# ==========================
# LLAMADA A OLLAMA (DEEPSEEK)
# ==========================

def _post_to_ollama(payload: dict) -> dict:
    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=180)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print("❌ Error llamando a Ollama:", e)
        return {"error": str(e)}


def call_llm(prompt: str, system_prompt: str | None = None) -> str:
    """
    Llama al modelo deepseek-r1:7b a través de Ollama
    y devuelve la respuesta en 'message.content'.
    Si viene vacío, intenta usar 'message.thinking'.
    """
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": 256,
        },
    }

    data = _post_to_ollama(payload)

    # Si hay error, lo devolvemos como texto para verlo
    if isinstance(data, dict) and "error" in data:
        return f"No he podido llamar correctamente al modelo. Detalle: {data['error']}"

    # Formato real que has enseñado:
    # {
    #   "model": "...",
    #   "message": {
    #       "role": "assistant",
    #       "content": "...",
    #       "thinking": "..."
    #   },
    #   "done": true,
    #   ...
    # }

    content = ""
    thinking = ""

    if isinstance(data, dict) and "message" in data:
        msg = data.get("message") or {}
        content = (msg.get("content") or "").strip()
        thinking = (msg.get("thinking") or "").strip()
    else:
        # Por si cambia el formato, devolvemos algo visible
        content = str(data).strip()

    if content:
        return content

    if thinking:
        return thinking

    return (
        "He recibido una respuesta vacía o no válida del modelo. "
        "Revisa la configuración de Ollama o prueba con otro modelo local."
    )


# ==========================
# PROMPT RAG
# ==========================

def build_rag_prompt(question: str, context_docs: List[Dict[str, Any]]) -> str:
    """
    Construye el prompt que se le pasa al modelo usando los textos recuperados.
    """
    context_parts = []
    for doc in context_docs:
        block = doc.get("block", "desconocido")
        title = doc.get("chapter_title") or ""

        prefix = f"[Bloque: {block}"
        if title:
            prefix += f" | Título: {title}"
        prefix += "]\n"

        texto = doc.get("texto", "")[:500]
        context_parts.append(prefix + texto)

    context_str = "\n\n---\n\n".join(context_parts)

    prompt = f"""
Eres un asistente experto en la historia, estadísticas y contexto de la UEFA Champions League.

Debes usar EXCLUSIVAMENTE la siguiente información de contexto para responder.
Si la respuesta no está claramente en el contexto, di que no aparece en los documentos
y no inventes datos.

[CONTEXTO]
{context_str}
[FIN CONTEXTO]

Pregunta del usuario:
{question}

Responde SIEMPRE en español, de forma clara, estructurada y concisa.
Si te piden números (goles, temporadas, finales, títulos, etc.), da primero la cifra
y luego una explicación breve de 1–2 frases.
"""
    return prompt.strip()


# ==========================
# FUNCIÓN PRINCIPAL RAG
# ==========================

def answer_with_rag(question: str, k: int = 5) -> Dict[str, Any]:
    q_lower = question.lower()

    # Lista de bloques a priorizar según el tipo de pregunta
    allowed_blocks: List[str] = []

    # 🔹 Preguntas sobre GOLES / GOLEADORES / JUGADORES
    if any(term in q_lower for term in ["goleador", "goles", "gol", "pichichi", "delantero"]):
        allowed_blocks.extend([
            BLOCK_GOLEADORES,       # datos por temporada
            BLOCK_JUGADORES_STATS,  # stats de jugadores
            BLOCK_CONTEXTO,         # capítulos con récords globales
        ])

    # 🔹 Preguntas sobre CLUBES / TÍTULOS / CAMPEONES
    if any(term in q_lower for term in ["equipo", "club", "título", "titulos", "títulos", "campeón", "campeones", "palmarés", "palmares"]):
        allowed_blocks.extend([
            BLOCK_FINALES,   # resultados de finales
            BLOCK_CONTEXTO,  # capítulos donde hablas de palmarés y rankings
        ])

    # 🔹 Preguntas sobre PARTIDOS / RESULTADOS CONCRETOS
    if any(term in q_lower for term in ["partido", "resultado", "marcador", "jornada", "fase de grupos", "octavos", "cuartos", "semifinal"]):
        allowed_blocks.extend([
            BLOCK_PARTIDOS,
            BLOCK_FINALES,
        ])

    # 🔹 Preguntas de HISTORIA / CONTEXTO / FORMATO / DICCIONARIO
    if any(term in q_lower for term in ["historia", "contexto", "introducción", "introduccion", "formato", "reglas", "diccionario", "glosario", "qué es la champions", "que es la champions"]):
        allowed_blocks.append(BLOCK_CONTEXTO)

    # Si no hemos detectado ningún tipo de pregunta, usamos todos los bloques
    if not allowed_blocks:
        blocks_for_search = None
    else:
        # Quitamos duplicados manteniendo orden
        blocks_for_search = list(dict.fromkeys(allowed_blocks))

    # 1) Retrieval con filtros (si hay reglas) o general
    context_docs = retrieve_context(
        question,
        k=k,
        allowed_blocks=blocks_for_search,
        fetch_k=80,   # buscamos más vecinos y luego filtramos
    )

    # 2) Si después de filtrar no hay NADA, caemos al retrieval normal (todos los bloques)
    if not context_docs:
        context_docs = retrieve_context(question, k=k, allowed_blocks=None, fetch_k=80)

    prompt = build_rag_prompt(question, context_docs)

    system_prompt = (
        "Eres un asistente especializado en la UEFA Champions League. "
        "Respondes SIEMPRE en español, en un máximo de 3 frases. "
        "No expliques tu proceso de pensamiento ni digas cosas como "
        "'el usuario me pregunta' o 'reviso el contexto': ve directo a la respuesta. "
        "Solo puedes usar la información del contexto que se te proporciona. "
        "Si el contexto no contiene claramente la respuesta (por ejemplo, el nombre del jugador "
        "o del club), responde literalmente: 'En mis documentos no aparece explícitamente ese dato'. "
        "No inventes ni rellenes con suposiciones."
    )

    # DEBUG: ver qué contexto se está usando
    print("\n[DEBUG] Chunks usados como contexto:\n")
    for i, doc in enumerate(context_docs, start=1):
        block = doc.get("block", "desconocido")
        data = doc.get("data", {}) or {}
        player = data.get("Player") or data.get("Jugador")
        club = data.get("Club") or data.get("Equipo")
        goals = data.get("Goals") or data.get("Goles")
        titles = data.get("Titles") or data.get("UCL_Titles")
        season = data.get("Season") or data.get("season")
        print(f"--- Chunk {i} ---")
        print(f"Block: {block} | Season: {season} | Player: {player} | Club: {club} | Goals: {goals} | Titles: {titles}")
        print(doc.get("texto", "")[:250], "...\n")
    print("[FIN DEBUG CONTEXTO]\n")

    answer = call_llm(prompt, system_prompt=system_prompt)

    return {
        "question": question,
        "answer": answer,
        "context_docs": context_docs,
    }


# ==========================
# CLI DE PRUEBA
# ===========================

if __name__ == "__main__":
    print(">>> Chat RAG Champions League (DeepSeek + FAISS). Escribe 'salir' para terminar.")
    while True:
        q = input("\nTú: ").strip()
        if not q:
            continue
        if q.lower() in {"salir", "exit", "quit"}:
            break

        result = answer_with_rag(q, k=10)

        print("\nAsistente:\n")
        print(result["answer"])

        print("\n[Bloques usados]")
        for i, doc in enumerate(result["context_docs"], start=1):
            block = doc.get("block", "desconocido")
            title = doc.get("chapter_title") or ""
            print(f"{i}. Bloque: {block} | Título: {title}")
