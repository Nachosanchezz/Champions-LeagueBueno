import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
JSONL_DIR = BASE_DIR / "data" / "jsonl"

SRC = JSONL_DIR / "finales.jsonl"                 # el de tu amigo
DST = JSONL_DIR / "ucl_block_finales.jsonl"       # el que usará el RAG


def main():
    if not SRC.exists():
        raise FileNotFoundError(f"No existe: {SRC}")

    out = []
    with SRC.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)

            # Intentamos sacar un año/season si existe
            year = raw.get("año") or raw.get("year") or raw.get("season") or raw.get("Season") or ""
            year_str = str(year).strip() if year is not None else ""

            # Construimos un texto MUY recuperable
            ganador = raw.get("equipo_campeon/ganador") or raw.get("winner") or raw.get("Champion") or ""
            perdedor = raw.get("equipo_subcampeon/perdedor") or raw.get("runner_up") or raw.get("RunnerUp") or ""
            resultado = raw.get("resultado_final_champions") or raw.get("result") or raw.get("score") or ""
            resumen = raw.get("resumen_final") or raw.get("summary") or ""

            text_parts = []
            if year_str:
                text_parts.append(f"Final de la UEFA Champions League {year_str}.")
            else:
                text_parts.append("Final de la UEFA Champions League.")

            if ganador and perdedor:
                text_parts.append(f"Enfrentó a {ganador} contra {perdedor}.")
            if resultado:
                text_parts.append(f"Resultado: {resultado}.")
            if resumen:
                text_parts.append(resumen.strip())

            text = " ".join(text_parts).strip()

            out.append({
                "id": f"ucl_final_{year_str}_{i}",
                "block": "ucl_block_finales",
                "text": text,
                "metadata": raw
            })

    with DST.open("w", encoding="utf-8") as f:
        for rec in out:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(f"✅ Convertido: {SRC.name} -> {DST.name} | Registros: {len(out)}")


if __name__ == "__main__":
    main()
