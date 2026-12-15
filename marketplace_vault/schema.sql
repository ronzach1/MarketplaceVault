CREATE TABLE IF NOT EXISTS vault_metadata (
    name TEXT PRIMARY KEY,
    value BLOB NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY CHECK (id > 0)
) STRICT;

CREATE TABLE IF NOT EXISTS reservations (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('active', 'expired', 'cancelled', 'confirmed')),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL CHECK (expires_at > created_at)
) STRICT;
CREATE INDEX IF NOT EXISTS reservations_expiring ON reservations(expires_at) WHERE state = 'active';

CREATE TABLE IF NOT EXISTS reservation_lines (
    reservation_id TEXT NOT NULL REFERENCES reservations(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (reservation_id, product_id)
) STRICT;

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    orchard_order_id INTEGER UNIQUE CHECK (orchard_order_id > 0),
    reservation_id TEXT NOT NULL UNIQUE REFERENCES reservations(id),
    created_at REAL NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS inventory (
    id TEXT PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    fingerprint BLOB NOT NULL UNIQUE CHECK (length(fingerprint) = 32),
    ciphertext BLOB NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('available', 'reserved', 'sold', 'quarantined')),
    reservation_id TEXT,
    order_id TEXT REFERENCES orders(id),
    quarantined_at REAL,
    FOREIGN KEY (reservation_id, product_id) REFERENCES reservation_lines(reservation_id, product_id),
    CHECK (
        (state = 'available' AND reservation_id IS NULL AND order_id IS NULL AND quarantined_at IS NULL) OR
        (state = 'reserved' AND reservation_id IS NOT NULL AND order_id IS NULL AND quarantined_at IS NULL) OR
        (state = 'sold' AND reservation_id IS NULL AND order_id IS NOT NULL AND quarantined_at IS NULL) OR
        (state = 'quarantined' AND reservation_id IS NULL AND order_id IS NOT NULL AND quarantined_at IS NOT NULL)
    )
) STRICT;
CREATE INDEX IF NOT EXISTS inventory_available ON inventory(product_id, id) WHERE state = 'available';
CREATE INDEX IF NOT EXISTS inventory_reservation ON inventory(reservation_id, product_id)
    WHERE state = 'reserved';
CREATE INDEX IF NOT EXISTS inventory_order ON inventory(order_id, product_id) WHERE order_id IS NOT NULL;

CREATE TRIGGER IF NOT EXISTS inventory_delivered_immutable
BEFORE UPDATE ON inventory
WHEN OLD.state IN ('sold', 'quarantined') AND (
    NEW.order_id IS NOT OLD.order_id OR NEW.state NOT IN ('sold', 'quarantined') OR
    (OLD.state = 'quarantined' AND NEW.state <> 'quarantined')
)
BEGIN
    SELECT RAISE(ABORT, 'Delivered inventory cannot be reassigned');
END;

CREATE TABLE orchard_products (
    product_id INTEGER PRIMARY KEY REFERENCES products(id),
    external_product_id INTEGER NOT NULL UNIQUE CHECK (external_product_id > 0),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1))
) STRICT;

-- Reservation lines use internal IDs. Keep the Orchard mapping stable for historical replies.
CREATE TRIGGER orchard_product_identity_immutable
BEFORE UPDATE OF product_id, external_product_id ON orchard_products
WHEN NEW.product_id IS NOT OLD.product_id OR NEW.external_product_id IS NOT OLD.external_product_id
BEGIN
    SELECT RAISE(ABORT, 'Orchard product identity is immutable');
END;
CREATE TRIGGER orchard_product_identity_no_delete
BEFORE DELETE ON orchard_products
BEGIN
    SELECT RAISE(ABORT, 'Orchard product identity is immutable');
END;

