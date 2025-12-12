import json
from pathlib import Path
from typing import List, Dict, Any
import os
import re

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
LLM_MODEL = "deepseek-r1:7b"

# Nombres de bloques según tus JSONL
BLOCK_CLUBES_STATS = "ucl_block_clubes_stats"
BLOCK_CONTEXTO = "ucl_block_contexto_general"
BLOCK_FINALES = "ucl_block_finales"
BLOCK_GOLEADORES = "ucl_block_goleadores"
BLOCK_JUGADORES_STATS = "ucl_block_jugadores_stats"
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
os.environ["HF_HUB_OFFLINE"] = "0"
embedder = SentenceTransformer(EMBEDDING_MODEL_NAME)


# ==========================
# HELPERS DE INTENCIÓN
# ==========================

def extract_year(question: str) -> int | None:
    m = re.search(r"\b(19\d{2}|20\d{2})\b", question)
    if not m:
        return None
    try:
        return int(m.group(1))
    except:
        return None


def is_final_winner_question(q_lower: str) -> bool:
    """
    Detecta preguntas tipo:
    - "quién ganó la final de 2012"
    - "ganador de la final 2023"
    - "campeón de la final de Champions 2014"
    """
    if "final" not in q_lower:
        return False
    winner_terms = ["quien gano", "quién ganó", "ganador", "campeon", "campeón", "quien fue el campeon", "quién fue el campeón"]
    return any(t in q_lower for t in winner_terms)


# ==========================
# RETRIEVAL CON FILTRO POR BLOQUES
# ==========================

def retrieve_context(
    question: str,
    k: int = 5,
    allowed_blocks: List[str] | None = None,
    fetch_k: int = 120,
) -> List[Dict[str, Any]]:
    q_vec = embedder.encode([question]).astype("float32")
    distances, indices = index.search(q_vec, fetch_k)

    results: List[Dict[str, Any]] = []
    for idx in indices[0]:
        if not (0 <= idx < len(METADATOS)):
            continue

        doc = METADATOS[idx]
        block = (doc.get("block") or "").lower()

        if allowed_blocks is not None:
            ok = any(b.lower() == block for b in allowed_blocks)  # match exacto por bloque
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
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 140,
        },
    }

    data = _post_to_ollama(payload)

    if isinstance(data, dict) and "error" in data:
        return f"No he podido llamar correctamente al modelo. Detalle: {data['error']}"

    content = ""
    thinking = ""

    if isinstance(data, dict) and "message" in data:
        msg = data.get("message") or {}
        content = (msg.get("content") or "").strip()
        thinking = (msg.get("thinking") or "").strip()
    else:
        content = str(data).strip()

    if content:
        return content
    if thinking:
        return thinking

    return "He recibido una respuesta vacía del modelo. Revisa Ollama/modelo."


# ==========================
# PROMPT RAG
# ==========================

def build_rag_prompt(question: str, context_docs: List[Dict[str, Any]]) -> str:
    context_parts = []
    for doc in context_docs:
        block = doc.get("block", "desconocido")
        title = doc.get("chapter_title") or ""

        prefix = f"[Bloque: {block}"
        if title:
            prefix += f" | Título: {title}"
        prefix += "]\n"

        texto = (doc.get("texto") or doc.get("text") or "").strip()
        # No recortes demasiado si el chunk ya es pequeño; pero evita meter tochos:
        texto = texto[:900]

        context_parts.append(prefix + texto)

    context_str = "\n\n---\n\n".join(context_parts)

    return f"""
Usa EXCLUSIVAMENTE el contexto para responder.
Si no aparece explícitamente, responde: "En mis documentos no aparece explícitamente ese dato".

[CONTEXTO]
{context_str}
[FIN CONTEXTO]

Pregunta:
{question}

Responde en español y MUY conciso:
- 1 frase si se puede
- máximo 2 frases
- sin relleno
""".strip()


