"""Cash positions between a distributor, the zone leader and the temple.

A cash bill moves through three stages:

* The distributor holds the customer's cash. It is due to the zone leader until
  the zone leader records receiving it.
* The zone leader holds the cash and has to hand it over to the temple.
* The temple holds the cash.

Cash received by the temple (temple admin or super admin) is already with the
temple, even when the bill is later attributed to a distributor for sales
reporting.
"""

ZONE_CASH_ROLES = ("zone_admin", "distributor")
TEMPLE_CASH_ROLES = ("temple", "super_admin")


def temple_cash_subquery(invoice: str = "i", payment: str = "p", receiver: str = "rp") -> str:
    """A scalar SQL subquery for the cash on an invoice the temple took itself.

    This is the mirror of :func:`zone_cash_subquery`: cash received at billing
    by the temple or a super admin, which is already with the temple.
    """
    return (
        f"COALESCE((SELECT SUM({payment}.amount) "
        f"FROM invoice_payments {payment} "
        f"JOIN users {receiver} ON {receiver}.id = "
        f"COALESCE({payment}.received_by, {invoice}.cashier_id) "
        f"WHERE {payment}.invoice_id = {invoice}.id "
        f"AND {payment}.method = 'cash' "
        f"AND {receiver}.role IN ('temple','super_admin')),0)"
    )


def distributor_collected_subquery(
    invoice: str = "i", payment: str = "p", receiver: str = "rp"
) -> str:
    """Cash on a bill that the distributor collected from the customer.

    Every cash bill credited to a distributor starts as the distributor's cash,
    even when a zone leader rang it and took the money at billing. The
    distributor only owes it to the zone once the leader records receiving it
    (see :func:`distributor_cash_receipts_subquery`). Cash taken by the temple
    or a super admin stays temple cash (see :func:`temple_cash_subquery`).

    Two exceptions keep older bills honest:

    * A bill whose cash the zone already handed over before distributor cash
      was tracked keeps that cash with the zone (see
      :func:`legacy_zone_handover_subquery`), so a settled or part-settled bill
      does not jump back to Due to zone.
    * A credit bill's money that the zone collects later already belongs to the
      zone.
    """
    return (
        f"COALESCE((SELECT SUM({payment}.amount) "
        f"FROM invoice_payments {payment} "
        f"JOIN users {receiver} ON {receiver}.id = "
        f"COALESCE({payment}.received_by, {invoice}.cashier_id) "
        f"WHERE {payment}.invoice_id = {invoice}.id "
        f"AND {payment}.method = 'cash' "
        f"AND ({receiver}.role = 'distributor' "
        f"OR ({receiver}.role = 'zone_admin' "
        f"AND {distributor_bill_condition(invoice)} "
        f"AND NOT {legacy_zone_handover_subquery(invoice)}))),0)"
    )


def leader_collected_subquery(
    invoice: str = "i", payment: str = "p", receiver: str = "rp"
) -> str:
    """Cash on a bill the zone leader collected for a walk-in sale.

    Cash on a cash bill credited to a distributor is never the zone's until the
    leader records receiving it from the distributor, so it is excluded here
    even when the leader rang the bill and took the money at billing. A bill
    whose cash the zone already handed over before distributor cash was tracked
    is different: that cash has always been the zone's, so it still counts.
    Money the zone collects from a credit bill is already its own too.
    """
    return (
        f"COALESCE((SELECT SUM({payment}.amount) "
        f"FROM invoice_payments {payment} "
        f"JOIN users {receiver} ON {receiver}.id = "
        f"COALESCE({payment}.received_by, {invoice}.cashier_id) "
        f"WHERE {payment}.invoice_id = {invoice}.id "
        f"AND {payment}.method = 'cash' "
        f"AND {receiver}.role = 'zone_admin' "
        f"AND NOT ({distributor_bill_condition(invoice)} "
        f"AND NOT {legacy_zone_handover_subquery(invoice)})),0)"
    )


def distributor_bill_condition(invoice: str = "i") -> str:
    """True for a cash bill that is credited to a distributor."""
    return (
        f"({invoice}.distributor_id IS NOT NULL "
        f"AND {invoice}.payment_mode = 'cash')"
    )


def distributor_cash_receipts_subquery(invoice: str = "i") -> str:
    """Cash the zone leader has already received from the distributor."""
    return (
        f"COALESCE((SELECT SUM(d.amount) FROM distributor_cash_receipts d "
        f"WHERE d.invoice_id = {invoice}.id),0)"
    )


def cash_handed_over_subquery(invoice: str = "i", item: str = "dci") -> str:
    """Cash on a bill already included in a Payment In receipt."""
    return (
        f"COALESCE((SELECT SUM({item}.amount) FROM cash_submission_items {item} "
        f"WHERE {item}.invoice_id = {invoice}.id),0)"
    )


def legacy_zone_handover_subquery(invoice: str = "i") -> str:
    """True when a handover was recorded before distributor cash was tracked.

    Older Payment In receipts were made against the whole bill while the zone
    was holding all of its cash, so they never had a Receive cash step first.
    That cash belongs to the zone and must stay there, otherwise a bill that was
    already handed over would reappear as Due to zone. Handovers made since are
    always preceded by a Receive cash receipt, so they still follow the
    distributor first.
    """
    return (
        f"({cash_handed_over_subquery(invoice)} > 0 "
        f"AND {distributor_cash_receipts_subquery(invoice)} = 0)"
    )


def zone_cash_subquery(invoice: str = "i", payment: str = "p", receiver: str = "rp") -> str:
    """A scalar SQL subquery for the cash on an invoice that is with the zone.

    This is cash the zone leader took, plus cash already received from the
    distributor. Old payments written before ``received_by`` was recorded fall
    back to the bill's cashier, which is who took the money at billing.
    """
    return (
        f"({leader_collected_subquery(invoice, payment, receiver)}"
        f" + {distributor_cash_receipts_subquery(invoice)})"
    )


def zone_cash_remittable_subquery(
    invoice: str = "i", payment: str = "p", receiver: str = "rp"
) -> str:
    """Cash with the zone that has not been handed over to the temple yet."""
    return (
        f"MAX(0, {zone_cash_subquery(invoice, payment, receiver)}"
        f" - {cash_handed_over_subquery(invoice)})"
    )


def distributor_cash_subquery(invoice: str = "i", payment: str = "p", receiver: str = "rp") -> str:
    """Cash on a distributor bill that is still with the distributor.

    It is due to the zone leader until it is recorded as received. Handovers
    made before distributor cash was tracked were recorded against the whole
    bill, so they are allocated to the zone leader's own cash first; whatever
    is left settles the distributor's part and stops old bills reappearing as
    due.
    """
    collected = distributor_collected_subquery(invoice, payment, receiver)
    receipts = distributor_cash_receipts_subquery(invoice)
    handed_over = cash_handed_over_subquery(invoice)
    # A handover first empties the zone's own cash (leader cash + cash already
    # received from the distributor); only a handover larger than that can have
    # covered distributor-held cash.
    zone_cash = zone_cash_subquery(invoice, payment, receiver)
    excess_handover = f"MAX(0, {handed_over} - {zone_cash})"
    return f"MAX(0, {collected} - {receipts} - {excess_handover})"
