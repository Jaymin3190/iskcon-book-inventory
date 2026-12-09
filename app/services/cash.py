"""Cash that the zone team holds and still has to hand over to the temple.

A cash payment belongs to the zone only when the person who received it is a
zone leader or a distributor. Cash received by the temple (temple admin or
super admin) is already with the temple, even when the bill is later attributed
to a distributor for sales reporting.
"""

ZONE_CASH_ROLES = ("zone_admin", "distributor")


def zone_cash_subquery(invoice: str = "i", payment: str = "p", receiver: str = "rp") -> str:
    """A scalar SQL subquery for the cash on an invoice that is with the zone.

    Old payments written before ``received_by`` was recorded fall back to the
    bill's cashier, which is who took the money at billing.
    """
    return (
        f"COALESCE((SELECT SUM({payment}.amount) "
        f"FROM invoice_payments {payment} "
        f"JOIN users {receiver} ON {receiver}.id = "
        f"COALESCE({payment}.received_by, {invoice}.cashier_id) "
        f"WHERE {payment}.invoice_id = {invoice}.id "
        f"AND {payment}.method = 'cash' "
        f"AND {receiver}.role IN ('zone_admin','distributor')),0)"
    )