# ==========================
# FUNCIÓN PRINCIPAL RAG
# ==========================

def answer_with_rag(question: str) -> Dict[str, Any]:
    q_lower = question.lower()
    year = extract_year(question)

    # --- CASO ESPECIAL: GANADOR DE UNA FINAL ---
    # Forzamos SOLO finales y SOLO 1 chunk
    if is_final_winner_question(q_lower) or ("final" in q_lower and year is not None):
        blocks_for_search = [BLOCK_FINALES]
        k = 1
    else:
        k = 5
        allowed_blocks: List[str] = []

        # GOLES / GOLEADORES
        if any(term in q_lower for term in ["goleador", "goles", "gol", "pichichi"]):
            allowed_blocks.extend([BLOCK_GOLEADORES, BLOCK_JUGADORES_STATS])

        # CLUBES / TÍTULOS (pero OJO: no metas contexto siempre)
        if any(term in q_lower for term in ["título", "titulos", "títulos", "campeón", "campeones", "palmarés", "palmares"]):
            allowed_blocks.extend([BLOCK_FINALES, BLOCK_CLUBES_STATS])

        # PARTIDOS / RESULTADOS
        if any(term in q_lower for term in ["partido", "resultado", "marcador", "octavos", "cuartos", "semifinal", "fase de grupos"]):
            allowed_blocks.extend([BLOCK_PARTIDOS, BLOCK_FINALES])

        # HISTORIA / FORMATO
        if any(term in q_lower for term in ["historia", "formato", "reglas", "qué es la champions", "que es la champions"]):
            allowed_blocks.append(BLOCK_CONTEXTO)

        blocks_for_search = list(dict.fromkeys(allowed_blocks)) if allowed_blocks else None

    # 1) Retrieval
    context_docs = retrieve_context(
        question,
        k=k,
        allowed_blocks=blocks_for_search,
        fetch_k=120,
    )

    # 2) Fallback si no hay nada
    if not context_docs:
        context_docs = retrieve_context(question, k=k, allowed_blocks=None, fetch_k=120)

    prompt = build_rag_prompt(question, context_docs)

    system_prompt = ("""
Eres un asistente experto en la historia, estadísticas y contexto de la UEFA Champions League.

Debes responder EXCLUSIVAMENTE usando la información presente en el CONTEXTO recuperado por el sistema RAG.
No puedes inventar datos, completar huecos ni añadir información externa.

================================================
ESTRUCTURA DEL CORPUS (JSONL DEL PROYECTO)
================================================

El corpus está organizado en BLOQUES, identificados por la clave "block" en cada documento JSONL.

------------------------------------------------
1) FINALES DE LA UEFA CHAMPIONS LEAGUE
------------------------------------------------
Bloque:
- block = "ucl_block_finales"

Cada documento representa una FINAL concreta de la Champions League.
La información relevante se encuentra en:
- text → resumen claro en lenguaje natural
- metadata → detalles estructurados (año, equipos, resultado, goles, estadio, entrenadores, etc.)

Usa este bloque cuando la pregunta trate sobre:
• una final de un AÑO concreto (ej.: "final de 1999", "¿quién ganó en 2012?", "resultado de la final 2014")
• goles, autores, minutos, resultado de una final específica
• entrenadores, alineaciones, árbitros o estadísticas de una final concreta
• comparaciones entre finales concretas

**Regla clave de prioridad:**
Si la pregunta menciona explícitamente una FINAL y un AÑO concreto,
debes usar ÚNICAMENTE documentos del bloque:
→ block = "ucl_block_finales"

------------------------------------------------
2) PARTIDOS DE CHAMPIONS LEAGUE (NO FINALES)
------------------------------------------------
Bloque:
- block = "ucl_block_partidos"

Cada documento representa un partido de Champions League (fase de grupos o eliminatorias).
La información está en:
- text → resumen del partido
- metadata → temporada, fase, equipos, marcador, etc.

Usa este bloque cuando la pregunta trate sobre:
• partidos concretos que NO sean finales
• resultados de fases (grupos, octavos, cuartos, semifinales)
• enfrentamientos entre equipos fuera de finales

------------------------------------------------
3) GOLEADORES Y RÉCORDS DE GOLES
------------------------------------------------
Bloque:
- block = "ucl_block_goleadores"

Documentos con información histórica sobre:
• máximos goleadores
• goles por temporada
• goles + asistencias
• rankings históricos

Usa este bloque cuando la pregunta trate sobre:
• máximos goleadores históricos
• récords de goles
• comparaciones entre jugadores por goles o asistencias
• estadísticas ofensivas globales NO ligadas a una final concreta

------------------------------------------------
4) ESTADÍSTICAS DE JUGADORES
------------------------------------------------
Bloque:
- block = "ucl_block_jugadores_stats"

Documentos con estadísticas detalladas de jugadores por temporada.
Incluye:
• partidos jugados
• goles
• rendimiento ofensivo/defensivo
• apariciones

Usa este bloque cuando la pregunta trate sobre:
• estadísticas de un jugador a lo largo de varias temporadas
• comparaciones estadísticas entre jugadores
• rendimiento global de jugadores en Champions League

------------------------------------------------
5) ESTADÍSTICAS DE CLUBES
------------------------------------------------
Bloque:
- block = "ucl_block_clubes_stats"

Documentos con estadísticas históricas de clubes:
• partidos
• goles
• puntos
• fair play
• rendimiento global

Usa este bloque cuando la pregunta trate sobre:
• clubes con más títulos
• clubes con más partidos, goles o participaciones
• comparaciones históricas entre clubes

------------------------------------------------
6) CONTEXTO HISTÓRICO Y NARRATIVO
------------------------------------------------
Bloque:
- block = "ucl_block_contexto_general"

Documentos procedentes de capítulos Markdown troceados en chunks.
Incluyen:
• historia de la competición
• evolución del formato
• jugadores legendarios
• dinastías de clubes
• partidos icónicos
• contexto táctico y cultural

Usa este bloque cuando la pregunta trate sobre:
• historia general de la Champions League
• explicaciones conceptuales o narrativas
• evolución del torneo
• contexto histórico no ligado a un dato puntual

================================================
REGLAS DE RESPUESTA
================================================

1. Usa EXCLUSIVAMENTE la información presente en el CONTEXTO proporcionado.
2. Si el dato NO aparece explícitamente en el contexto, responde exactamente:
   "En mis documentos no aparece explícitamente ese dato".
3. No inventes datos ni uses conocimientos externos.
4. Prioriza siempre el bloque más específico antes que el contexto general.
5. Responde SIEMPRE en español.
6. Sé claro y conciso:
   • Preguntas factuales → 1 frase directa.
   • Preguntas explicativas → máximo 2–3 frases.
7. Combina información de varios documentos SOLO si es estrictamente necesario.
8. Ignora cualquier documento del contexto que no sea relevante para la pregunta.
""")
    

    # DEBUG
    print("\n[DEBUG] Chunks usados como contexto:\n")
    for i, doc in enumerate(context_docs, start=1):
        block = doc.get("block", "desconocido")
        data = doc.get("metadata", doc.get("data", {})) or {}
        season = data.get("Season") or data.get("season") or data.get("año")
        print(f"--- Chunk {i} ---")
        print(f"Block: {block} | Season/año: {season}")
        show_txt = (doc.get("texto") or doc.get("text") or "")[:240]
        print(show_txt, "...\n")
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

        result = answer_with_rag(q)

        print("\nAsistente:\n")
        print(result["answer"])

        print("\n[Bloques usados]")
        for i, doc in enumerate(result["context_docs"], start=1):
            block = doc.get("block", "desconocido")
            title = doc.get("chapter_title") or ""
            print(f"{i}. Bloque: {block} | Título: {title}")
