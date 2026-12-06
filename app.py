import os
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit
from flask import Flask, jsonify, render_template, request
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

app = Flask(__name__)

DEFAULT_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/warung_madura"

INITIAL_PRODUCTS = [
    ("Indomie Goreng", "Makanan", 3500, 24),
    ("Kopi Sachet Kapal Api", "Minuman", 2000, 30),
    ("Rokok Ketengan (Batang)", "Rokok", 2500, 40),
    ("Beras 1 Kg", "Sembako", 15000, 12),
    ("Gula Pasir 1 Kg", "Sembako", 17500, 8),
    ("Telur Ayam 1 Butir", "Sembako", 2500, 36),
    ("Air Mineral 600ml", "Minuman", 3500, 20),
    ("Gas Elpiji 3 Kg", "Kebutuhan Rumah", 22000, 4),
    ("Isi Ulang Galon", "Minuman", 6000, 10),
    ("Gorengan (Bakwan/Tempe)", "Makanan", 1000, 15),
]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS produk (
    id SERIAL PRIMARY KEY,
    nama TEXT NOT NULL,
    kategori TEXT NOT NULL,
    harga INTEGER NOT NULL CHECK (harga >= 0),
    stok INTEGER NOT NULL CHECK (stok >= 0)
);

CREATE TABLE IF NOT EXISTS transaksi (
    id SERIAL PRIMARY KEY,
    waktu TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    total INTEGER NOT NULL CHECK (total >= 0),
    bayar INTEGER NOT NULL CHECK (bayar >= 0),
    kembali INTEGER NOT NULL CHECK (kembali >= 0)
);

CREATE TABLE IF NOT EXISTS detail_transaksi (
    id SERIAL PRIMARY KEY,
    transaksi_id INTEGER NOT NULL REFERENCES transaksi(id) ON DELETE RESTRICT,
    produk_id INTEGER NOT NULL REFERENCES produk(id) ON DELETE RESTRICT,
    qty INTEGER NOT NULL CHECK (qty > 0),
    harga INTEGER NOT NULL CHECK (harga >= 0),
    subtotal INTEGER NOT NULL CHECK (subtotal >= 0)
);

CREATE OR REPLACE FUNCTION fn_kurangi_stok()
RETURNS TRIGGER AS $$
BEGIN
    UPDATE produk
    SET stok = stok - NEW.qty
    WHERE id = NEW.produk_id;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_kurangi_stok ON detail_transaksi;
CREATE TRIGGER trg_kurangi_stok
AFTER INSERT ON detail_transaksi
FOR EACH ROW
EXECUTE FUNCTION fn_kurangi_stok();
"""


def get_database_url():
    raw_url = os.environ.get("DATABASE_URL")
    if not raw_url:
        if os.environ.get("VERCEL"):
            raise RuntimeError(
                "Environment variable DATABASE_URL belum diatur di Vercel."
            )
        return DEFAULT_DATABASE_URL

    url = raw_url.strip().strip("'\"")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url


def get_db():
    return psycopg.connect(get_database_url(), row_factory=dict_row)


def ensure_database_exists(dsn):
    parsed = urlsplit(dsn)
    db_name = parsed.path.lstrip("/")
    if not db_name:
        return
    admin_dsn = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, parsed.fragment))
    with psycopg.connect(admin_dsn, autocommit=True) as admin_conn:
        with admin_conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
            if cur.fetchone() is None:
                cur.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
                )


def init_db():
    dsn = get_database_url()
    try:
        conn = psycopg.connect(dsn, row_factory=dict_row)
    except psycopg.OperationalError as exc:
        if "does not exist" in str(exc):
            ensure_database_exists(dsn)
            conn = psycopg.connect(dsn, row_factory=dict_row)
        else:
            raise

    with conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
            cur.execute("SELECT COUNT(*) AS cnt FROM produk")
            count = cur.fetchone()["cnt"]
            if count == 0:
                cur.executemany(
                    "INSERT INTO produk (nama, kategori, harga, stok) VALUES (%s, %s, %s, %s)",
                    INITIAL_PRODUCTS,
                )
        conn.commit()


_db_initialized = False


@app.before_request
def ensure_db_initialized():
    global _db_initialized
    if not request.path.startswith("/api/"):
        return None
    if not _db_initialized:
        try:
            init_db()
            _db_initialized = True
        except Exception as exc:
            return jsonify({"error": f"Koneksi database gagal: {exc}"}), 500


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/produk", methods=["GET"])
def list_produk():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, nama, kategori, harga, stok FROM produk ORDER BY nama ASC"
            )
            return jsonify(cur.fetchall())


@app.route("/api/produk", methods=["POST"])
def create_produk():
    data = request.get_json(silent=True) or {}
    nama = str(data.get("nama", "")).strip()
    kategori = str(data.get("kategori", "")).strip() or "Lainnya"

    try:
        harga = int(data.get("harga"))
        stok = int(data.get("stok"))
    except (TypeError, ValueError):
        return jsonify({"error": "Harga dan stok harus berupa angka bulat."}), 400

    if not nama:
        return jsonify({"error": "Nama barang wajib diisi."}), 400
    if harga < 0 or stok < 0:
        return jsonify({"error": "Harga dan stok tidak boleh negatif."}), 400

    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO produk (nama, kategori, harga, stok)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, nama, kategori, harga, stok
                    """,
                    (nama, kategori, harga, stok),
                )
                row = cur.fetchone()
            conn.commit()
        return jsonify(row), 201
    except psycopg.Error as exc:
        return jsonify({"error": f"Gagal menyimpan barang: {exc}"}), 400


