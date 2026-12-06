-- Skema PostgreSQL: Warung Kang Dul 24 Jam
-- Bisa dijalankan langsung di psql atau pgAdmin (Query Tool)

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
