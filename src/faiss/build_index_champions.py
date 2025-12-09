import json
from pathlib import Path

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer


# ==========================
# RUTAS Y CONFIG
# ==========================

BASE_DIR = Path(__file__).resolve().parents[2]  # .../src/faiss -> raíz proyecto

JSONL_DIR = BASE_DIR / "data" / "jsonl"
INDEX_DIR = BASE_DIR / "index"
INDEX_DIR.mkdir(parents=True, exist_ok=True)

# Tus archivos JSONL ya generados
JSONL_FILES = [
    "ucl_block_partidos.jsonl",
    "ucl_block_finales.jsonl",
    "ucl_block_goleadores.jsonl",
    "ucl_block_jugadores_stats.jsonl",
    "ucl_block_clubes_stats.jsonl",
    "ucl_block_contexto_general.jsonl",
]

EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

INDEX_PATH = INDEX_DIR / "faiss_index_champions.bin"
META_PATH = INDEX_DIR / "metadatos_champions.json"


# ==========================
# HELPERS
# ==========================

def load_records_from_jsonl(path: Path):
    """Carga todos los registros de un JSONL en una lista."""
    docs = []
    if not path.exists():
        print(f"[WARN] No se encontró: {path}")
        return docs

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                docs.append(obj)
            except json.JSONDecodeError as e:
                print(f"[WARN] Línea no válida en {path.name}: {e}")
    print(f"[INFO] Cargados {len(docs)} registros desde {path.name}")
    return docs


def record_to_text(rec: dict) -> str:
    """
    Convierte un registro (de tus JSONL de Champions) a texto plano
    para el embedding.
    """
    # Caso contexto markdown
    if rec.get("type") == "context_markdown":
        title = rec.get("chapter_title", "Contexto Champions")
        chunk = rec.get("text", "")
        return f"{title}\n\n{chunk}"

    # Caso filas de CSV -> rec["data"] y rec["block"]
    data = rec.get("data", {})
    block = rec.get("block", "")

    partes = [f"[BLOQUE: {block}]"]

    for k in (
        "Season", "season", "stage", "home_team", "away_team",
        "Player", "Club", "Opponent", "Match", "Round", "Result"
    ):
        if k in data and str(data[k]).strip():
            partes.append(f"{k}: {data[k]}")

    if len(partes) == 1:
        extra = " | ".join(f"{k}={v}" for k, v in data.items() if str(v).strip())
        partes.append(extra)

    return "\n".join(partes)


# ==========================
# MAIN
# ==========================

def main():
    print("[INFO] Construyendo índice FAISS para Champions League...")

    # 1) Cargar todos los registros
    all_docs = []
    for name in JSONL_FILES:
        path = JSONL_DIR / name
        docs = load_records_from_jsonl(path)
        all_docs.extend(docs)

    print(f"[INFO] Total de registros cargados: {len(all_docs)}")

    if not all_docs:
        print("[ERROR] No se ha cargado ningún registro. Revisa data/jsonl.")
        return

    # 2) Convertir a textos + metadatos
    textos = []
    metadatos = []

    for rec in all_docs:
        txt = record_to_text(rec)
        if not txt.strip():
            continue

        textos.append(txt)
        meta = {
            "block": rec.get("block"),
            "source_file": rec.get("source_file"),
            "type": rec.get("type", "csv_row"),
            "data": rec.get("data", {}),
            "chapter_title": rec.get("chapter_title", None),
            "chunk_id": rec.get("chunk_id", None),
            "texto": txt,  # guardamos el texto usado para embed
        }
        metadatos.append(meta)

    print(f"[INFO] Total de textos para embedding: {len(textos)}")
    if not textos:
        print("[ERROR] No hay textos válidos para embed.")
        return

    # 3) Cargar modelo de embeddings
    print(f"[INFO] Cargando modelo de embeddings: {EMBEDDING_MODEL_NAME}")
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)

    # 4) Calcular embeddings
    print("[INFO] Calculando embeddings (puede tardar)...")
    embeddings = model.encode(textos, batch_size=32, show_progress_bar=True)
    embeddings = np.array(embeddings).astype("float32")

    # 5) Crear índice FAISS
    dim = embeddings.shape[1]
    index = faiss.IndexFlatL2(dim)
    index.add(embeddings)
    print(f"[INFO] Índice FAISS creado con {index.ntotal} vectores.")

    # 6) Guardar índice y metadatos
    faiss.write_index(index, str(INDEX_PATH))
    with META_PATH.open("w", encoding="utf-8") as f:
        json.dump(metadatos, f, ensure_ascii=False)

    print(f"[DONE] Índice guardado en: {INDEX_PATH}")
    print(f"[DONE] Metadatos guardados en: {META_PATH}")


if __name__ == "__main__":
    main()
