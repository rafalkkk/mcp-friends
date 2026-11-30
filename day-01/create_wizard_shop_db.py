"""Creates an SQLite database for a wizard shop selling magical accessories."""
import random
import sqlite3
from datetime import datetime, timedelta

DB_NAME = "wizard_shop.db"
random.seed(42)

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE clients (
    client_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name  TEXT NOT NULL,
    last_name   TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    guild       TEXT,
    city        TEXT,
    registered_at TEXT NOT NULL
);

CREATE TABLE vendors (
    vendor_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL UNIQUE,
    country      TEXT,
    contact_email TEXT
);

CREATE TABLE product_categories (
    category_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE products (
    product_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    sku         TEXT NOT NULL UNIQUE,
    category_id INTEGER NOT NULL REFERENCES product_categories(category_id),
    vendor_id   INTEGER NOT NULL REFERENCES vendors(vendor_id),
    price       REAL NOT NULL CHECK (price >= 0),
    stock       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE product_descriptions (
    description_id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id     INTEGER NOT NULL UNIQUE REFERENCES products(product_id),
    short_description TEXT NOT NULL,
    long_description  TEXT
);

CREATE TABLE orders (
    order_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id  INTEGER NOT NULL REFERENCES clients(client_id),
    order_date TEXT NOT NULL,
    status     TEXT NOT NULL
);

CREATE TABLE order_lines (
    order_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL REFERENCES orders(order_id),
    product_id  INTEGER NOT NULL REFERENCES products(product_id),
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    unit_price  REAL NOT NULL
);
"""

FIRST = ["Alaric", "Brenna", "Cedric", "Dara", "Elowen", "Faolan", "Gwendolyn",
         "Hamish", "Isolde", "Jasper", "Kaelen", "Lyra", "Merlin", "Nimue",
         "Orin", "Pelagia", "Quill", "Rowan", "Sybil", "Thorne"]
LAST = ["Ashgrove", "Blackthorn", "Cinderfell", "Dragonbane", "Evermoor",
        "Frostwhisper", "Grimshaw", "Hollowell", "Ironquill", "Moonshadow",
        "Nightingale", "Oakenstaff", "Ravenscroft", "Stormcaller"]
GUILDS = ["Order of the Silver Moon", "Circle of Embers", "Arcane Scholars",
          "Hedge Wizards Union", "Tower of Whispers", None]
CITIES = ["Eldoria", "Mistvale", "Dunmere", "Silverpeak", "Gloomhaven", "Starfall"]

VENDORS = [
    ("Arcane Artisans Ltd.", "Albion", "sales@arcaneartisans.example"),
    ("Dwarven Forge & Rune", "Khazmoor", "orders@dwarvenforge.example"),
    ("Elven Moonworks", "Sylvaria", "contact@elvenmoon.example"),
    ("Hex & Co.", "Gloomhaven", "hello@hexandco.example"),
    ("Starlight Imports", "Zephyria", "trade@starlight.example"),
]

CATEGORIES = [
    ("Wands", "Wands crafted from rare woods with magical cores."),
    ("Staves", "Powerful staves for advanced spellcasting."),
    ("Potions", "Brewed elixirs and tonics."),
    ("Amulets & Rings", "Enchanted jewelry granting protection and power."),
    ("Robes & Hats", "Wizarding attire with magical properties."),
]

# Per category: base item names and adjectives to combine into 20 unique products.
ITEMS = {
    "Wands": ["Oak Wand", "Willow Wand", "Yew Wand", "Holly Wand", "Ebony Wand"],
    "Staves": ["Crystal Staff", "Gnarled Staff", "Runic Staff", "Pilgrim Staff", "Storm Staff"],
    "Potions": ["Healing Potion", "Invisibility Draught", "Mana Elixir", "Luck Philter", "Night Vision Tonic"],
    "Amulets & Rings": ["Protection Amulet", "Ring of Focus", "Dragon Tooth Pendant", "Ring of Wards", "Moonstone Amulet"],
    "Robes & Hats": ["Wizard Hat", "Starry Robe", "Cloak of Shadows", "Apprentice Robe", "Archmage Mantle"],
}
ADJ = ["Lesser", "Greater", "Ancient", "Enchanted"]
PRICE_RANGE = {"Wands": (40, 200), "Staves": (120, 600), "Potions": (5, 80),
               "Amulets & Rings": (30, 400), "Robes & Hats": (25, 300)}

LONG_TEXT = (
    "{name} is a masterwork of the {cat} trade. Each piece is individually "
    "attuned under a waxing moon and tested by a certified spellwright before "
    "leaving the workshop. Its enchantment draws on ley-line energy, which "
    "makes it reliable in storms, dungeons and crowded guild halls alike. "
    "Care instructions: keep away from open dragonfire, recharge at moonlight "
    "once per lunar cycle, and never use it while reciting forbidden "
    "incantations. Includes a one-year guarantee against spontaneous "
    "unenchantment."
)


def main():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.executescript(SCHEMA)

    # Clients (36)
    now = datetime(2025, 1, 1)
    clients = []
    for i in range(36):
        f, l = FIRST[i % len(FIRST)], LAST[(i * 3) % len(LAST)]
        clients.append((f, l, f"{f}.{l}{i}@wizmail.example".lower(),
                        random.choice(GUILDS), random.choice(CITIES),
                        (now - timedelta(days=random.randint(30, 900))).date().isoformat()))
    cur.executemany("INSERT INTO clients (first_name, last_name, email, guild, city, registered_at) VALUES (?,?,?,?,?,?)", clients)

    cur.executemany("INSERT INTO vendors (name, country, contact_email) VALUES (?,?,?)", VENDORS)
    cur.executemany("INSERT INTO product_categories (name, description) VALUES (?,?)", CATEGORIES)

    # Products (5 categories x 5 items x 4 adjectives = 100)
    products = []
    n = 0
    for cat_id, (cat, _) in enumerate(CATEGORIES, start=1):
        lo, hi = PRICE_RANGE[cat]
        for base in ITEMS[cat]:
            for adj in ADJ:
                n += 1
                products.append((f"{adj} {base}", f"WIZ-{n:04d}", cat_id,
                                 random.randint(1, len(VENDORS)),
                                 round(random.uniform(lo, hi), 2),
                                 random.randint(0, 50)))
    cur.executemany("INSERT INTO products (name, sku, category_id, vendor_id, price, stock) VALUES (?,?,?,?,?,?)", products)

    # Descriptions: every product gets a short one; 25 get a long one
    long_ids = set(random.sample(range(1, len(products) + 1), 25))
    descs = []
    for pid, p in enumerate(products, start=1):
        cat = CATEGORIES[p[2] - 1][0]
        short = f"{p[0]} - a fine item from our {cat} collection."
        long_ = LONG_TEXT.format(name=p[0], cat=cat.lower()) if pid in long_ids else None
        descs.append((pid, short, long_))
    cur.executemany("INSERT INTO product_descriptions (product_id, short_description, long_description) VALUES (?,?,?)", descs)

    # Orders (50) and order lines (exactly 120, each order has at least 1)
    statuses = ["pending", "shipped", "delivered", "cancelled"]
    for _ in range(50):
        cur.execute("INSERT INTO orders (client_id, order_date, status) VALUES (?,?,?)",
                    (random.randint(1, len(clients)),
                     (datetime(2025, 1, 1) + timedelta(days=random.randint(0, 700))).date().isoformat(),
                     random.choice(statuses)))
    line_orders = list(range(1, 51)) + [random.randint(1, 50) for _ in range(70)]
    lines = []
    for oid in line_orders:
        pid = random.randint(1, len(products))
        lines.append((oid, pid, random.randint(1, 5), products[pid - 1][4]))
    lines.sort()
    cur.executemany("INSERT INTO order_lines (order_id, product_id, quantity, unit_price) VALUES (?,?,?,?)", lines)

    conn.commit()
    conn.close()
    print(f"Database '{DB_NAME}' created.")


if __name__ == "__main__":
    main()
