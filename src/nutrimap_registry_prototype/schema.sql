-- One database per project. Created by nutrimap_registry_prototype.db.create(); there are no migrations yet.

CREATE TABLE sources (
    id        INTEGER PRIMARY KEY,
    key       TEXT    NOT NULL UNIQUE,
    name      TEXT    NOT NULL,
    priority  INTEGER NOT NULL UNIQUE,  -- lower wins; unique so resolution never ties
    enabled   INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    licence   TEXT    NOT NULL,
    citation  TEXT    NOT NULL,
    url       TEXT    NOT NULL
);

CREATE TABLE nutrients (
    key        TEXT    PRIMARY KEY,
    name       TEXT    NOT NULL,
    unit       TEXT    NOT NULL,       -- every stored amount is in this unit, per 100 g
    infoods    TEXT    NOT NULL,
    sort_order INTEGER NOT NULL
);

-- A record as one source publishes it. `source_food_id` (BLS code, FDC id) is the stable
-- identity: re-importing a source updates rows in place, so links survive a rebuild.
CREATE TABLE foods (
    id             INTEGER PRIMARY KEY,
    source_id      INTEGER NOT NULL REFERENCES sources(id),
    source_food_id TEXT    NOT NULL,
    name           TEXT    NOT NULL,   -- as the source writes it (German for BLS)
    name_en        TEXT,
    category       TEXT,
    preparation    TEXT CHECK (preparation IN ('raw', 'cooked', 'dried', 'canned', 'frozen')),
    UNIQUE (source_id, source_food_id)
);

-- A missing value has no row. Trace and below-detection results are stored as 0 with their
-- kind, so "measured, essentially none" stays different from "not measured".
CREATE TABLE food_nutrients (
    food_id      INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
    nutrient_key TEXT    NOT NULL REFERENCES nutrients(key),
    amount       REAL    NOT NULL,
    value_kind   TEXT    NOT NULL DEFAULT 'value'
                 CHECK (value_kind IN ('value', 'trace', 'below_detection')),
    data_points  INTEGER,
    origin       TEXT,     -- the source's own label for how it got the value (BLS Datenherkunft)
    PRIMARY KEY (food_id, nutrient_key)
);

-- The things an application means ("Apple, raw"), independent of any source.
CREATE TABLE ingredients (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    preparation TEXT CHECK (preparation IN ('raw', 'cooked', 'dried', 'canned', 'frozen')),
    notes       TEXT
);

-- A record backs at most one ingredient. `origin` says who proposed the link, `state`
-- whether a person has confirmed it. A rejection is not a state: it lives in match_decisions.
CREATE TABLE ingredient_foods (
    ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
    food_id       INTEGER NOT NULL UNIQUE REFERENCES foods(id) ON DELETE CASCADE,
    priority      INTEGER NOT NULL DEFAULT 100,  -- tie-break between links of one source
    origin        TEXT    NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'llm')),
    state         TEXT    NOT NULL DEFAULT 'guess' CHECK (state IN ('guess', 'confirmed')),
    decided_at    TEXT,
    PRIMARY KEY (ingredient_id, food_id)
);

-- "This record is not that ingredient." Keyed by the source's own id rather than foods.id,
-- so a decision outlives a re-import of the source.
CREATE TABLE match_decisions (
    id             INTEGER PRIMARY KEY,
    ingredient_id  INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
    source_key     TEXT    NOT NULL REFERENCES sources(key),
    source_food_id TEXT    NOT NULL,
    decision       TEXT    NOT NULL CHECK (decision IN ('rejected')),
    origin         TEXT,
    decided_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (ingredient_id, source_key, source_food_id)
);

-- The lexicon: one concept, its English and German terms ("pineapple" / "Ananas").
CREATE TABLE food_terms (
    id      INTEGER PRIMARY KEY,
    concept TEXT NOT NULL,
    lang    TEXT NOT NULL CHECK (lang IN ('en', 'de')),
    term    TEXT NOT NULL,
    UNIQUE (concept, lang, term)
);
CREATE INDEX idx_food_terms_term ON food_terms(term);

-- One value per ingredient and nutrient, chosen from all active links. Guesses count: an
-- unconfirmed link still supplies values, which is what makes it worth reviewing.
-- Order: a below-detection result loses to any real number; then source priority; then
-- link priority; then the better-supported value; then the older record as a stable tie.
-- :never_truly_zero: is replaced by db.create() with nutrients.NEVER_TRULY_ZERO.
CREATE VIEW v_ingredient_nutrients AS
SELECT ingredient_id, nutrient_key, amount, value_kind, food_id, source_id, contenders
FROM (
    SELECT l.ingredient_id,
           n.nutrient_key,
           n.amount,
           n.value_kind,
           n.food_id,
           f.source_id,
           count(*) OVER (PARTITION BY l.ingredient_id, n.nutrient_key) AS contenders,
           row_number() OVER (
               PARTITION BY l.ingredient_id, n.nutrient_key
               ORDER BY
                   CASE WHEN n.value_kind <> 'value' THEN 1
                        WHEN n.amount = 0 AND n.nutrient_key IN (:never_truly_zero:) THEN 1
                        ELSE 0 END,
                   s.priority,
                   l.priority,
                   coalesce(n.data_points, -1) DESC,
                   n.food_id
           ) AS rn
    FROM ingredient_foods l
    JOIN foods f          ON f.id = l.food_id
    JOIN sources s        ON s.id = f.source_id AND s.enabled = 1
    JOIN food_nutrients n ON n.food_id = l.food_id
)
WHERE rn = 1;
