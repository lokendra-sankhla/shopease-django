$(document).ready(function () {

    // =====================================================
    // CART PAGE
    // =====================================================

    // Only run this code on the cart page
    if (!$("#sumTotal").length) {
        return;
    }

    function money(value) {
        return "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 });
    }

    function post(url, data) {

        return fetch(url, {
            method: "POST",
            headers: {
                "Content-Type": "application/x-www-form-urlencoded",
                "X-CSRFToken": window.CSRF_TOKEN
            },
            body: new URLSearchParams(data || {})
        }).then(function (response) {
            return response.json();
        });
    }

    // Put the new totals in the summary box and the sidebar badge
    function showSummary(summary, cartCount) {

        $("#sumCount").text(summary.count);
        $("#sumSubtotal").text(money(summary.subtotal));
        $("#sumSavings").text(money(summary.savings));
        $("#sumTotal").text(money(summary.total));
        $("#sumDelivery").text(summary.delivery > 0 ? money(summary.delivery) : "Free");

        $("#sumSavingsRow").toggleClass("d-none", summary.savings <= 0);

        $("#freeDeliveryRemaining").text(money(summary.free_delivery_remaining));
        $("#freeDeliveryNote").toggleClass("d-none", summary.free_delivery_remaining <= 0);

        $(".cart-badge").text(cartCount);
        $(".cart-nav-item").toggleClass("d-none", !cartCount);
    }

    // ---------- Change the quantity (+, - or typing it) ----------
    // One function for all three, so the checks are the same everywhere
    function changeQuantity(line, wanted) {

        const input = line.find(".cart-qty-input");
        const max = parseInt(line.attr("data-max"), 10);
        const last = parseInt(input.attr("data-last"), 10);

        // Not a whole number of 1 or more: go back to the old value
        if (!Number.isInteger(wanted) || wanted < 1) {
            input.val(last);
            showToast("info", "Enter a quantity of 1 or more. Use the bin to remove the item.");
            return;
        }

        // More than allowed: use the most that is allowed
        if (wanted > max) {
            wanted = max;
            input.val(max);
            showToast("warning", "Only " + max + " can be bought of this item.");
        }

        // Nothing changed
        if (wanted === last) {
            input.val(last);
            return;
        }

        // One request per line at a time
        if (line.data("busy")) {
            return;
        }

        line.data("busy", true);
        line.find(".cart-qty-btn, .cart-qty-input").prop("disabled", true);

        if (window.showLoader) {
            window.showLoader();
        }

        post(input.attr("data-url"), { quantity: wanted })
            .then(function (data) {

                if (!data.ok) {
                    input.val(last);
                    showToast("error", data.error || "Unable to change the quantity.");
                    return;
                }

                input.val(data.quantity).attr("data-last", data.quantity);
                line.find(".cart-line-total").text(money(data.line_total));
                line.find(".cart-max-note").toggleClass("d-none", data.quantity < max);

                if (data.message) {
                    showToast("warning", data.message);
                }

                showSummary(data.summary, data.cart_count);
            })
            .catch(function () {
                input.val(last);
                showToast("error", "An error occurred. Please try again.");
            })
            .finally(function () {
                line.data("busy", false);
                line.find(".cart-qty-btn, .cart-qty-input").prop("disabled", false);

                if (window.hideLoader) {
                    window.hideLoader();
                }
            });
    }

    // - and +
    $(document).on("click", ".cart-qty-btn", function () {

        const line = $(this).closest(".cart-line");
        const input = line.find(".cart-qty-input");
        const current = parseInt(input.val(), 10);
        const step = parseInt($(this).attr("data-step"), 10);

        // A half-typed or empty box counts from the last saved number
        const base = Number.isInteger(current) ? current : parseInt(input.attr("data-last"), 10);

        changeQuantity(line, base + step);
    });

    // Typing: only digits are kept
    $(document).on("input", ".cart-qty-input", function () {
        this.value = this.value.replace(/[^0-9]/g, "");
    });

    // Enter or leaving the box saves it
    $(document).on("keydown", ".cart-qty-input", function (event) {
        if (event.key === "Enter") {
            event.preventDefault();
            this.blur();
        }
    });

    $(document).on("change", ".cart-qty-input", function () {
        const text = $(this).val().trim();

        changeQuantity($(this).closest(".cart-line"), /^[0-9]+$/.test(text) ? parseInt(text, 10) : NaN);
    });

    // ---------- Remove and Move to wishlist ----------
    function removeLine(button, successText) {

        const line = button.closest(".cart-line");

        button.prop("disabled", true);

        post(button.attr("data-url"))
            .then(function (data) {

                if (!data.ok) {
                    button.prop("disabled", false);
                    Swal.fire("Cart", data.error || "Something went wrong.", "info");
                    return;
                }

                // Last item gone: show the empty cart page (the toast is kept through the reload)
                if (data.empty) {
                    reloadWithToast("error", successText);
                    return;
                }

                showToast("error", successText);

                line.remove();
                showSummary(data.summary, data.cart_count);
            })
            .catch(function () {
                button.prop("disabled", false);
                showToast("error", "An error occurred. Please try again.");
            });
    }

    // Removing asks first
    $(document).on("click", ".cart-remove-btn", function () {

        const button = $(this);
        const name = button.closest(".cart-line").find("a.fw-semibold").first().text().trim();

        Swal.fire({
            title: "Remove this item?",
            text: name
                ? name + " will be removed from your cart."
                : "This item will be removed from your cart.",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#dc3545",
            cancelButtonColor: "#6c757d",
            confirmButtonText: "Yes, remove",
            cancelButtonText: "Keep it"
        }).then(function (result) {

            if (result.isConfirmed) {
                removeLine(button, "Item removed from your cart.");
            }
        });
    });

    // Heart: add the product to the wishlist or take it out again.
    // The cart row, the quantity and the totals are not touched.
    $(document).on("click", ".cart-wishlist-btn", function () {

        const button = $(this);

        if (button.prop("disabled")) {
            return;
        }

        button.prop("disabled", true);

        post(button.attr("data-url"))
            .then(function (data) {

                if (!data.ok) {
                    showToast("error", data.error || "Unable to update your wishlist.");
                    return;
                }

                const icon = button.find("i");

                icon.toggleClass("fa-heart text-danger", data.in_wishlist)
                    .toggleClass("fa-heart-o", !data.in_wishlist);

                button.attr("aria-pressed", data.in_wishlist ? "true" : "false")
                    .attr("title", data.in_wishlist ? "Remove from wishlist" : "Add to wishlist");

                showToast(data.in_wishlist ? "success" : "error", data.in_wishlist ? "Added to your wishlist." : "Removed from your wishlist.");
            })
            .catch(function () {
                showToast("error", "An error occurred. Please try again.");
            })
            .finally(function () {
                button.prop("disabled", false);
            });
    });
});
