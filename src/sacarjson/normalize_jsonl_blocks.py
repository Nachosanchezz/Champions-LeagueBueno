import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
JSONL_DIR = BASE_DIR / "data" / "jsonl"

# Bloques que queremos normalizar (NO markdown)
BLOCKS = [
    "ucl_block_partidos.jsonl",
    "ucl_block_goleadores.jsonl",
    "ucl_block_jugadores_stats.jsonl",
    "ucl_block_clubes_stats.jsonl",
]

def normalize_file(path: Path):
    print(f"🔧 Normalizando {path.name}")
    out = []

    with path.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue

            rec = json.loads(line)

            # Si ya es formato bueno, lo dejamos
            if "text" in rec and "metadata" in rec:
                out.append(rec)
                continue

            block = rec.get("block", path.stem)
            data = rec.get("data") or {}

            # Construimos texto natural SIMPLE (una frase)
            parts = []
            for k, v in data.items():
                if v not in ("", None):
                    parts.append(f"{k}: {v}")
            text = "; ".join(parts)
            if not text:
                text = f"Registro estadístico del bloque {block}."

            out.append({
                "id": rec.get("id", f"{block}_{i}"),
                "block": block,
                "text": text,
                "metadata": data,
            })

    # Sobrescribimos el archivo
    with path.open("w", encoding="utf-8") as f:
        for rec in out:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"✅ {path.name}: {len(out)} registros normalizados\n")

def main():
    for name in BLOCKS:
        path = JSONL_DIR / name
        if path.exists():
            normalize_file(path)
        else:
            print(f"⚠️ No existe: {name}")

if __name__ == "__main__":
    main()
