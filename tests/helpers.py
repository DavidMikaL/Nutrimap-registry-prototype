"""Small writers for test data, straight into the tables."""


def food(conn, source_key, source_food_id, name, name_en=None, category=None,
         preparation=None, **amounts):
    source_id = conn.execute("SELECT id FROM sources WHERE key = ?", (source_key,)).fetchone()[0]
    food_id = conn.execute(
        "INSERT INTO foods (name, name_en, category, preparation, source_id, source_food_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (name, name_en, category, preparation, source_id, source_food_id),
    ).lastrowid
    conn.executemany(
        "INSERT INTO food_nutrients (food_id, nutrient_key, amount) VALUES (?, ?, ?)",
        [(food_id, key, amount) for key, amount in amounts.items()],
    )
    return food_id


def ingredient(conn, name, preparation=None):
    return conn.execute("INSERT INTO ingredients (name, preparation) VALUES (?, ?)",
                        (name, preparation)).lastrowid


def link(conn, ingredient_id, food_id, origin="llm", state="guess", priority=100):
    conn.execute(
        "INSERT INTO ingredient_foods (ingredient_id, food_id, priority, origin, state) "
        "VALUES (?, ?, ?, ?, ?)", (ingredient_id, food_id, priority, origin, state))