CREATE TABLE harbor_products (
    product_id INTEGER PRIMARY KEY REFERENCES products(id),
    external_product_id TEXT NOT NULL UNIQUE CHECK (length(external_product_id) > 0),
    listing_id TEXT UNIQUE CHECK (listing_id IS NULL OR length(listing_id) > 0),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    CHECK (enabled = 0 OR listing_id IS NOT NULL)
) STRICT;

-- Persist the reservation owner independently of callback metadata. Missing Harbor metadata
-- must never cause its inventory to follow the Orchard expiry policy.
ALTER TABLE reservations ADD COLUMN marketplace TEXT NOT NULL DEFAULT 'orchard'
    CHECK (marketplace IN ('orchard', 'harbor'));
CREATE TRIGGER reservation_marketplace_immutable
BEFORE UPDATE OF marketplace ON reservations
WHEN NEW.marketplace IS NOT OLD.marketplace
BEGIN
    SELECT RAISE(ABORT, 'Reservation marketplace is immutable');
END;

-- An accepted Harbor reservation is bound to exactly one local reservation.
CREATE TABLE harbor_reservations (
    external_id TEXT PRIMARY KEY CHECK (length(external_id) > 0),
    reservation_id TEXT NOT NULL UNIQUE REFERENCES reservations(id),
    request_digest BLOB NOT NULL CHECK (length(request_digest) = 32),
    request_offers TEXT NOT NULL
) STRICT;
CREATE TABLE harbor_reservation_lines (
    reservation_id TEXT NOT NULL REFERENCES harbor_reservations(reservation_id),
    product_id INTEGER NOT NULL,
    listing_id TEXT NOT NULL CHECK (length(listing_id) > 0),
    PRIMARY KEY (reservation_id, listing_id),
    UNIQUE (reservation_id, product_id),
    FOREIGN KEY (reservation_id, product_id) REFERENCES reservation_lines(reservation_id, product_id)
) STRICT;

CREATE TRIGGER orders_marketplace_insert
BEFORE INSERT ON orders
WHEN (NEW.orchard_order_id IS NULL) <> EXISTS (
    SELECT 1 FROM reservations WHERE id = NEW.reservation_id AND marketplace = 'harbor'
) OR (NEW.orchard_order_id IS NULL AND NOT EXISTS (
    SELECT 1 FROM harbor_reservations WHERE reservation_id = NEW.reservation_id
))
BEGIN
    SELECT RAISE(ABORT, 'Order and reservation marketplace mismatch');
END;
CREATE TRIGGER orders_marketplace_immutable
BEFORE UPDATE OF orchard_order_id, reservation_id ON orders
WHEN NEW.orchard_order_id IS NOT OLD.orchard_order_id OR NEW.reservation_id IS NOT OLD.reservation_id
BEGIN
    SELECT RAISE(ABORT, 'Order identity is immutable');
END;
CREATE TRIGGER harbor_reservation_no_rebind
BEFORE INSERT ON harbor_reservations
WHEN NOT EXISTS (SELECT 1 FROM reservations WHERE id = NEW.reservation_id AND marketplace = 'harbor')
BEGIN
    SELECT RAISE(ABORT, 'Cannot bind a non-Harbor reservation to Harbor');
END;
CREATE TRIGGER harbor_reservation_immutable_update
BEFORE UPDATE ON harbor_reservations
BEGIN
    SELECT RAISE(ABORT, 'Harbor reservation identity is immutable');
END;
CREATE TRIGGER harbor_reservation_immutable_delete
BEFORE DELETE ON harbor_reservations
BEGIN
    SELECT RAISE(ABORT, 'Harbor reservation identity is immutable');
END;

-- Persist terminal outcomes, including cancellation arriving before reserve.
CREATE TABLE harbor_terminal_requests (
    external_id TEXT PRIMARY KEY CHECK (length(external_id) > 0),
    reason TEXT NOT NULL CHECK (reason IN ('declined', 'cancelled')),
    request_digest BLOB CHECK (request_digest IS NULL OR length(request_digest) = 32),
    request_offers TEXT
) STRICT;
