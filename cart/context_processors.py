from .utils import count_cart_items


def cart_count(request):
    """The number in the cart badge of the sidebar."""
    return {"cart_count": count_cart_items(request)}
