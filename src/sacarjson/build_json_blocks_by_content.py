import json
from pathlib import Path

import pandas as pd

# ==== CONFIGURACIÓN DE RUTAS ====
# Ahora apuntamos directamente a data/csv y guardamos en data/jsonl (no "json")
BASE_DIR = Path("data") / "csv"
OUT_DIR = Path("data") / "jsonl"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# ==== DEFINIMOS LOS BLOQUES POR CONTENIDO ====
# (esto es prácticamente igual que antes, solo revisa que los paths existen)
BLOCKS = {
    # 1) PARTIDOS (todas las temporadas, ya resumidos en un CSV final)
    "ucl_block_partidos": [
        BASE_DIR / "wikipedia" / "ucl_matches_wikipedia.csv",
    ],


    # 3) GOLEADORES / ASISTENCIAS / RÉCORDS DE GOLES
    "ucl_block_goleadores": [
        BASE_DIR / "transfermarkt" / "tfmkt_cl_goalscorers_1992_2025.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_cl_goals_assists_1992_2025.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_topscorers_alltime.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_goals_per_match_alltime.csv",
    ],

    # 4) ESTADÍSTICAS DE JUGADORES
    "ucl_block_jugadores_stats": [
        BASE_DIR / "uefa" / "ucl_players_attacking_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_attempts_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_defending_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_disciplinary_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_distribution_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_goalkeeping_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_goals_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_players_key_stats_1992_2025.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_most_appearances_alltime.csv",
    ],

    # 5) ESTADÍSTICAS DE CLUBES
    "ucl_block_clubes_stats": [
        BASE_DIR / "uefa" / "ucl_clubs_attacking_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_attempts_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_defending_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_disciplinary_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_distribution_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_goalkeeping_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_goals_stats_1992_2025.csv",
        BASE_DIR / "uefa" / "ucl_clubs_key_stats_1992_2025.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_alltime_club_table.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_cl_fairplay_1992_2025.csv",
    ],

    # 6) CONTEXTO GLOBAL DE TEMPORADAS / PARTICIPACIÓN
    "ucl_block_contexto_global": [
        BASE_DIR / "uefa" / "ucl_seasons_overview_1992_2025.csv",
        BASE_DIR / "transfermarkt" / "tfmkt_ucl_historical_participation.csv",
    ],
}


def detect_provider(path: Path) -> str:
    """Devuelve 'uefa', 'transfermarkt' o 'partidos' según la ruta."""
    parent = path.parent.name.lower()
    if "transfermarkt" in parent:
        return "transfermarkt"
    if "uefa" in parent:
        return "uefa"
    if "partidos" in parent:
        return "partidos"
    return parent


def csvs_from_pattern(pattern_path: Path):
    """Dado algo tipo BASE_DIR/'partidos'/'champions_*.csv' devuelve la lista real de ficheros."""
    if "*" in str(pattern_path):
        return sorted(pattern_path.parent.glob(pattern_path.name))
    else:
        return [pattern_path] if pattern_path.exists() else []


# ========= HELPERS PARA GENERAR TEXTO NATURAL =========

