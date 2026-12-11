from .models import has_successful_order


def my_orders_link(request):
    """
    show_my_orders is True for a logged-in customer who has placed an order
    that went through: Cash on Delivery, or an online payment that was paid.
    The top bar then shows the "My Orders" link on the right.

    guest_has_ordered is True for a guest with such an order: the top bar then
    shows "Create password".
    """
    user_id = request.session.get("user_id")

    if not user_id:
        return {"show_my_orders": False, "guest_has_ordered": False}

    ordered = has_successful_order(user_id)

    if request.session.get("is_guest"):
        return {"show_my_orders": False, "guest_has_ordered": ordered}

    return {"show_my_orders": ordered, "guest_has_ordered": False}
