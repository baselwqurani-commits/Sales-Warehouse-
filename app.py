import os, io, sqlite3, shutil, re
from datetime import datetime, date
from flask import Flask, g, request, jsonify, render_template, send_file
from openpyxl import Workbook
from pypdf import PdfReader
import hashlib

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(APP_DIR, "data", "sales.db"))
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
app = Flask(__name__, template_folder=".", static_folder=".", static_url_path="/assets")
app.config["JSON_AS_ASCII"] = False

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(exc):
    conn = g.pop("db", None)
    if conn is not None: conn.close()

def init_db():
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS products(
      id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
      qty INTEGER NOT NULL DEFAULT 0 CHECK(qty>=0), price REAL NOT NULL DEFAULT 0 CHECK(price>=0),
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS customers(
      id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT DEFAULT '',
      address TEXT DEFAULT '', credit_allowed INTEGER NOT NULL DEFAULT 0,
      opening_balance REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS invoices(
      id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, customer_id INTEGER,
      kind TEXT NOT NULL CHECK(kind IN ('cash','credit')), total REAL NOT NULL,
      status TEXT NOT NULL DEFAULT 'posted', created_at TEXT NOT NULL,
      FOREIGN KEY(customer_id) REFERENCES customers(id));
    CREATE TABLE IF NOT EXISTS invoice_items(
      id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
      product_name TEXT NOT NULL, qty INTEGER NOT NULL CHECK(qty>0),
      unit_price REAL NOT NULL CHECK(unit_price>=0), line_total REAL NOT NULL,
      FOREIGN KEY(invoice_id) REFERENCES invoices(id),
      FOREIGN KEY(product_id) REFERENCES products(id));
    CREATE TABLE IF NOT EXISTS payments(
      id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, amount REAL NOT NULL CHECK(amount>0),
      note TEXT DEFAULT '', created_at TEXT NOT NULL,
      FOREIGN KEY(customer_id) REFERENCES customers(id));
    CREATE TABLE IF NOT EXISTS returns(
      id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL, total REAL NOT NULL,
      created_at TEXT NOT NULL, FOREIGN KEY(invoice_id) REFERENCES invoices(id));
    CREATE TABLE IF NOT EXISTS return_items(
      id INTEGER PRIMARY KEY, return_id INTEGER NOT NULL, invoice_item_id INTEGER NOT NULL,
      product_id INTEGER NOT NULL, qty INTEGER NOT NULL CHECK(qty>0),
      unit_price REAL NOT NULL, line_total REAL NOT NULL,
      FOREIGN KEY(return_id) REFERENCES returns(id),
      FOREIGN KEY(invoice_item_id) REFERENCES invoice_items(id),
      FOREIGN KEY(product_id) REFERENCES products(id));
    CREATE TABLE IF NOT EXISTS stock_moves(
      id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL, qty_change INTEGER NOT NULL,
      reason TEXT NOT NULL, ref TEXT DEFAULT '', created_at TEXT NOT NULL,
      FOREIGN KEY(product_id) REFERENCES products(id));
    CREATE INDEX IF NOT EXISTS idx_invoice_date ON invoices(created_at);
    CREATE INDEX IF NOT EXISTS idx_pay_customer ON payments(customer_id);
        CREATE TABLE IF NOT EXISTS tax_invoice_imports(
      id INTEGER PRIMARY KEY,
      file_hash TEXT UNIQUE NOT NULL,
      file_name TEXT NOT NULL,
      pdf_data BLOB NOT NULL,
      invoice_number TEXT DEFAULT '',
      invoice_date TEXT DEFAULT '',
      extracted_text TEXT DEFAULT '',
      payment_kind TEXT CHECK(payment_kind IN ('cash','credit')),
      status TEXT NOT NULL DEFAULT 'pending',
      created_at TEXT NOT NULL
    );
        CREATE TABLE IF NOT EXISTS warehouses(
      id INTEGER PRIMARY KEY,
      name TEXT NOT NULL UNIQUE
    );

    INSERT OR IGNORE INTO warehouses(name) VALUES
      ('مستودع خميس مشيط'),
      ('مستودع جيزان'),
      ('معرض صبيا');

    CREATE TABLE IF NOT EXISTS warehouse_stock(
      id INTEGER PRIMARY KEY,
      warehouse_id INTEGER NOT NULL,
      product_id INTEGER NOT NULL,
      qty INTEGER NOT NULL DEFAULT 0 CHECK(qty>=0),
      UNIQUE(warehouse_id, product_id),
      FOREIGN KEY(warehouse_id) REFERENCES warehouses(id),
      FOREIGN KEY(product_id) REFERENCES products(id)
    );
        CREATE TABLE IF NOT EXISTS stock_transfers(
      id INTEGER PRIMARY KEY,
      product_id INTEGER NOT NULL,
      from_warehouse_id INTEGER NOT NULL,
      to_warehouse_id INTEGER NOT NULL,
      qty INTEGER NOT NULL CHECK(qty>0),
      created_at TEXT NOT NULL,
      FOREIGN KEY(product_id) REFERENCES products(id),
      FOREIGN KEY(from_warehouse_id) REFERENCES warehouses(id),
      FOREIGN KEY(to_warehouse_id) REFERENCES warehouses(id)
    );
    """)
    invoice_cols = {
        row[1] for row in con.execute("PRAGMA table_info(invoices)")
    }
    if "source_type" not in invoice_cols:
        con.execute(
            "ALTER TABLE invoices ADD COLUMN source_type TEXT NOT NULL DEFAULT 'regular'"
        )
    if "external_number" not in invoice_cols:
        con.execute(
            "ALTER TABLE invoices ADD COLUMN external_number TEXT DEFAULT ''"
        )
    if "warehouse_id" not in invoice_cols:
        con.execute(
            "ALTER TABLE invoices ADD COLUMN warehouse_id INTEGER REFERENCES warehouses(id)"
        )

    stock_move_cols = {
        row[1] for row in con.execute("PRAGMA table_info(stock_moves)")
    }
    if "warehouse_id" not in stock_move_cols:
        con.execute(
            "ALTER TABLE stock_moves ADD COLUMN warehouse_id INTEGER REFERENCES warehouses(id)"
        )
    tax_cols = {
        row[1] for row in con.execute("PRAGMA table_info(tax_invoice_imports)")
    }
    if "invoice_id" not in tax_cols:
        con.execute(
            "ALTER TABLE tax_invoice_imports ADD COLUMN invoice_id INTEGER"
        )
    con.commit(); con.close()

def err(msg, code=400): return jsonify({"error": msg}), code
def now(): return datetime.now().astimezone().isoformat(timespec="seconds")
def money(x): return round(float(x), 2)

@app.get("/")
def home():
    return send_file(os.path.join(APP_DIR, "index.html"))

@app.get("/style.css")
def style_file():
    return send_file(os.path.join(APP_DIR, "style.css"), mimetype="text/css")

@app.get("/app.js")
def script_file():
    return send_file(os.path.join(APP_DIR, "app.js"), mimetype="application/javascript")
@app.get("/api/warehouses")
def get_warehouses():
    c = db()
    return jsonify([dict(x) for x in c.execute(
        "SELECT id, name FROM warehouses ORDER BY id"
    )])
@app.get("/api/dashboard")
def dashboard():
    c=db()
    today=date.today().isoformat()
    sales=c.execute("SELECT COALESCE(SUM(total),0) n FROM invoices WHERE date(created_at)=? AND status='posted'",(today,)).fetchone()["n"]
    inv=c.execute("SELECT COUNT(*) n FROM invoices WHERE date(created_at)=? AND status='posted'",(today,)).fetchone()["n"]
    stock=c.execute("SELECT COALESCE(SUM(qty),0) n FROM warehouse_stock").fetchone()["n"]
    debts=c.execute("""SELECT COALESCE(SUM(
      cu.opening_balance
      + (SELECT COALESCE(SUM(i.total),0) FROM invoices i WHERE i.customer_id=cu.id AND i.kind='credit' AND i.status='posted')
      - (SELECT COALESCE(SUM(p.amount),0) FROM payments p WHERE p.customer_id=cu.id)
      - (SELECT COALESCE(SUM(r.total),0) FROM returns r JOIN invoices ri ON ri.id=r.invoice_id WHERE ri.customer_id=cu.id AND ri.kind='credit')
    ),0) AS bal FROM customers cu""").fetchone()["bal"]
    return jsonify({"today_sales":money(sales),"today_invoices":inv,"stock_units":stock,"customer_debts":money(debts or 0)})

@app.route("/api/products", methods=["GET","POST"])
def products():
    c=db()
    if request.method=="GET":
        return jsonify([dict(x) for x in c.execute("""SELECT p.*,COALESCE(SUM(ws.qty),0) total_stock,GROUP_CONCAT(w.name || ': ' || ws.qty, ' | ') warehouse_stock FROM products p LEFT JOIN warehouse_stock ws ON ws.product_id=p.id LEFT JOIN warehouses w ON w.id=ws.warehouse_id GROUP BY p.id ORDER BY p.name""")])
    d=request.json or {}
    try:
        code=str(d["code"]).strip()
        name=str(d["name"]).strip()
        qty=int(d.get("qty",0))
        price=money(d.get("price",0))
        warehouse_id=int(d.get("warehouse_id",0))

        warehouse=c.execute(
            "SELECT id FROM warehouses WHERE id=?",
            (warehouse_id,)
        ).fetchone()

        if not warehouse:
            return err("اختر موقع التخزين")
        if not code or not name or qty<0 or price<0:
            return err("تحقق من بيانات المادة")

        c.execute(
            "INSERT INTO products(code,name,qty,price) VALUES(?,?,?,?)",
            (code,name,qty,price)
        )
        pid=c.execute("SELECT last_insert_rowid()").fetchone()[0]

        c.execute(
            "INSERT INTO warehouse_stock(warehouse_id,product_id,qty) VALUES(?,?,?)",
            (warehouse_id,pid,qty)
        )

        if qty:
            c.execute(
                "INSERT INTO stock_moves(product_id,qty_change,reason,ref,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
                (pid,qty,"رصيد افتتاحي","",now(),warehouse_id)
            )

        c.commit()
        return jsonify({"id":pid}),201
    except sqlite3.IntegrityError:
        c.rollback()
        return err("رمز المادة مستخدم مسبقاً")
    except (KeyError,ValueError,TypeError):
        c.rollback()
        return err("بيانات غير صحيحة")
@app.post("/api/products/<int:pid>/stock")
def add_product_stock(pid):
    c = db()
    d = request.json or {}
    try:
        warehouse_id = int(d.get("warehouse_id", 0))
        qty = int(d.get("qty", 0))

        if qty <= 0:
            return err("أدخل كمية أكبر من صفر")

        if not c.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            return err("المادة غير موجودة", 404)

        if not c.execute("SELECT 1 FROM warehouses WHERE id=?", (warehouse_id,)).fetchone():
            return err("اختر موقع التخزين")

        c.execute("""
            INSERT INTO warehouse_stock(warehouse_id,product_id,qty)
            VALUES(?,?,?)
            ON CONFLICT(warehouse_id,product_id)
            DO UPDATE SET qty=qty+excluded.qty
        """, (warehouse_id, pid, qty))

        c.execute(
            "INSERT INTO stock_moves(product_id,qty_change,reason,ref,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
            (pid, qty, "إضافة مخزون", "", now(), warehouse_id)
        )

        c.commit()
        return jsonify({"ok": True})
    except (ValueError, TypeError):
        c.rollback()
        return err("بيانات غير صحيحة")
    except Exception:
        c.rollback()
        return err("تعذر إضافة المخزون")
        @app.post("/api/stock-transfers")
def create_stock_transfer():
    c = db()
    d = request.json or {}
    try:
        pid = int(d.get("product_id", 0))
        source = int(d.get("from_warehouse_id", 0))
        target = int(d.get("to_warehouse_id", 0))
        qty = int(d.get("qty", 0))

        if source == target:
            return err("اختر مستودعين مختلفين")
        if qty <= 0:
            return err("أدخل كمية أكبر من صفر")
        if not c.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            return err("المادة غير موجودة")
        if not c.execute("SELECT 1 FROM warehouses WHERE id IN (?,?) GROUP BY id HAVING COUNT(*)=2", (source, target)).fetchone():
            return err("تحقق من مواقع التخزين")

        c.execute("BEGIN IMMEDIATE")
        stock = c.execute(
            "SELECT qty FROM warehouse_stock WHERE warehouse_id=? AND product_id=?",
            (source, pid)
        ).fetchone()
        available = stock["qty"] if stock else 0
        if available < qty:
            raise ValueError("الكمية المطلوبة أكبر من المتوفر في المستودع المصدر")

        c.execute(
            "UPDATE warehouse_stock SET qty=qty-? WHERE warehouse_id=? AND product_id=?",
            (qty, source, pid)
        )
        c.execute("""
            INSERT INTO warehouse_stock(warehouse_id,product_id,qty)
            VALUES(?,?,?)
            ON CONFLICT(warehouse_id,product_id)
            DO UPDATE SET qty=qty+excluded.qty
        """, (target, pid, qty))

        cur = c.execute("""
            INSERT INTO stock_transfers
            (product_id,from_warehouse_id,to_warehouse_id,qty,created_at)
            VALUES(?,?,?,?,?)
        """, (pid, source, target, qty, now()))
        ref = "تحويل رقم " + str(cur.lastrowid)

        c.execute(
            "INSERT INTO stock_moves(product_id,qty_change,reason,ref,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
            (pid, -qty, "تحويل إلى مستودع آخر", ref, now(), source)
        )
        c.execute(
            "INSERT INTO stock_moves(product_id,qty_change,reason,ref,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
            (pid, qty, "تحويل من مستودع آخر", ref, now(), target)
        )

        c.commit()
        return jsonify({"ok": True, "transfer_id": cur.lastrowid})
    except ValueError as e:
        c.rollback()
        return err(str(e))
    except Exception:
        c.rollback()
        return err("تعذر تنفيذ التحويل")
@app.route("/api/products/<int:pid>", methods=["PUT","DELETE"])
def product_detail(pid):
    c=db()
    if request.method=="DELETE":
        used=c.execute("SELECT 1 FROM invoice_items WHERE product_id=? LIMIT 1",(pid,)).fetchone()
        if used: return err("لا يمكن حذف مادة مرتبطة بفواتير؛ عطّلها أو اترك سجلها محفوظاً")
        c.execute("DELETE FROM products WHERE id=?",(pid,)); c.commit(); return jsonify({"ok":True})
    d=request.json or {}
    try:
        c.execute("UPDATE products SET code=?,name=?,price=? WHERE id=?",(d["code"].strip(),d["name"].strip(),money(d["price"]),pid))
        if c.total_changes==0: return err("المادة غير موجودة",404)
        c.commit(); return jsonify({"ok":True})
    except sqlite3.IntegrityError: c.rollback(); return err("رمز المادة مستخدم")
    except Exception: c.rollback(); return err("بيانات غير صحيحة")

@app.route("/api/customers", methods=["GET","POST"])
def customers():
    c=db()
    if request.method=="GET": return jsonify([dict(x) for x in c.execute("SELECT * FROM customers ORDER BY name")])
    d=request.json or {}
    try:
        if money(d.get("opening_balance",0))<0: return err("الرصيد الافتتاحي لا يمكن أن يكون سالباً")
        cur=c.execute("INSERT INTO customers(name,phone,address,credit_allowed,opening_balance) VALUES(?,?,?,?,?)",
          (d["name"].strip(),d.get("phone",""),d.get("address",""),1 if d.get("credit_allowed") else 0,money(d.get("opening_balance",0))))
        c.commit(); return jsonify({"id":cur.lastrowid}),201
    except Exception: c.rollback(); return err("تعذر حفظ الزبون")

@app.route("/api/customers/<int:cid>", methods=["PUT","DELETE"])
def customer_detail(cid):
    c=db()
    if request.method=="DELETE":
        if c.execute("SELECT 1 FROM invoices WHERE customer_id=?",(cid,)).fetchone(): return err("لا يمكن حذف زبون لديه فواتير")
        c.execute("DELETE FROM customers WHERE id=?",(cid,)); c.commit(); return jsonify({"ok":True})
    d=request.json or {}
    try:
        c.execute("UPDATE customers SET name=?,phone=?,address=?,credit_allowed=? WHERE id=?",
          (d["name"].strip(),d.get("phone",""),d.get("address",""),1 if d.get("credit_allowed") else 0,cid))
        c.commit(); return jsonify({"ok":True})
    except Exception: c.rollback(); return err("تعذر التعديل")

@app.get("/api/customers/<int:cid>/statement")
def statement(cid):
    c=db()
    customer=c.execute("SELECT * FROM customers WHERE id=?",(cid,)).fetchone()
    if not customer: return err("الزبون غير موجود",404)
    rows=[]
    for x in c.execute("SELECT id,number,total,created_at,kind FROM invoices WHERE customer_id=? AND kind='credit' AND status='posted' ORDER BY created_at",(cid,)):
        rows.append({"date":x["created_at"],"type":"فاتورة آجلة","ref":x["number"],"debit":x["total"],"credit":0})
    for x in c.execute("SELECT id,amount,note,created_at FROM payments WHERE customer_id=? ORDER BY created_at",(cid,)):
        rows.append({"date":x["created_at"],"type":"دفعة","ref":x["note"],"debit":0,"credit":x["amount"]})
    for x in c.execute("""SELECT r.id,r.total,r.created_at,i.number FROM returns r JOIN invoices i ON i.id=r.invoice_id WHERE i.customer_id=? AND i.kind='credit' ORDER BY r.created_at""",(cid,)):
        rows.append({"date":x["created_at"],"type":"مرتجع","ref":x["number"],"debit":0,"credit":x["total"]})
    rows.sort(key=lambda a:a["date"])
    bal=money(customer["opening_balance"])
    for r in rows:
        bal=money(bal+r["debit"]-r["credit"]); r["balance"]=bal
    return jsonify({"customer":dict(customer),"opening_balance":customer["opening_balance"],"rows":rows,"balance":bal})

@app.post("/api/customers/<int:cid>/payments")
def add_payment(cid):
    c=db(); d=request.json or {}; amount=money(d.get("amount",0))
    if amount<=0: return err("أدخل مبلغاً صحيحاً")
    if not c.execute("SELECT 1 FROM customers WHERE id=?",(cid,)).fetchone(): return err("الزبون غير موجود",404)
    c.execute("INSERT INTO payments(customer_id,amount,note,created_at) VALUES(?,?,?,?)",(cid,amount,d.get("note",""),now()))
    c.commit(); return jsonify({"ok":True}),201

@app.route("/api/invoices", methods=["GET","POST"])
def invoices():
    c=db()
    if request.method=="GET":
        rows=c.execute("""SELECT i.*,c.name customer_name,w.name warehouse_name FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id LEFT JOIN warehouses w ON w.id=i.warehouse_id ORDER BY i.id DESC""")
        return jsonify([dict(x) for x in rows])
    d=request.json or {}
    items=d.get("items",[])
    if not items: return err("الفاتورة لا تحتوي مواد")
    kind=d.get("kind")
    if kind not in ("cash","credit"): return err("نوع الفاتورة غير صحيح")
    cid=d.get("customer_id")
    warehouse_id=d.get("warehouse_id")

    if not warehouse_id:
        return err("اختر موقع إخراج البضاعة")

    if kind=="credit":
        if not cid: return err("الفاتورة الآجلة تتطلب اختيار زبون")
        cust=c.execute("SELECT * FROM customers WHERE id=?",(cid,)).fetchone()
        if not cust or not cust["credit_allowed"]: return err("هذا الزبون غير مسموح له بالشراء الآجل")

    try:
        c.execute("BEGIN IMMEDIATE")
        warehouse=c.execute("SELECT id FROM warehouses WHERE id=?",(warehouse_id,)).fetchone()
        if not warehouse: raise ValueError("موقع التخزين غير صحيح")

        prepared=[]; total=0
        for it in items:
            pid=int(it["product_id"]); qty=int(it["qty"]); price=money(it["unit_price"])
            if qty<=0 or price<0: raise ValueError("كمية أو سعر غير صحيح")
            p=c.execute("SELECT * FROM products WHERE id=?",(pid,)).fetchone()
            if not p: raise ValueError("مادة غير موجودة")

            stock=c.execute(
                "SELECT qty FROM warehouse_stock WHERE warehouse_id=? AND product_id=?",
                (warehouse_id,pid)
            ).fetchone()
            available=stock["qty"] if stock else 0
            if available<qty:
                raise ValueError("الكمية المطلوبة من %s أكبر من المتوفر في الموقع (%s)"%(p["name"],available))

            line=money(qty*price); total=money(total+line)
            prepared.append((p,qty,price,line))

        num="INV-"+datetime.now().strftime("%Y%m%d")+"-"+str(c.execute("SELECT COUNT(*) FROM invoices WHERE date(created_at)=date('now','localtime')").fetchone()[0]+1).zfill(4)
        cur=c.execute(
            "INSERT INTO invoices(number,customer_id,kind,total,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
            (num,cid if cid else None,kind,total,now(),warehouse_id)
        )
        iid=cur.lastrowid

        for p,qty,price,line in prepared:
            c.execute("INSERT INTO invoice_items(invoice_id,product_id,product_name,qty,unit_price,line_total) VALUES(?,?,?,?,?,?)",(iid,p["id"],p["name"],qty,price,line))
            c.execute(
                "UPDATE warehouse_stock SET qty=qty-? WHERE warehouse_id=? AND product_id=?",
                (qty,warehouse_id,p["id"])
            )
            c.execute(
                "INSERT INTO stock_moves(product_id,qty_change,reason,ref,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
                (p["id"],-qty,"بيع",num,now(),warehouse_id)
            )

        c.commit()
        return jsonify({"id":iid,"number":num,"total":total}),201
    except Exception as e:
        c.rollback()
        return err(str(e))

@app.get("/api/invoices/<int:iid>")
def invoice_detail(iid):
    c=db(); inv=c.execute("SELECT i.*,c.name customer_name,c.phone customer_phone,w.name warehouse_name FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id LEFT JOIN warehouses w ON w.id=i.warehouse_id WHERE i.id=?",(iid,)).fetchone()
    if not inv: return err("الفاتورة غير موجودة",404)
    return jsonify({"invoice":dict(inv),"items":[dict(x) for x in c.execute("SELECT * FROM invoice_items WHERE invoice_id=?",(iid,))]})

@app.post("/api/invoices/<int:iid>/returns")
def create_return(iid):
    c=db(); d=request.json or {}; items=d.get("items",[])
    if not items: return err("حدد المواد المرتجعة")
    try:
        c.execute("BEGIN IMMEDIATE")
        inv=c.execute("SELECT * FROM invoices WHERE id=? AND status='posted'",(iid,)).fetchone()
        if not inv: raise ValueError("الفاتورة غير موجودة")
        prepared=[]; total=0
        for it in items:
            itemid=int(it["invoice_item_id"]); qty=int(it["qty"])
            orig=c.execute("SELECT * FROM invoice_items WHERE id=? AND invoice_id=?",(itemid,iid)).fetchone()
            if not orig or qty<=0: raise ValueError("بند مرتجع غير صحيح")
            prev=c.execute("SELECT COALESCE(SUM(qty),0) FROM return_items WHERE invoice_item_id=?",(itemid,)).fetchone()[0]
            if qty>orig["qty"]-prev: raise ValueError("الكمية المرتجعة أكبر من الكمية المتبقية للإرجاع")
            line=money(qty*orig["unit_price"]); total=money(total+line); prepared.append((orig,qty,line))
        cur=c.execute("INSERT INTO returns(invoice_id,total,created_at) VALUES(?,?,?)",(iid,total,now()))
        rid=cur.lastrowid
        for orig,qty,line in prepared:
            c.execute("INSERT INTO return_items(return_id,invoice_item_id,product_id,qty,unit_price,line_total) VALUES(?,?,?,?,?,?)",(rid,orig["id"],orig["product_id"],qty,orig["unit_price"],line))
            c.execute(
                "UPDATE warehouse_stock SET qty=qty+? WHERE warehouse_id=? AND product_id=?",
                (qty, inv["warehouse_id"], orig["product_id"])
            )
            c.execute(
                "INSERT INTO stock_moves(product_id,qty_change,reason,ref,created_at,warehouse_id) VALUES(?,?,?,?,?,?)",
                (orig["product_id"], qty, "مرتجع", str(iid), now(), inv["warehouse_id"])
            )
        c.commit(); return jsonify({"id":rid,"total":total}),201
    except Exception as e: c.rollback(); return err(str(e))

@app.get("/api/stock")
def stock():
    c=db()
    return jsonify([dict(x) for x in c.execute("""SELECT m.*,p.name product_name,p.code,w.name warehouse_name FROM stock_moves m JOIN products p ON p.id=m.product_id LEFT JOIN warehouses w ON w.id=m.warehouse_id ORDER BY m.id DESC LIMIT 500""")])

@app.get("/api/reports")
def reports():
    c=db(); start=request.args.get("from",date.today().isoformat()); end=request.args.get("to",date.today().isoformat())
    sales=c.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE date(created_at) BETWEEN ? AND ? AND status='posted'",(start,end)).fetchone()[0]
    cash=c.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE kind='cash' AND date(created_at) BETWEEN ? AND ? AND status='posted'",(start,end)).fetchone()[0]
    credit=c.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE kind='credit' AND date(created_at) BETWEEN ? AND ? AND status='posted'",(start,end)).fetchone()[0]
    regular_sales=c.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE source_type='regular' AND date(created_at) BETWEEN ? AND ? AND status='posted'",(start,end)).fetchone()[0]
    tax_sales=c.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE source_type='tax' AND date(created_at) BETWEEN ? AND ? AND status='posted'",(start,end)).fetchone()[0]
    inv=[dict(x) for x in c.execute("SELECT i.*,c.name customer_name,w.name warehouse_name FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id LEFT JOIN warehouses w ON w.id=i.warehouse_id WHERE date(i.created_at) BETWEEN ? AND ? ORDER BY i.id DESC",(start,end))]
    customers=[]
    for cu in c.execute("SELECT * FROM customers ORDER BY name"):
        invo=c.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE customer_id=? AND kind='credit' AND status='posted'",(cu["id"],)).fetchone()[0]
        pay=c.execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE customer_id=?",(cu["id"],)).fetchone()[0]
        ret=c.execute("SELECT COALESCE(SUM(r.total),0) FROM returns r JOIN invoices i ON i.id=r.invoice_id WHERE i.customer_id=? AND i.kind='credit'",(cu["id"],)).fetchone()[0]
        customers.append({"name":cu["name"],"balance":money(cu["opening_balance"]+invo-pay-ret)})
    return jsonify({"from":start,"to":end,"sales":money(sales),"regular_sales":money(regular_sales),"tax_sales":money(tax_sales),"cash":money(cash),"credit":money(credit),"invoices":inv,"debts":customers,"products":[dict(x) for x in c.execute("SELECT p.*,COALESCE(SUM(ws.qty),0) total_stock,GROUP_CONCAT(w.name || ': ' || ws.qty, ' | ') warehouse_stock FROM products p LEFT JOIN warehouse_stock ws ON ws.product_id=p.id LEFT JOIN warehouses w ON w.id=ws.warehouse_id GROUP BY p.id ORDER BY p.name")]})
def extract_tax_items(text):
    text = str(text).translate(str.maketrans(
        "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
        "01234567890123456789"
    ))

    lines = [
        re.sub(r'\s+', ' ', line).strip()
        for line in text.splitlines()
        if line.strip()
    ]

    results = []
    number_pattern = r'(?<![A-Za-z])\d[\d,]*(?:\.\d+)?'

    def to_number(value):
        value = value.replace(',', '')
        return float(value)

    for index, line in enumerate(lines):
        if not re.search(r'[A-Za-z]{2,}', line):
            continue

        if line.lower().startswith(('ml', 'mm', 'cm', 'kg')):
            continue

        values = []

        for next_line in lines[index + 1:index + 14]:
            for match in re.finditer(number_pattern, next_line):
                try:
                    values.append(to_number(match.group()))
                except ValueError:
                    pass

        found = None

        for price_index, price in enumerate(values):
            for qty_index in range(price_index + 1, len(values)):
                qty = values[qty_index]

                if qty <= 0 or not qty.is_integer():
                    continue

                for total_index in range(qty_index + 1, len(values)):
                    total = values[total_index]

                    if abs(price * qty - total) <= 0.05:
                        found = (int(qty), price, total)
                        break

                if found:
                    break

            if found:
                break

        if found:
            results.append({
                "description": line,
                "qty": found[0],
                "unit_price": found[1],
                "line_total": found[2]
            })

    return results
@app.post("/api/tax-invoices/upload")
def upload_tax_invoice():
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith(".pdf"):
        return err("ارفع ملف PDF فقط")

    data = f.read()
    if not data or len(data) > 15 * 1024 * 1024:
        return err("الملف فارغ أو أكبر من 15 ميجابايت")

    if not data.startswith(b"%PDF"):
        return err("الملف ليس PDF صالحاً")

    file_hash = hashlib.sha256(data).hexdigest()
    c = db()

    if c.execute(
        "SELECT id FROM tax_invoice_imports WHERE file_hash=?",
        (file_hash,)
    ).fetchone():
        return err("هذه الفاتورة مرفوعة مسبقاً")

    try:
        reader = PdfReader(io.BytesIO(data))
        extracted = "\n".join(
            page.extract_text() or "" for page in reader.pages
        )
    except Exception:
        return err("تعذر قراءة ملف PDF")

    if not extracted.strip():
        return err("الملف لا يحتوي نصاً قابلاً للاستخراج؛ OCR غير متوفر حالياً")

    cur = c.execute("""
        INSERT INTO tax_invoice_imports
        (file_hash,file_name,pdf_data,extracted_text,created_at)
        VALUES(?,?,?,?,?)
    """, (file_hash, f.filename, data, extracted, now()))

    c.commit()

    return jsonify({
        "id": cur.lastrowid,
        "file_name": f.filename,
"extracted_text": extracted,
"suggested_items": extract_tax_items(extracted),
        "status": "pending"
    }), 201
@app.get("/api/tax-invoices")
def list_tax_invoices():
    c = db()
    rows = c.execute("""
        SELECT id, file_name, invoice_number, invoice_date,
               extracted_text, status, created_at
        FROM tax_invoice_imports
        ORDER BY id DESC
    """).fetchall()
    return jsonify([
        {
            **dict(x),
            "suggested_items": extract_tax_items(x["extracted_text"])
        }
        for x in rows
    ])


@app.get("/api/tax-invoices/<int:tid>/pdf")
def tax_invoice_pdf(tid):
    c = db()
    row = c.execute("""
        SELECT file_name, pdf_data
        FROM tax_invoice_imports WHERE id=?
    """, (tid,)).fetchone()

    if not row:
        return err("الفاتورة غير موجودة", 404)

    return send_file(
        io.BytesIO(row["pdf_data"]),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=row["file_name"]
    )
@app.post("/api/tax-invoices/<int:tid>/approve")
def approve_tax_invoice(tid):
    c = db()
    d = request.get_json(silent=True) or {}
    items = d.get("items", [])
    kind = d.get("payment_kind")
    external_number = str(d.get("invoice_number", "")).strip()
    invoice_date = str(d.get("invoice_date", "")).strip()
    cid = d.get("customer_id")
    warehouse_id = d.get("warehouse_id")

    if not external_number or not invoice_date:
        return err("أدخل رقم الفاتورة وتاريخها")
    if not warehouse_id:
        return err("اختر موقع إخراج البضاعة")
    if kind not in ("cash", "credit"):
        return err("اختر نقدية أو آجلة")
    if not items:
        return err("أضف مواد الفاتورة")

    if kind == "credit":
        if not cid:
            return err("الفاتورة الآجلة تتطلب اختيار زبون")
        cust = c.execute(
            "SELECT * FROM customers WHERE id=?", (cid,)
        ).fetchone()
        if not cust or not cust["credit_allowed"]:
            return err("الزبون غير مسموح له بالشراء الآجل")

    try:
        c.execute("BEGIN IMMEDIATE")

        imported = c.execute(
            "SELECT * FROM tax_invoice_imports WHERE id=?", (tid,)
        ).fetchone()

        if not imported:
            raise ValueError("الفاتورة المرفوعة غير موجودة")
        if imported["status"] != "pending" or imported["invoice_id"]:
            raise ValueError("الفاتورة سبق اعتمادها")

        prepared = []
        total = 0

        for item in items:
            pid = int(item["product_id"])
            qty = int(item["qty"])
            price = money(item["unit_price"])

            if qty <= 0 or price < 0:
                raise ValueError("تحقق من الكمية والسعر")

            product = c.execute(
                "SELECT * FROM products WHERE id=?", (pid,)
            ).fetchone()

            if not product:
                raise ValueError("المادة غير موجودة")

            stock = c.execute(
                "SELECT qty FROM warehouse_stock WHERE warehouse_id=? AND product_id=?",
                (warehouse_id, pid)
            ).fetchone()

            if not stock or stock["qty"] < qty:
                available = stock["qty"] if stock else 0
                raise ValueError(
                    "الكمية المطلوبة من %s أكبر من المتوفر في الموقع (%s)"
                    % (product["name"], available)
                )

            line = money(qty * price)
            total = money(total + line)
            prepared.append((product, qty, price, line))

        count = c.execute(
            "SELECT COUNT(*) FROM invoices WHERE date(created_at)=date('now','localtime')"
        ).fetchone()[0] + 1

        number = "TAX-" + datetime.now().strftime("%Y%m%d") + "-" + str(count).zfill(4)

        cur = c.execute("""
            INSERT INTO invoices
            (number,customer_id,kind,total,status,created_at,source_type,external_number,warehouse_id)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (
            number, cid if cid else None, kind, total,
            "posted", now(), "tax", external_number, warehouse_id
        ))

        iid = cur.lastrowid

        for product, qty, price, line in prepared:
            c.execute("""
                INSERT INTO invoice_items
                (invoice_id,product_id,product_name,qty,unit_price,line_total)
                VALUES(?,?,?,?,?,?)
            """, (iid, product["id"], product["name"], qty, price, line))

            c.execute(
                "UPDATE warehouse_stock SET qty=qty-? WHERE warehouse_id=? AND product_id=?",
                (qty, warehouse_id, product["id"])
            )
            c.execute("""
                INSERT INTO stock_moves
                (product_id,qty_change,reason,ref,created_at,warehouse_id)
                VALUES(?,?,?,?,?,?)
            """, (product["id"], -qty, "بيع فاتورة ضريبية", number, now(), warehouse_id))
        c.execute("""
            UPDATE tax_invoice_imports
            SET invoice_number=?, invoice_date=?, payment_kind=?,
                status='approved', invoice_id=?
            WHERE id=?
        """, (external_number, invoice_date, kind, iid, tid))

        c.commit()
        return jsonify({
            "ok": True,
            "invoice_id": iid,
            "number": number,
            "total": total
        }), 201

    except Exception as e:
        c.rollback()
        return err(str(e))
@app.get("/api/export.xlsx")
def export_xlsx():
    c=db(); wb=Workbook(); ws=wb.active; ws.title="المواد"
    ws.append(["الرمز","المادة","موقع التخزين","الكمية","سعر البيع"])
    for x in c.execute("SELECT p.code,p.name,w.name,ws.qty,p.price FROM warehouse_stock ws JOIN products p ON p.id=ws.product_id JOIN warehouses w ON w.id=ws.warehouse_id ORDER BY p.name,w.id"): ws.append(list(x))
    wc=wb.create_sheet("الزبائن"); wc.append(["الاسم","الهاتف","العنوان","آجل؟","رصيد افتتاحي"])
    for x in c.execute("SELECT name,phone,address,credit_allowed,opening_balance FROM customers"): wc.append(list(x))
    wi=wb.create_sheet("الفواتير"); wi.append(["رقم الفاتورة","الزبون","النوع","الإجمالي","التاريخ"])
    for x in c.execute("SELECT i.number,COALESCE(c.name,''),i.kind,i.total,i.created_at FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id"): wi.append(list(x))
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name="تصدير_المبيعات.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.get("/api/backup")
def backup():
    if not os.path.exists(DB_PATH): return err("قاعدة البيانات غير موجودة",404)
    return send_file(DB_PATH,as_attachment=True,download_name="sales_backup.sqlite",mimetype="application/octet-stream")

@app.get("/api/health")
def health(): return jsonify({"ok":True,"database":"sqlite","path":os.path.basename(DB_PATH)})

init_db()
if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)),debug=False)
