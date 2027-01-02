"""Seed data/kirana.db with demo products, suppliers, customers and purchase history.

Usage: uv run python scripts/seed.py          (fails if DB already has data)
       uv run python scripts/reset_demo.py    (drop everything and reseed)
"""
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common.db import db_path, drop_all, get_conn, init_schema  # noqa: E402

SUPPLIERS = [
    # id, name, phone, categories, the name people use in Devanagari
    (1, "Gupta Distributors", "+91 98110 23456", "noodles,biscuit,snacks,tea,soap", "गुप्ता"),
    (2, "Sharma Dairy", "+91 98730 45678", "milk,eggs,bread", "शर्मा"),
    (3, "Jain Traders", "+91 99580 67890", "rice,atta,dal,oil,sugar", "जैन"),
]

MILK = "doodh,dudh,milk"
# name, brand, category, unit, price, stock, reorder_level, reorder_qty, supplier_id, aliases
PRODUCTS = [
    # noodles
    ("Maggi 2-Minute Noodles 70g", "Nestle", "noodles", "packet", 14, 5, 5, 48, 1, "maggi,maggie,meggi,megi,magi,maggy,maggi masala,masala maggi,noodles"),
    ("Yippee Magic Masala Noodles 70g", "Sunfeast", "noodles", "packet", 15, 30, 10, 48, 1, "yippee,yipee,noodles"),
    ("Top Ramen Curry Noodles 70g", "Nissin", "noodles", "packet", 15, 12, 6, 24, 1, "top ramen,ramen,noodles"),
    # milk
    ("Amul Taaza Milk 500ml", "Amul", "milk", "pouch", 27, 0, 10, 40, 2, f"amul,taaza,{MILK}"),
    ("Mother Dairy Toned Milk 500ml", "Mother Dairy", "milk", "pouch", 27, 20, 10, 40, 2, f"mother dairy,{MILK}"),
    ("Nandini Toned Milk 500ml", "Nandini", "milk", "pouch", 24, 8, 6, 30, 2, f"nandini,{MILK}"),
    # biscuit
    ("Parle-G Biscuits 80g", "Parle", "biscuit", "packet", 10, 40, 15, 60, 1, "parle g,parle-g,parleg,parle ji,biscuit,biskut"),
    ("Britannia Good Day Cashew 75g", "Britannia", "biscuit", "packet", 30, 18, 8, 36, 1, "good day,goodday,cashew biscuit,biscuit,biskut"),
    ("Britannia Marie Gold 250g", "Britannia", "biscuit", "packet", 40, 15, 6, 24, 1, "marie,marie gold,meri gold,biscuit,biskut"),
    ("Britannia Bourbon 150g", "Britannia", "biscuit", "packet", 35, 12, 6, 24, 1, "bourbon,chocolate biscuit,biscuit,biskut"),
    # rice
    ("India Gate Basmati Rice 1kg", "India Gate", "rice", "packet", 150, 10, 4, 10, 3, "chawal,chaawal,basmati,rice"),
    ("Sona Masoori Rice 5kg", "Daawat", "rice", "bag", 350, 6, 3, 8, 3, "chawal,sona masoori,rice"),
    # atta
    ("Aashirvaad Whole Wheat Atta 5kg", "Aashirvaad", "atta", "bag", 260, 8, 4, 10, 3, "aata,atta,gehu,aashirvaad"),
    ("Pillsbury Chakki Fresh Atta 5kg", "Pillsbury", "atta", "bag", 245, 4, 5, 10, 3, "aata,atta,pillsbury"),
    # dal
    ("Toor Dal 1kg", "Tata Sampann", "dal", "packet", 160, 12, 5, 20, 3, "toor,arhar,tuvar,dal,daal"),
    ("Moong Dal 1kg", "Tata Sampann", "dal", "packet", 140, 9, 5, 20, 3, "moong,mung,dal,daal"),
    ("Chana Dal 1kg", "Tata Sampann", "dal", "packet", 110, 7, 5, 20, 3, "chana,chana dal,dal,daal"),
    # oil
    ("Fortune Sunflower Oil 1L", "Fortune", "oil", "pouch", 155, 10, 5, 20, 3, "tel,sunflower,refined,oil"),
    ("Saffola Gold Oil 1L", "Saffola", "oil", "bottle", 195, 6, 4, 12, 3, "tel,saffola,oil"),
    ("Dhara Kachi Ghani Mustard Oil 1L", "Dhara", "oil", "bottle", 175, 5, 4, 12, 3, "sarson,sarson ka tel,mustard,tel,oil"),
    # tea
    ("Tata Tea Premium 250g", "Tata", "tea", "packet", 140, 10, 5, 20, 1, "chai patti,chai,patti,tea"),
    ("Red Label Tea 250g", "Brooke Bond", "tea", "packet", 145, 7, 5, 20, 1, "chai patti,red label,chai,tea"),
    # sugar
    ("Sugar Loose 1kg", "Local", "sugar", "kg", 45, 25, 10, 50, 3, "cheeni,chini,shakkar,sugar"),
    ("Madhur Refined Sugar 1kg", "Madhur", "sugar", "packet", 55, 10, 5, 20, 3, "cheeni,shakkar,madhur,sugar"),
    # soap
    ("Lux Soap 100g", "Lux", "soap", "bar", 38, 20, 8, 36, 1, "sabun,saabun,lux,soap"),
    ("Dettol Original Soap 125g", "Dettol", "soap", "bar", 55, 14, 6, 24, 1, "sabun,dettol,soap"),
    ("Lifebuoy Soap 100g", "Lifebuoy", "soap", "bar", 32, 18, 8, 36, 1, "sabun,lifebuoy,soap"),
    # snacks
    ("Lay's Magic Masala 52g", "Lay's", "snacks", "packet", 20, 25, 10, 48, 1, "lays,chips,namkeen,snacks"),
    ("Kurkure Masala Munch 75g", "Kurkure", "snacks", "packet", 20, 22, 10, 48, 1, "kurkure,namkeen,snacks"),
    ("Haldiram's Aloo Bhujia 200g", "Haldiram's", "snacks", "packet", 55, 9, 5, 20, 1, "bhujia,namkeen,haldiram,snacks"),
    # eggs
    ("Farm Eggs (6 pcs)", "Local", "eggs", "pack", 48, 15, 6, 30, 2, "anda,ande,egg,eggs"),
    ("Farm Eggs Tray (30 pcs)", "Local", "eggs", "tray", 210, 3, 3, 10, 2, "anda tray,ande,egg tray,eggs"),
    # bread
    ("Modern White Bread 400g", "Modern", "bread", "loaf", 40, 6, 4, 20, 2, "bread,double roti,pav"),
    ("Harvest Gold Brown Bread 400g", "Harvest Gold", "bread", "loaf", 50, 4, 3, 15, 2, "brown bread,atta bread,bread,double roti"),
]