def build_text_for_record(block_name: str, csv_path: Path, row: dict) -> str:
    """
    Dado un bloque, un fichero concreto y una fila (row.to_dict()),
    construye UNA frase en lenguaje natural que resuma la info importante.
    Esto es lo que se embeddea en FAISS.
    """
    provider = detect_provider(csv_path)

    # Partidos (ucl_matches_wikipedia_final.csv)
    if block_name == "ucl_block_partidos":
        season = row.get("Season") or row.get("Season_year") or row.get("Season_year")
        stage = row.get("Stage")
        home = row.get("Home_team") or row.get("HomeTeam")
        away = row.get("Away_team") or row.get("AwayTeam")
        score = row.get("Score") or row.get("Result_raw")
        hg = row.get("Home_goals") or row.get("HomeGoals")
        ag = row.get("Away_goals") or row.get("AwayGoals")

        parts = []
        if season:
            parts.append(f"En la temporada {season}")
        if stage:
            parts.append(f"en la fase {stage}")
        if home and away:
            parts.append(f"se disputó un partido entre {home} y {away}")
        if score:
            parts.append(f"con marcador {score}")
        elif hg is not None and ag is not None:
            parts.append(f"que terminó {hg}-{ag}")

        if not parts:
            return "Partido de la UEFA Champions League registrado en los datos históricos."

        return " ".join(parts) + "."

    # Finales (tfmkt_champions_finals_alltime.csv)
    if block_name == "ucl_block_finales":
        season = row.get("Season")
        home = row.get("HomeTeam") or row.get("Home_team")
        away = row.get("AwayTeam") or row.get("Away_team")
        result = row.get("Result_raw") or row.get("Score")
        hg = row.get("HomeGoals") or row.get("Home_goals")
        ag = row.get("AwayGoals") or row.get("Away_goals")

        texto = "Final de la UEFA Champions League"
        if season:
            texto += f" en la temporada {season}"
        if home and away:
            texto += f", disputada entre {home} y {away}"
        if result:
            texto += f", con resultado {result}"
        elif hg is not None and ag is not None:
            texto += f", que terminó {hg}-{ag}"
        texto += "."
        return texto

    # Goleadores / goles+asistencias / top scorers / goles por partido
    if block_name == "ucl_block_goleadores":
        player = row.get("Player")
        club = row.get("Club") or row.get("Club_info") or row.get("Club_info")
        season = row.get("Season")
        goals = row.get("Goals")
        assists = row.get("Assists")
        points = row.get("Points")
        matches = row.get("Matches")
        rank = row.get("Rank")

        # Caso ranking histórico
        if "topscorers" in csv_path.name.lower():
            # Máximos goleadores históricos
            texto = f"{player} aparece en el ranking histórico de goleadores de la Champions League"
            if goals is not None:
                texto += f" con {goals} goles"
            if matches is not None:
                texto += f" en {matches} partidos"
            if rank is not None:
                texto += f", ocupando la posición {int(rank)}"
            texto += "."
            return texto

        # Caso goles por partido
        if "goals_per_match" in csv_path.name.lower():
            gpm = row.get("Goals_per_match")
            texto = f"{player} figura en la lista de mejores promedios de gol por partido en la Champions League"
            if goals is not None and matches is not None:
                texto += f", con {goals} goles en {matches} partidos"
            if gpm is not None:
                texto += f" ({gpm:.2f} goles por encuentro)"
            texto += "."
            return texto

        # Caso goles+asistencias por temporada
        if "goals_assists" in csv_path.name.lower():
            texto = f"En la temporada {season}, {player}"
            if club:
                texto += f" con el club {club}"
            if goals is not None:
                texto += f" marcó {goals} goles"
            if assists is not None:
                texto += f" y repartió {assists} asistencias"
            if points is not None:
                texto += f", sumando {points} goles generados en total"
            if matches is not None:
                texto += f" en {matches} partidos"
            texto += " en la UEFA Champions League."
            return texto

        # Caso goleadores por temporada
        texto = f"En la temporada {season}, {player}"
        if club:
            texto += f" ({club})"
        if goals is not None:
            texto += f" anotó {goals} goles"
        if matches is not None:
            texto += f" en {matches} partidos"
        texto += " en la Champions League."
        return texto

    # Estadísticas de jugadores
    if block_name == "ucl_block_jugadores_stats":
        player = row.get("player_name") or row.get("Player")
        season = row.get("season_year") or row.get("Season")
        club = row.get("team_name_en") or row.get("Club")
        goals = row.get("goals__goals") or row.get("Goals")
        matches = row.get("key__matches_appearance") or row.get("Matches")

        texto = f"En la temporada {season}, {player}"
        if club:
            texto += f" jugó en {club}"
        if matches is not None:
            texto += f" y disputó {matches} partidos"
        if goals is not None:
            texto += f", marcando {goals} goles"
        texto += " en la UEFA Champions League."
        return texto

    # Estadísticas de clubes
    if block_name == "ucl_block_clubes_stats":
        club = row.get("team_name_en") or row.get("Club")
        season = row.get("season_year") or row.get("Season")
        matches = (
            row.get("key__matches_appearance")
            or row.get("Matches")
            or row.get("goals__matches_appearance")
        )
        goals = row.get("goals__goals") or row.get("Goals")
        points = row.get("Points")

        texto = f"En la temporada {season}, el club {club}"
        if matches is not None:
            texto += f" disputó {matches} partidos"
        if goals is not None:
            texto += f" y marcó {goals} goles"
        if points is not None:
            texto += f", sumando {points} puntos en la clasificación histórica"
        texto += " de la UEFA Champions League."
        return texto

    # Contexto global (participación, temporadas, etc.)
    if block_name == "ucl_block_contexto_global":
        season = row.get("Season") or row.get("season_year")
        club = row.get("Club") or row.get("team_name_en")
        appearances = row.get("Appearances") or row.get("matches_appearance")

        parts = []
        if club:
            parts.append(f"El club {club}")
        if season:
            parts.append(f"tiene datos registrados en la temporada {season}")
        if appearances is not None:
            parts.append(f"con {appearances} participaciones o apariciones en la competición")

        if not parts:
            return "Registro de contexto general sobre participación y temporadas en la Champions League."

        return " ".join(parts) + "."

    # Fallback genérico: por si se cuela algo raro
    # Nunca está de más tener un texto aunque sea "feote"
    texto_generico = " | ".join(f"{k}: {v}" for k, v in row.items() if str(v).strip())
    if not texto_generico:
        return "Registro estadístico de la UEFA Champions League."
    return texto_generico


def build_block(block_name: str, patterns):
    out_file = OUT_DIR / f"{block_name}.jsonl"
    print(f"\n🧱 Generando {out_file} ...")
    n_rows_total = 0

    with out_file.open("w", encoding="utf-8") as f_out:
        for pattern in patterns:
            for csv_path in csvs_from_pattern(pattern):
                provider = detect_provider(csv_path)
                print(f"  · Leyendo {csv_path} [{provider}]")

                try:
                    df = pd.read_csv(csv_path, encoding="utf-8")
                except UnicodeDecodeError:
                    df = pd.read_csv(csv_path, encoding="latin-1")

                df = df.fillna("")

                for _, row in df.iterrows():
                    row_dict = row.to_dict()

                    # Texto en lenguaje natural
                    text = build_text_for_record(block_name, csv_path, row_dict)

                    # ID sencillo: block + contador
                    rec_id = f"{block_name}_{n_rows_total + 1}"

                    # Metadatos = row + provider por si lo quieres
                    metadata = dict(row_dict)
                    metadata["provider"] = provider
                    metadata["csv_name"] = csv_path.name

                    record = {
                        "id": rec_id,
                        "block": block_name,
                        "text": text,
                        "metadata": metadata,
                    }

                    f_out.write(json.dumps(record, ensure_ascii=False) + "\n")
                    n_rows_total += 1

    print(f"✅ {block_name}: {n_rows_total} filas embebidas en {out_file}")


def main():
    for block_name, patterns in BLOCKS.items():
        build_block(block_name, patterns)


if __name__ == "__main__":
    main()
