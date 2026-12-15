"""Read-only inventory counts from a consistent database snapshot."""


def stock_rows(db, now):
    """Include expired Orchard holds in availability. Overdue Harbor holds stay reserved."""
    state = db.execute('SELECT maintenance, recovery_locked FROM operational_state WHERE id=1').fetchone()
    if state is None:
        raise ValueError('Missing operational state')
    rows = db.execute('''SELECT p.id AS product_id,
        g.external_product_id AS orchard_id, g.enabled AS orchard_enabled,
        k.external_product_id AS harbor_product_id, k.listing_id AS harbor_listing_id,
        k.enabled AS harbor_enabled,
        (SELECT count(*) FROM inventory i LEFT JOIN reservations r ON r.id=i.reservation_id
          WHERE i.product_id=p.id AND (i.state='available' OR (i.state='reserved'
            AND r.state='active' AND r.marketplace='orchard' AND r.expires_at<=:now))) AS available,
        (SELECT count(*) FROM inventory i JOIN reservations r ON r.id=i.reservation_id
          WHERE i.product_id=p.id AND i.state='reserved' AND r.state='active'
            AND r.marketplace='orchard' AND r.expires_at>:now) AS reserved_orchard,
        (SELECT count(*) FROM inventory i JOIN reservations r ON r.id=i.reservation_id
          WHERE i.product_id=p.id AND i.state='reserved' AND r.state='active'
            AND r.marketplace='harbor') AS reserved_harbor,
        (SELECT count(*) FROM inventory i JOIN reservations r ON r.id=i.reservation_id
          WHERE i.product_id=p.id AND i.state='reserved' AND r.state='active'
            AND r.marketplace='harbor' AND r.expires_at<=:now) AS overdue_harbor,
        (SELECT count(*) FROM inventory i WHERE i.product_id=p.id AND i.state='sold') AS sold,
        (SELECT count(*) FROM inventory i WHERE i.product_id=p.id AND i.state='quarantined') AS quarantined
        FROM products p LEFT JOIN orchard_products g ON g.product_id=p.id
        LEFT JOIN harbor_products k ON k.product_id=p.id ORDER BY p.id''', {'now': now})
    blocked = bool(state[0] or state[1])
    return {'observed_at': now, 'blocked': blocked,
            'products': [dict(row, blocked=blocked) for row in rows]}