# For every product: (Devanagari aliases, how the agent says it in Hindi, what people call it, for a short list on the screen). Keys = names in PRODUCTS.
HINDI = {
    "Maggi 2-Minute Noodles 70g": ("मैगी,मेगी,मग्गी,मैग्गी,मैगी मसाला,मसाला मैगी,नूडल्स,नूडल", "मैगी", "Maggi"),
    "Yippee Magic Masala Noodles 70g": ("यिप्पी,यिपी,नूडल्स,नूडल", "यिप्पी नूडल्स", "Yippee"),
    "Top Ramen Curry Noodles 70g": ("टॉप रेमन,टॉप रामेन,रेमन,नूडल्स,नूडल", "टॉप रेमन", "Top Ramen"),
    "Amul Taaza Milk 500ml": ("अमूल,अमुल,अमूल दूध,अमूल ताज़ा,दूध,मिल्क", "अमूल दूध", "Amul"),
    "Mother Dairy Toned Milk 500ml": ("मदर डेयरी,मदर डेरी,दूध,मिल्क", "मदर डेयरी दूध", "Mother Dairy"),
    "Nandini Toned Milk 500ml": ("नंदिनी,दूध,मिल्क", "नंदिनी दूध", "Nandini"),
    "Parle-G Biscuits 80g": ("पारले जी,पार्ले जी,पारलेजी,बिस्किट,बिस्कुट", "पारले जी", "Parle-G"),
    "Britannia Good Day Cashew 75g": ("गुड डे,गुडडे,ब्रिटानिया,काजू बिस्किट,बिस्किट,बिस्कुट", "गुड डे", "Good Day"),
    "Britannia Marie Gold 250g": ("मैरी गोल्ड,मारी गोल्ड,मैरी,मारी,ब्रिटानिया,बिस्किट,बिस्कुट", "मैरी गोल्ड", "Marie Gold"),
    "Britannia Bourbon 150g": ("बॉर्बन,बोरबन,ब्रिटानिया,चॉकलेट बिस्किट,बिस्किट,बिस्कुट", "बॉर्बन", "Bourbon"),
    "India Gate Basmati Rice 1kg": ("इंडिया गेट,बासमती,चावल,राइस", "बासमती चावल", "India Gate Basmati"),
    "Sona Masoori Rice 5kg": ("सोना मसूरी,चावल,राइस", "सोना मसूरी चावल", "Sona Masoori"),
    "Aashirvaad Whole Wheat Atta 5kg": ("आशीर्वाद,गेहूँ,आटा", "आशीर्वाद आटा", "Aashirvaad"),
    "Pillsbury Chakki Fresh Atta 5kg": ("पिल्सबरी,चक्की आटा,आटा", "पिल्सबरी आटा", "Pillsbury"),
    "Toor Dal 1kg": ("तूर,तुअर,अरहर,दाल", "अरहर दाल", "Toor Dal"),
    "Moong Dal 1kg": ("मूंग,मूँग दाल,दाल", "मूंग दाल", "Moong Dal"),
    "Chana Dal 1kg": ("चना,चना दाल,दाल", "चना दाल", "Chana Dal"),
    "Fortune Sunflower Oil 1L": ("फॉर्च्यून,सनफ्लावर,सूरजमुखी,रिफाइंड,तेल,ऑयल", "फॉर्च्यून तेल", "Fortune"),
    "Saffola Gold Oil 1L": ("सफोला,तेल,ऑयल", "सफोला तेल", "Saffola"),
    "Dhara Kachi Ghani Mustard Oil 1L": ("धारा,सरसों,सरसों का तेल,कच्ची घानी,तेल,ऑयल", "सरसों का तेल", "Dhara Sarson"),
    "Tata Tea Premium 250g": ("टाटा,टाटा टी,टाटा चाय,चाय पत्ती,चाय,पत्ती,चायपत्ती", "टाटा चाय", "Tata Tea"),
    "Red Label Tea 250g": ("रेड लेबल,चाय पत्ती,चाय,पत्ती,चायपत्ती", "रेड लेबल चाय", "Red Label"),
    "Sugar Loose 1kg": ("चीनी,शक्कर,खुली चीनी", "चीनी", "Sugar"),
    "Madhur Refined Sugar 1kg": ("मधुर,चीनी,शक्कर", "मधुर चीनी", "Madhur Sugar"),
    "Lux Soap 100g": ("लक्स,साबुन,सोप", "लक्स साबुन", "Lux"),
    "Dettol Original Soap 125g": ("डेटॉल,डिटॉल,साबुन,सोप", "डेटॉल साबुन", "Dettol"),
    "Lifebuoy Soap 100g": ("लाइफबॉय,लाइफ बॉय,साबुन,सोप", "लाइफबॉय साबुन", "Lifebuoy"),
    "Lay's Magic Masala 52g": ("लेज़,लेस,चिप्स,नमकीन", "लेज़ चिप्स", "Lay's"),
    "Kurkure Masala Munch 75g": ("कुरकुरे,नमकीन", "कुरकुरे", "Kurkure"),
    "Haldiram's Aloo Bhujia 200g": ("हल्दीराम,भुजिया,आलू भुजिया,नमकीन", "आलू भुजिया", "Aloo Bhujia"),
    "Farm Eggs (6 pcs)": ("अंडा,अंडे,एग", "छह अंडे का पैकेट", "Farm Eggs"),
    "Farm Eggs Tray (30 pcs)": ("अंडा ट्रे,अंडे की ट्रे,अंडा,अंडे,एग", "अंडे की ट्रे", "Egg Tray"),
    "Modern White Bread 400g": ("ब्रेड,डबल रोटी,पाव,मॉडर्न", "ब्रेड", "Modern Bread"),
    "Harvest Gold Brown Bread 400g": ("ब्राउन ब्रेड,ब्रेड,डबल रोटी", "ब्राउन ब्रेड", "Brown Bread"),
}

