"""
build_md_context_block.py

Script para:

1) Leer TODOS tus capítulos .md (ucl_cap1_..., ucl_cap2_..., etc.) en data/md
2) Trocearlos en chunks de texto (para RAG)
3) Generar un único JSONL: data/jsonl/ucl_block_contexto_general.jsonl

Cada línea del JSONL tendrá algo así:

{
  "block": "ucl_block_contexto_general",
  "source_file": "data/md/ucl_cap3_sistemasdecompeticion.md",
  "type": "context_markdown",
  "chapter_num": 3,
  "chapter_title": "📖 CAPÍTULO 3 — Formatos y sistemas de competición",
  "chunk_id": "ucl_cap3_sistemasdecompeticion_chunk_001",
  "text": "... texto del chunk ..."
}
"""

import json
from pathlib import Path

# ========= RUTAS BASE (ADÁPTALAS SI HACE FALTA) =========

BASE_DIR = Path("data")
MD_DIR = BASE_DIR / "md"        # aquí deben estar tus ucl_capX_....md
OUT_DIR = BASE_DIR / "jsonl"    # aquí guardaremos el JSONL
OUT_DIR.mkdir(parents=True, exist_ok=True)

OUT_JSONL = OUT_DIR / "ucl_block_contexto_general.jsonl"

# ========= CONFIGURACIÓN DE TROCEO (CHUNKING) =========

CHUNK_SIZE = 1200    # caracteres aprox. por chunk
CHUNK_OVERLAP = 200  # solapamiento entre chunks


def chunk_markdown(text: str, max_chars: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    """
    Divide un texto largo en fragmentos (chunks) de tamaño máximo max_chars,
    con un solapamiento de 'overlap' caracteres entre chunk y chunk.

    Estrategia:
    - Primero separamos por párrafos (doble salto de línea).
    - Vamos añadiendo párrafos al chunk actual hasta que se pase de max_chars.
    - Cuando toca cortar, guardamos el chunk y empezamos uno nuevo,
      copiando 'overlap' caracteres finales del anterior para no cortar ideas.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = ""

    for p in paragraphs:
        # +2 por los "\n\n" que añadimos entre párrafos
        if len(current) + len(p) + 2 <= max_chars:
            if current:
                current += "\n\n" + p
            else:
                current = p
        else:
            # guardamos el chunk actual
            if current:
                chunks.append(current.strip())

            # empezamos uno nuevo, con solapamiento si procede
            if overlap > 0 and chunks:
                tail = chunks[-1][-overlap:]
                current = tail + "\n\n" + p
            else:
                current = p

    if current:
        chunks.append(current.strip())

    return chunks


def infer_chapter_title(md_text: str) -> str:
    """
    Devuelve la primera línea que empiece por '#'
    (título principal del capítulo). Si no hay, devuelve uno genérico.
    """
    for line in md_text.splitlines():
        l = line.strip()
        if l.startswith("#"):
            return l.lstrip("#").strip()
    return "Contexto UEFA Champions League"


def infer_chapter_number(md_path: Path) -> int | None:
    """
    Intenta deducir el número de capítulo a partir del nombre del fichero.
    Ejemplos:
      ucl_cap1_introduccion.md      -> 1
      ucl_cap2_evolucionhistorica.md -> 2
      ucl_cap10_estadisticas.md      -> 10
    Si no encuentra, devuelve None.
    """
    name = md_path.stem  # sin extensión
    # buscamos un patrón "capX"
    # name puede ser algo como "ucl_cap3_sistemasdecompeticion"
    parts = name.split("_")
    for part in parts:
        if part.startswith("cap"):
            num_str = part.replace("cap", "")
            if num_str.isdigit():
                return int(num_str)
    return None


def main():
    # 1) Listar TODOS los .md que empiecen por "ucl_cap"
    md_files = sorted(MD_DIR.glob("ucl_cap*.md"))

    if not md_files:
        print(f"❌ No se han encontrado .md tipo 'ucl_cap*.md' en {MD_DIR}")
        return

    print("📚 Capítulos .md detectados:")
    for p in md_files:
        print(f"   - {p.name}")

    # 2) Para cada .md, leer, trocear a chunks y crear registros JSONL
    all_records = []

    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8")
        title = infer_chapter_title(text)
        chapter_num = infer_chapter_number(md_path)
        chunks = chunk_markdown(text)

        print(f"\n🧩 Procesando {md_path.name}")
        print(f"   → Título: {title}")
        print(f"   → Capítulo nº: {chapter_num}")
        print(f"   → {len(chunks)} chunks generados")

        for i, chunk in enumerate(chunks, start=1):
            rec = {
                "block": "ucl_block_contexto_general",
                "source_file": str(md_path),
                "type": "context_markdown",
                "chapter_num": chapter_num,
                "chapter_title": title,
                "chunk_id": f"{md_path.stem}_chunk_{i:03d}",
                "text": chunk,
            }
            all_records.append(rec)

    # 3) Guardar TODO en un único JSONL
    print(f"\n💾 Guardando {len(all_records)} registros en {OUT_JSONL} ...")
    with OUT_JSONL.open("w", encoding="utf-8") as f:
        for rec in all_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print("✅ Listo. Ya tienes ucl_block_contexto_general.jsonl con todos tus capítulos embebibles.")


if __name__ == "__main__":
    main()
