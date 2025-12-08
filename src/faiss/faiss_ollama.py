"""
Construye un índice FAISS para tu RAG de Champions League
usando EMBEDDINGS LOCALES de OLLAMA (no OpenAI).

- Lee todos los JSONL de data/jsonl:
    ucl_block_partidos.jsonl
    ucl_block_finales.jsonl
    ucl_block_goleadores.jsonl
    ucl_block_jugadores_stats.jsonl
    ucl_block_clubes_stats.jsonl
    ucl_block_contexto_general.jsonl   (el que hicimos con los .md)

- Para cada registro:
    * Si es contexto de markdown -> usa el campo "text".
    * Si es fila de datos -> serializa rec["data"] en un texto plano.

- Llama a Ollama /api/embeddings para obtener el vector.

- Guarda:
    * faiss_index_ollama.bin       -> índice FAISS
    * faiss_metadata_ollama.json   -> lista de metadatos paralela
"""

import os
import json
from pathlib import Path
from typing import List, Dict, Any

import numpy as np
import requests
import faiss
from dotenv import load_dotenv

# ===================== CONFIGURACIÓN BÁSICA ===================== #

# Carga variables de entorno (.env)
load_dotenv()

# Carpeta donde tienes los JSONL
JSONL_DIR = Path("data") / "jsonl"

# Archivos JSONL que quieres indexar
JSONL_FILES = [
    "ucl_block_partidos.jsonl",
    "ucl_block_finales.jsonl",
    "ucl_block_goleadores.jsonl",
    "ucl_block_jugadores_stats.jsonl",
    "ucl_block_clubes_stats.jsonl",
    "ucl_block_contexto_general.jsonl",
]

# Dónde guardamos el índice y los metadatos
OUT_INDEX_PATH = Path("data") / "faiss_index_ollama.bin"
OUT_META_PATH = Path("data") / "faiss_metadata_ollama.json"

# ===================== CONFIG OLLAMA ===================== #

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

EMBEDDINGS_URL = f"{OLLAMA_BASE_URL.rstrip('/')}/api/embeddings"


# ===================== FUNCIONES AUXILIARES ===================== #

def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Carga un .jsonl a lista de dicts."""
    records = []
    if not path.exists():
        print(f"⚠️ Aviso: {path} no existe, se ignora.")
        return records

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                # por si hay alguna línea corrupta
                continue
    return records


def record_to_text(rec: Dict[str, Any]) -> str:
    """
    Convierte un registro JSONL en texto para embebido.

    - Si es contexto markdown → usa rec["text"].
    - Si es fila de datos → une los campos de rec["data"] en un texto plano.
    """
    # Caso 1: contexto markdown
    if rec.get("type") == "context_markdown":
        t = rec.get("text", "").strip()
        if t:
            return t

    # Caso 2: datos tabulares
    data = rec.get("data")
    if isinstance(data, dict):
        parts = []
        for k, v in data.items():
            if v is None or str(v).strip() == "":
                continue
            parts.append(f"{k}: {v}")
        return " | ".join(parts)

    # Si no encaja en nada, devolvemos cadena vacía
    return ""


def embed_text_ollama(text: str) -> List[float]:
    """
    Llama a Ollama para obtener el embedding de 'text'.

    Requiere que Ollama esté corriendo y que tengas un modelo de embeddings:
    ollama pull nomic-embed-text
    """
    payload = {
        "model": EMBED_MODEL,
        "prompt": text
    }
    try:
        resp = requests.post(EMBEDDINGS_URL, json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        # Formato típico: {"embedding": [float, float, ...]}
        emb = data.get("embedding") or data.get("embeddings")
        if not emb:
            raise ValueError(f"Respuesta de Ollama sin 'embedding': {data}")
        # Si es una lista de listas, coge la primera
        if isinstance(emb[0], list):
            emb = emb[0]
        return emb
    except Exception as e:
        print(f"❌ Error obteniendo embedding de Ollama: {e}")
        return []


# ===================== SCRIPT PRINCIPAL ===================== #

def main():
    print("🚀 Construyendo índice FAISS con OLLAMA para tu RAG Champions League...")

    all_embeddings: List[List[float]] = []
    all_metadata: List[Dict[str, Any]] = []

    total_registros = 0

    for filename in JSONL_FILES:
        jsonl_path = JSONL_DIR / filename
        print(f"\n📥 Cargando {jsonl_path} ...")
        records = load_jsonl(jsonl_path)
        print(f"   → {len(records)} registros cargados.")

        for rec in records:
            txt = record_to_text(rec)
            if not txt:
                continue  # saltamos registros vacíos

            emb = embed_text_ollama(txt)
            if not emb:
                continue  # si ha fallado el embedding, saltamos

            all_embeddings.append(emb)

            meta = {
                "block": rec.get("block"),
                "source_file": rec.get("source_file"),
                "provider": rec.get("provider"),
                "type": rec.get("type", "data"),
            }
            # si tiene info extra (por ejemplo chapter_title, chunk_id...)
            if "chapter_title" in rec:
                meta["chapter_title"] = rec["chapter_title"]
            if "chunk_id" in rec:
                meta["chunk_id"] = rec["chunk_id"]

            all_metadata.append(meta)
            total_registros += 1

    print(f"\n📊 Total de embeddings generados: {total_registros}")

    if not all_embeddings:
        print("❌ No se generó ningún embedding. Revisa que Ollama esté activo y los JSONL tengan contenido.")
        return

    # Convertimos a matriz numpy
    matrix = np.array(all_embeddings, dtype="float32")
    print(f"🔢 Matriz embeddings: {matrix.shape}")  # (N, dim)

    # Creamos índice FAISS
    dim = matrix.shape[1]
    index = faiss.IndexFlatL2(dim)
    index.add(matrix)

    # Guardamos índice y metadatos
    OUT_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(OUT_INDEX_PATH))

    with OUT_META_PATH.open("w", encoding="utf-8") as f:
        json.dump(all_metadata, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Índice FAISS guardado en: {OUT_INDEX_PATH}")
    print(f"✅ Metadatos guardados en: {OUT_META_PATH}")
    print("🎯 Ya puedes usar este índice para tu RAG con Ollama + FAISS.")


if __name__ == "__main__":
    main()
