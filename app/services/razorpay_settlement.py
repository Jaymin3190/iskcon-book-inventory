from .ledger import move_stock


def expire_pending_invoice(db, invoice, note):
    """Restore stock and mark a pending Razorpay invoice as failed.

    Returns True only when this call changed the invoice. A duplicate webhook or
    a concurrent settlement sees a non-pending invoice and gets False, so stock
    can never be restored twice.
    """
    if invoice["status"] != "pending":
        return False
    items = db.execute(
        "SELECT book_id, qty FROM invoice_items WHERE invoice_id = ?",
        (invoice["id"],),
    ).fetchall()
    for item in items:
        move_stock(
            db,
            item["book_id"],
            invoice["location_id"],
            item["qty"],
            "SALE_REVERSED",
            "invoices",
            invoice["id"],
            invoice["cashier_id"],
            note,
            commit=False,
        )
    db.execute(
        "UPDATE invoices SET status = 'failed' WHERE id = ? AND status = 'pending'",
        (invoice["id"],),
    )
    return True