@app.route("/api/produk/<int:produk_id>", methods=["PUT"])
def update_produk(produk_id):
    data = request.get_json(silent=True) or {}
    nama = str(data.get("nama", "")).strip()
    kategori = str(data.get("kategori", "")).strip() or "Lainnya"

    try:
        harga = int(data.get("harga"))
        stok = int(data.get("stok"))
    except (TypeError, ValueError):
        return jsonify({"error": "Harga dan stok harus berupa angka bulat."}), 400

    if not nama:
        return jsonify({"error": "Nama barang wajib diisi."}), 400
    if harga < 0 or stok < 0:
        return jsonify({"error": "Harga dan stok tidak boleh negatif."}), 400

    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE produk
                    SET nama = %s, kategori = %s, harga = %s, stok = %s
                    WHERE id = %s
                    RETURNING id, nama, kategori, harga, stok
                    """,
                    (nama, kategori, harga, stok, produk_id),
                )
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return jsonify({"error": "Barang tidak ditemukan."}), 404
            conn.commit()
        return jsonify(row)
    except psycopg.Error as exc:
        return jsonify({"error": f"Gagal memperbarui barang: {exc}"}), 400


@app.route("/api/produk/<int:produk_id>", methods=["DELETE"])
def delete_produk(produk_id):
    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM produk WHERE id = %s RETURNING id", (produk_id,))
                deleted = cur.fetchone()
                if deleted is None:
                    conn.rollback()
                    return jsonify({"error": "Barang tidak ditemukan."}), 404
            conn.commit()
        return jsonify({"message": "Barang berhasil dihapus."})
    except psycopg.errors.ForeignKeyViolation:
        return (
            jsonify(
                {
                    "error": "Barang tidak bisa dihapus karena sudah pernah terjual di riwayat transaksi."
                }
            ),
            409,
        )
    except psycopg.Error as exc:
        return jsonify({"error": f"Gagal menghapus barang: {exc}"}), 400


@app.route("/api/transaksi", methods=["POST"])
def create_transaksi():
    data = request.get_json(silent=True) or {}
    items = data.get("items") or []

    if not isinstance(items, list) or len(items) == 0:
        return jsonify({"error": "Belanjaan masih kosong. Pilih barang dulu."}), 400

    try:
        bayar = int(data.get("bayar"))
    except (TypeError, ValueError):
        return jsonify({"error": "Nominal uang dibayar tidak valid."}), 400

    if bayar < 0:
        return jsonify({"error": "Uang dibayar tidak boleh negatif."}), 400

    try:
        with get_db() as conn:
            try:
                with conn.cursor() as cur:
                    resolved_items = []
                    total = 0

                    for item in items:
                        try:
                            produk_id = int(item.get("produk_id"))
                            qty = int(item.get("qty"))
                        except (TypeError, ValueError, AttributeError):
                            conn.rollback()
                            return jsonify({"error": "Data barang belanjaan tidak valid."}), 400

                        if qty <= 0:
                            conn.rollback()
                            return jsonify({"error": "Jumlah barang minimal 1."}), 400

                        cur.execute(
                            "SELECT id, nama, harga, stok FROM produk WHERE id = %s FOR UPDATE",
                            (produk_id,),
                        )
                        produk = cur.fetchone()

                        if produk is None:
                            conn.rollback()
                            return jsonify({"error": "Salah satu barang tidak ditemukan."}), 404

                        if produk["stok"] < qty:
                            conn.rollback()
                            return (
                                jsonify(
                                    {
                                        "error": f"Stok {produk['nama']} kurang (sisa {produk['stok']}, diminta {qty}). Transaksi dibatalkan."
                                    }
                                ),
                                400,
                            )

                        subtotal = produk["harga"] * qty
                        total += subtotal
                        resolved_items.append(
                            {
                                "produk_id": produk["id"],
                                "nama": produk["nama"],
                                "qty": qty,
                                "harga": produk["harga"],
                                "subtotal": subtotal,
                            }
                        )

                    if bayar < total:
                        conn.rollback()
                        kurang = total - bayar
                        return (
                            jsonify(
                                {
                                    "error": f"Uang bayar kurang Rp {kurang:,}. Total belanja Rp {total:,}."
                                }
                            ),
                            400,
                        )

                    kembali = bayar - total
                    waktu = datetime.now()

                    cur.execute(
                        """
                        INSERT INTO transaksi (waktu, total, bayar, kembali)
                        VALUES (%s, %s, %s, %s)
                        RETURNING id
                        """,
                        (waktu, total, bayar, kembali),
                    )
                    transaksi_id = cur.fetchone()["id"]

                    for entry in resolved_items:
                        cur.execute(
                            """
                            INSERT INTO detail_transaksi (transaksi_id, produk_id, qty, harga, subtotal)
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                transaksi_id,
                                entry["produk_id"],
                                entry["qty"],
                                entry["harga"],
                                entry["subtotal"],
                            ),
                        )

                conn.commit()
                return (
                    jsonify(
                        {
                            "id": transaksi_id,
                            "waktu": waktu.strftime("%Y-%m-%d %H:%M:%S"),
                            "total": total,
                            "bayar": bayar,
                            "kembali": kembali,
                            "items": resolved_items,
                        }
                    ),
                    201,
                )
            except psycopg.Error as exc:
                conn.rollback()
                return jsonify({"error": f"Transaksi gagal (ROLLBACK): {exc}"}), 400
    except psycopg.Error as exc:
        return jsonify({"error": f"Koneksi database gagal: {exc}"}), 500


@app.route("/api/riwayat", methods=["GET"])
def list_riwayat():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    t.id,
                    TO_CHAR(t.waktu, 'YYYY-MM-DD HH24:MI:SS') AS waktu,
                    t.total,
                    t.bayar,
                    t.kembali,
                    STRING_AGG(p.nama || ' x' || d.qty || ' (Rp ' || d.subtotal || ')', ' | ' ORDER BY d.id) AS rincian,
                    SUM(d.qty)::INTEGER AS total_item
                FROM transaksi t
                JOIN detail_transaksi d ON d.transaksi_id = t.id
                JOIN produk p ON p.id = d.produk_id
                GROUP BY t.id, t.waktu, t.total, t.bayar, t.kembali
                ORDER BY t.id DESC
                """
            )
            rows = cur.fetchall()

            cur.execute(
                """
                SELECT
                    COALESCE(SUM(total), 0)::INTEGER AS total_omzet,
                    COUNT(*)::INTEGER AS jumlah_nota
                FROM transaksi
                """
            )
            summary = cur.fetchone()

            return jsonify(
                {
                    "total_omzet": summary["total_omzet"],
                    "jumlah_nota": summary["jumlah_nota"],
                    "transaksi": rows,
                }
            )


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