CUSTOMERS = [
    # id, name, phone, notes, first name as the Hindi voice says it
    (1, "Rohan Sharma", "+91 98100 11111", "Regular. Comes every Sunday morning; always buys Maggi.", "रोहन"),
    (2, "Priya Iyer", "+91 98200 22222", "Regular. Prefers Nandini milk and Marie Gold biscuits.", "प्रिया"),
    (3, "Abdul Khan", "+91 98300 33333", "Occasional. Monthly staples (atta, oil, dal).", "अब्दुल"),
    (4, "Neha Gupta", "+91 98500 55555", "Regular. Bread, eggs and milk most mornings.", "नेहा"),
    (5, "Vikram Singh", "+91 98600 66666", "Weekly regular. Comes on the same weekday for milk, bread and eggs.", "विक्रम"),
    (6, "Anjali Mehta", "+91 98700 77777", "Occasional. Snacks and tea.", "अंजलि"),
]

# Walk-in sales history: how often each product shows up on a bill line (others weight 1).
WEIGHTS = {"Maggi 2-Minute Noodles 70g": 12, "Mother Dairy Toned Milk 500ml": 9, "Modern White Bread 400g": 8,
           "Nandini Toned Milk 500ml": 4, "Harvest Gold Brown Bread 400g": 3, "Parle-G Biscuits 80g": 5,
           "Farm Eggs (6 pcs)": 4, "Lay's Magic Masala 52g": 3, "Kurkure Masala Munch 75g": 3,
           "Tata Tea Premium 250g": 2, "Sugar Loose 1kg": 2, "Lux Soap 100g": 2, "Britannia Good Day Cashew 75g": 2,
           "Yippee Magic Masala Noodles 70g": 2, "Amul Taaza Milk 500ml": 0}  # Amul is out of stock: no recent sales


