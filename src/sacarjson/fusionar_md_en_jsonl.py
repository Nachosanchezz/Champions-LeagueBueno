"""
fusionar_md_en_jsonl.py

Script para:
1) Leer tus ficheros .md de contexto (capítulos).
2) Trocearlos en chunks de texto (para RAG).
3) Insertar esos chunks como nuevos documentos dentro del JSONL del bloque correspondiente,
   generando archivos nuevos con sufijo _with_context.jsonl.

NO modifica los JSONL originales, solo crea otros nuevos.
"""

import os
import json
from pathlib import Path

# ========= RUTAS BASE (ADÁPTALAS A TU PROYECTO) =========

# Carpeta donde tienes los JSONL que ya generaste
JSONL_DIR = Path("../data/jsonl")          # cámbialo si los tienes en otro sitio
# Carpeta donde tienes los capítulos .md
MD_DIR = Path("../data/md")                # cámbialo si tus .md están en otra ruta

# ========= MAPEOS: QUÉ .MD VA A QUÉ BLOQUE =========
# Aquí indicas en qué bloque JSONL quieres meter cada capítulo.
# Clave = nombre de fichero .md
# Valor = nombre del bloque (el mismo que aparece en tu jsonl en la clave "block"
#         y en el nombre de archivo ucl_block_*.jsonl)

MD_TO_BLOCK = {
    # Contexto general / histórico: si quieres puedes crear un bloque específico
    # o meterlo, por ejemplo, en el de partidos o finales.
    "ucl_cap1_introduccion.md":      "ucl_block_finales",          # o "ucl_block_partidos" o un bloque nuevo
    "ucl_cap2_evolucionhistorica.md": "ucl_block_finales",
    "ucl_cap3_sistemasdecompeticion.md": "ucl_block_partidos",
    "ucl_cap4_finales.md":   "ucl_block_finales",
    "ucl_cap5_partidosiconicos.md": "ucl_block_partidos",
    "ucl_cap6_jugadoreslegendarios.md": "ucl_block_jugadores_stats",
    "ucl_cap7_clubesydinastias.md": "ucl_block_clubes_stats",
    "ucl_cap8_entrenadorestacticas.md": "ucl_block_clubes_stats",

    # EJEMPLOS para cuando tengas el resto:
    # "ucl_cap4_finales_completas.md":      "ucl_block_finales",
    # "ucl_cap5_partidos_iconicos.md":      "ucl_block_partidos",
    # "ucl_cap6_jugadores_leyendas.md":     "ucl_block_jugadores_stats",
    # "ucl_cap7_clubes_dinastias.md":       "ucl_block_clubes_stats",
    # "ucl_cap8_entrenadores_tacticas.md":  "ucl_block_clubes_stats",
    # "ucl_cap9_polemicas_incidentes.md":   "ucl_block_partidos",
    # "ucl_cap10_estadisticas_generales.md":"ucl_block_clubes_stats",
    # "ucl_cap11_diccionario.md":           "ucl_block_finales",
    # "ucl_cap12_anexo_tecnico.md":         "ucl_block_finales",
}

# ========= CONFIGURACIÓN DE TROCEO (CHUNKING) =========

CHUNK_SIZE = 1200    # caracteres aprox. por chunk
CHUNK_OVERLAP = 200  # solapamiento entre chunks (para no cortar ideas por la mitad)


def chunk_markdown(text: str, max_chars: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    """
    Divide un texto largo en fragmentos (chunks) de tamaño máximo max_chars,
    con un solapamiento de 'overlap' caracteres entre chunk y chunk.
    Separa inicialmente por párrafos para que no corte frases a lo loco.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks = []
    current = ""

    for p in paragraphs:
        # +2 por los dos saltos de línea "\n\n" que añadimos entre párrafos
        if len(current) + len(p) + 2 <= max_chars:
            if current:
                current += "\n\n" + p
            else:
                current = p
        else:
            # guardamos el chunk actual
            if current:
                chunks.append(current.strip())

            # empezamos uno nuevo, con solapamiento si queremos
            if overlap > 0 and chunks:
                tail = chunks[-1][-overlap:]
                current = tail + "\n\n" + p
            else:
                current = p

    if current:
        chunks.append(current.strip())

    return chunks


def load_jsonl(path: Path):
    """Carga todas las líneas de un JSONL como lista de diccionarios."""
    data = []
    if not path.exists():
        return data
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            data.append(json.loads(line))
    return data


def save_jsonl(path: Path, records):
    """Guarda una lista de diccionarios en JSONL."""
    with path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def infer_chapter_title(md_text: str) -> str:
    """
    Intenta sacar el título del capítulo de la primera línea que empiece por '#'.
    Si no encuentra, devuelve 'Contexto Champions'.
    """
    for line in md_text.splitlines():
        l = line.strip()
        if l.startswith("#"):
            return l.lstrip("#").strip()
    return "Contexto UEFA Champions League"


def main():
    # 1) Leemos todos los md que tenemos definidos en el mapeo
    md_files = []
    for md_name in MD_TO_BLOCK.keys():
        md_path = MD_DIR / md_name
        if md_path.exists():
            md_files.append(md_path)
        else:
            print(f"⚠️ Aviso: {md_path} no existe, lo salto.")

    if not md_files:
        print("No se ha encontrado ningún .md del mapeo. Revisa MD_DIR y MD_TO_BLOCK.")
        return

    # 2) Agrupamos por bloque destino
    block_to_md = {}
    for md_path in md_files:
        block_name = MD_TO_BLOCK[md_path.name]
        block_to_md.setdefault(block_name, []).append(md_path)

    # 3) Para cada bloque, cargamos el JSONL original,
    #    generamos los documentos de contexto y guardamos un *_with_context.jsonl
    for block_name, md_paths in block_to_md.items():
        jsonl_name = f"{block_name}.jsonl"
        jsonl_path = JSONL_DIR / jsonl_name

        if not jsonl_path.exists():
            print(f"⚠️ Aviso: {jsonl_path} no existe. No puedo fusionar contexto para este bloque.")
            continue

        print(f"\n🧩 Procesando bloque: {block_name}")
        print(f"   JSONL original: {jsonl_path}")
        print(f"   Capítulos .md asociados: {[p.name for p in md_paths]}")

        # 3.1) Cargar registros originales
        original_records = load_jsonl(jsonl_path)
        print(f"   → {len(original_records)} registros originales cargados.")

        # 3.2) Generar nuevos registros de contexto
        context_records = []

        for md_path in md_paths:
            text = md_path.read_text(encoding="utf-8")
            title = infer_chapter_title(text)
            chunks = chunk_markdown(text)

            print(f"   · {md_path.name}: {len(chunks)} chunks")

            for i, chunk in enumerate(chunks, start=1):
                rec = {
                    "block": block_name,
                    "source_file": str(md_path),
                    "type": "context_markdown",
                    "chapter_title": title,
                    "chunk_id": f"{md_path.stem}_chunk_{i:03d}",
                    "text": chunk,
                }
                context_records.append(rec)

        print(f"   → {len(context_records)} nuevos registros de contexto generados.")

        # 3.3) Fusionar y guardar en un nuevo JSONL
        merged_records = original_records + context_records
        out_path = JSONL_DIR / f"{block_name}_with_context.jsonl"
        save_jsonl(out_path, merged_records)

        print(f"   ✅ Guardado: {out_path} ({len(merged_records)} registros en total)")

    print("\n🎯 Proceso terminado. Ya tienes JSONL por bloque con datos + contexto.")


if __name__ == "__main__":
    main()