def last_sundays(n: int, now: datetime) -> list[datetime]:
    """The n most recent Sundays strictly before today, oldest first, at 10:30."""
    days_back = (now.weekday() + 1) % 7 or 7  # Sunday = weekday 6
    last = (now - timedelta(days=days_back)).replace(hour=10, minute=30, second=0, microsecond=0)
    return [last - timedelta(weeks=i) for i in reversed(range(n))]


def history(now: datetime) -> list[tuple[int, datetime, list[tuple[str, int]]]]:
    """(customer_id, when, [(product name, qty)]) past visits."""
    s = last_sundays(4, now)
    visits = [
        # Rohan: Maggi x2 every Sunday; Parle-G earlier, Good Day Cashew most recently.
        (1, s[0], [("Maggi 2-Minute Noodles 70g", 2), ("Parle-G Biscuits 80g", 2), ("Amul Taaza Milk 500ml", 2)]),
        (1, s[1], [("Maggi 2-Minute Noodles 70g", 2), ("Parle-G Biscuits 80g", 1), ("Farm Eggs (6 pcs)", 1)]),
        (1, s[2], [("Maggi 2-Minute Noodles 70g", 2), ("Parle-G Biscuits 80g", 2), ("Amul Taaza Milk 500ml", 2)]),
        (1, s[3], [("Maggi 2-Minute Noodles 70g", 2), ("Britannia Good Day Cashew 75g", 1), ("Amul Taaza Milk 500ml", 2)]),
        # Priya: Nandini milk + Marie Gold.
        (2, now - timedelta(days=12, hours=3), [("Nandini Toned Milk 500ml", 2), ("Britannia Marie Gold 250g", 1)]),
        (2, now - timedelta(days=8, hours=2), [("Nandini Toned Milk 500ml", 2), ("Red Label Tea 250g", 1)]),
        (2, now - timedelta(days=3, hours=4), [("Nandini Toned Milk 500ml", 2), ("Britannia Marie Gold 250g", 1), ("Modern White Bread 400g", 1)]),
        # Abdul: monthly staples.
        (3, now - timedelta(days=20, hours=5), [("Aashirvaad Whole Wheat Atta 5kg", 1), ("Fortune Sunflower Oil 1L", 2), ("Toor Dal 1kg", 1), ("Sugar Loose 1kg", 2)]),
    ]
    return visits + extra_history(now)


def extra_history(now: datetime) -> list[tuple[int | None, datetime, list[tuple[str, int]]]]:
    """~30 days of store traffic for the dashboard (fixed random seed). customer_id None = walk-in.
    Rohan, Priya and Abdul get no extra visits, so the planted demo facts and tests stay as they are."""
    rng = random.Random(42)
    names = [p[0] for p in PRODUCTS]
    weights = [WEIGHTS.get(n, 1) for n in names]
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    out = []

    def at(day: datetime, h0: int, h1: int) -> datetime:
        return day + timedelta(hours=rng.randint(h0, h1 - 1), minutes=rng.randint(0, 59))

    for ago in range(30, 0, -1):
        day = day0 - timedelta(days=ago)
        weekend = day.weekday() >= 5
        for _ in range(rng.randint(9, 13) if weekend else rng.randint(5, 8)):
            lines = {}
            for n in rng.choices(names, weights, k=rng.randint(1, 4)):
                lines[n] = lines.get(n, 0) + (rng.randint(1, 3) if n.startswith("Maggi") else rng.randint(1, 2))
            out.append((None, at(day, 8, 21), list(lines.items())))
        if ago % 2 == 0:  # Neha: morning bread/eggs/milk
            out.append((4, at(day, 7, 10), [("Modern White Bread 400g", 1), ("Mother Dairy Toned Milk 500ml", 2)]
                        + ([("Farm Eggs (6 pcs)", 1)] if rng.random() < 0.5 else [])))
        if ago % 7 == 0:  # Vikram: same weekday as today, every week -> shows in "Due today"
            out.append((5, at(day, 18, 20), [("Mother Dairy Toned Milk 500ml", 2), ("Harvest Gold Brown Bread 400g", 1),
                                             ("Farm Eggs (6 pcs)", 1)]))
        if ago in (4, 11, 19, 26):  # Anjali: snacks and tea
            out.append((6, at(day, 16, 20), [("Lay's Magic Masala 52g", 2), ("Haldiram's Aloo Bhujia 200g", 1),
                                             ("Tata Tea Premium 250g", 1)]))
    # This morning's walk-ins so far (only times before now).
    for i in range(max(0, min(6, now.hour - 8))):
        when = day0 + timedelta(hours=8 + i, minutes=rng.randint(0, 50))
        if when < now:
            n = rng.choices(names, weights, k=rng.randint(1, 3))
            out.append((None, when, [(x, 1) for x in dict.fromkeys(n)]))
    return out


def missed_demand(now: datetime) -> list[tuple[str, str, datetime]]:
    """(requested, substitute, when): customers who asked for out-of-stock Amul in the last two weeks."""
    rng = random.Random(7)
    out = []
    for ago in sorted(rng.sample(range(1, 15), 9), reverse=True):
        sub = "Nandini Toned Milk 500ml" if rng.random() < 0.3 else "Mother Dairy Toned Milk 500ml"
        out.append(("Amul Taaza Milk 500ml", sub, now - timedelta(days=ago, hours=rng.randint(0, 8))))
    return out


REQUESTED = {"colgate": 7, "shampoo": 4, "namak": 3, "pepsi": 2, "paneer": 1, "ghee": 1, "butter": 1, "surf excel": 1}


def requested_items(now: datetime) -> list[tuple[str, int | None, datetime]]:
    """(name, customer_id, when): groceries we do not keep that customers asked for in the last 7 days. Demo data."""
    rng = random.Random(11)
    week = now.replace(hour=0, minute=1, second=0) - timedelta(days=6)  # the first day of "the last 7 days", or early in the morning some would be older
    out = [(name, rng.choice([None, None, None, 2, 4, 6]), now - timedelta(days=rng.randint(0, 6), hours=rng.randint(0, 8), minutes=rng.randint(1, 59)))
           for name, count in REQUESTED.items() for _ in range(count)]
    return sorted(((name, c, max(when, week)) for name, c, when in out), key=lambda r: r[2])


def seed(reset: bool = False) -> None:
    conn = get_conn()
    if reset:
        drop_all(conn)
    init_schema(conn)
    if conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"]:
        conn.close()
        sys.exit(f"{db_path()} already has data. Use scripts/reset_demo.py to drop & reseed.")

    conn.executemany("INSERT INTO suppliers VALUES (?,?,?,?,?)", SUPPLIERS)
    conn.executemany(
        "INSERT INTO products (name, brand, category, unit, price, stock, reorder_level, reorder_qty, supplier_id, aliases, aliases_hi, spoken_hi, call_name)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(*p, *HINDI[p[0]]) for p in PRODUCTS],
    )
    conn.executemany("INSERT INTO customers (id, name, phone, notes, spoken_hi) VALUES (?,?,?,?,?)", CUSTOMERS)

    products = {r["name"]: r for r in conn.execute("SELECT id, name, price FROM products")}
    for cust_id, when, lines in history(datetime.now()):
        ts = when.strftime("%Y-%m-%d %H:%M:%S")
        items = [
            {"product_id": products[n]["id"], "name": n, "qty": q, "price": products[n]["price"],
             "amount": products[n]["price"] * q}
            for n, q in lines
        ]
        total = sum(i["amount"] for i in items)
        bill_id = conn.execute(
            "INSERT INTO bills (customer_id, status, items_json, total, created_at) VALUES (?, 'confirmed', ?, ?, ?)",
            (cust_id, json.dumps(items), total, ts),
        ).lastrowid
        conn.executemany(
            "INSERT INTO purchases (customer_id, bill_id, product_id, qty, price, purchased_at) VALUES (?,?,?,?,?,?)",
            [(cust_id, bill_id, i["product_id"], i["qty"], i["price"], ts) for i in items],
        )
    conn.executemany(
        "INSERT INTO missed_demand (customer_id, product_id, substitute_id, created_at) VALUES (NULL, ?, ?, ?)",
        [(products[a]["id"], products[b]["id"], w.strftime("%Y-%m-%d %H:%M:%S")) for a, b, w in missed_demand(datetime.now())],
    )
    conn.executemany("INSERT INTO requested_items (name, customer_id, created_at) VALUES (?, ?, ?)",
                     [(name, c, w.strftime("%Y-%m-%d %H:%M:%S")) for name, c, w in requested_items(datetime.now())])
    conn.commit()
    summary(conn)
    conn.close()


def summary(conn) -> None:
    q = lambda sql: conn.execute(sql).fetchall()  # noqa: E731
    print(f"DB: {db_path()}")
    for t in ["suppliers", "products", "customers", "bills", "purchases", "reorder_drafts", "missed_demand", "requested_items"]:
        print(f"  {t:15} {q(f'SELECT COUNT(*) AS n FROM {t}')[0]['n']}")
    print("Categories:", ", ".join(r["category"] for r in q("SELECT DISTINCT category FROM products ORDER BY category")))
    print("Out of stock:", [r["name"] for r in q("SELECT name FROM products WHERE stock = 0")])
    print("Low stock (stock <= reorder_level):")
    for r in q("SELECT name, stock, reorder_level FROM products WHERE stock <= reorder_level ORDER BY stock"):
        print(f"  {r['name']:35} stock={r['stock']} level={r['reorder_level']}")
    print("Milk:", [(r["name"], r["stock"]) for r in q("SELECT name, stock FROM products WHERE category='milk'")])
    print("Rohan Sharma's history:")
    for r in q(
        "SELECT pu.purchased_at, p.name, pu.qty FROM purchases pu JOIN products p ON p.id = pu.product_id"
        " WHERE pu.customer_id = 1 ORDER BY pu.purchased_at, p.name"
    ):
        print(f"  {r['purchased_at']}  {r['name']} x{r['qty']}")
    latest_biscuit = q(
        "SELECT p.name FROM purchases pu JOIN products p ON p.id = pu.product_id"
        " WHERE pu.customer_id = 1 AND p.category = 'biscuit' ORDER BY pu.purchased_at DESC LIMIT 1"
    )[0]["name"]
    print("Rohan's most recent biscuit:", latest_biscuit)


if __name__ == "__main__":
    seed()
