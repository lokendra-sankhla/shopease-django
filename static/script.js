// =====================================================
// SHARED JAVASCRIPT
// Loaded from base.html, so it runs on every page.
// =====================================================

// Mobile number fields accept digits only (typing, pasting, autofill), max 10
document.addEventListener("input", function (event) {

    const field = event.target;

    if (field.matches && field.matches("input[name=phone]")) {
        const clean = field.value.replace(/\D/g, "").slice(0, 10);

        if (field.value !== clean) {
            field.value = clean;
        }
    }
});

// =====================================================
// RESPONSIVE DATATABLES
// The chosen columns (S.No., the name column and the Actions buttons) are always
// in the row. The other columns show on tablets and computers (768px and wider);
// on a phone they are inside the green "+" / red "-" button of the row.
//   responsive: DT_RESPONSIVE,
//   columnDefs: [ ...your own, ...responsiveColumns([0, 2], 7) ]   // visible columns, total columns
// =====================================================
const DT_RESPONSIVE = { details: { type: "inline", target: 0 } };

// Every table starts with 100 rows per page (the "Show" box still offers 10, 25, 50 and 100).
// A table can still set its own pageLength.
if (window.jQuery && jQuery.fn.dataTable) {
    jQuery.extend(true, jQuery.fn.dataTable.defaults, {
        pageLength: 100,
        lengthMenu: [10, 25, 50, 100]
    });
}

function responsiveColumns(visible, total) {

    const hidden = [];

    for (let i = 0; i < total; i++) {
        if (visible.indexOf(i) === -1) {
            hidden.push(i);
        }
    }

    // "all" = always shown, "min-tablet-p" = shown from 768px up
    return [
        { className: "all", targets: visible },
        { className: "min-tablet-p", targets: hidden }
    ];
}

// How long a toast stays, in milliseconds (1000 = 1 second)
const TOAST_TIME = 3000;          // green, blue, orange
const TOAST_TIME_RED = 3000;      // red (removed / deleted / errors): change this one

// Small message in the bottom-right corner
function showToast(icon, title) {

    Swal.fire({
        toast: true,
        position: "bottom-end",
        icon: icon,
        title: title,
        customClass: { popup: "toast-" + icon },
        showConfirmButton: false,
        timer: icon === "error" ? TOAST_TIME_RED : TOAST_TIME,
        timerProgressBar: true,
        // Hovering the toast pauses the timer, so it can be read in peace
        didOpen: function (toast) {
            toast.addEventListener("mouseenter", Swal.stopTimer);
            toast.addEventListener("mouseleave", Swal.resumeTimer);
        }
    });
}

// Reload the page but keep the toast: a reload would cut the toast short, so the
// message is saved and shown again, with a full timer, once the new page is ready.
function reloadWithToast(icon, title) {

    try {
        sessionStorage.setItem("pendingToast", JSON.stringify({ icon: icon, title: title }));
    } catch (e) { /* storage blocked: the reload just shows no toast */ }

    window.location.reload();
}

document.addEventListener("DOMContentLoaded", function () {

    try {
        const saved = sessionStorage.getItem("pendingToast");

        if (saved) {
            sessionStorage.removeItem("pendingToast");
            const toast = JSON.parse(saved);
            showToast(toast.icon, toast.title);
        }
    } catch (e) { /* nothing saved */ }
});


// =====================================================
// "VIEW CART" BAR AFTER ADDING AN ITEM (phones only)
// On a phone the Cart link is inside the closed menu, so after adding an item a
// slim bar slides up at the bottom, where the thumb is:  "View cart (2) >"
// It stays (also on the next pages) until the cart is opened.
// =====================================================

const CART_BAR_KEY = "cartBar";

function isPhoneScreen() {
    return window.matchMedia("(max-width: 767.98px)").matches;
}

function cartBarLink() {
    return document.querySelector(".cart-nav-item a");
}

// The cart and the checkout pages are where the bar leads to, so it is not shown there
function onCartPages() {

    const link = cartBarLink();
    const path = window.location.pathname;

    return path.indexOf("/checkout") !== -1 || (link && path.indexOf(link.pathname) === 0);
}

function forgetCartBar() {
    try { sessionStorage.removeItem(CART_BAR_KEY); } catch (e) {}
}

function hideCartBar() {

    const bar = document.getElementById("cartBar");

    if (bar) {
        bar.classList.remove("show");
    }

    document.body.classList.remove("has-cart-bar");
}

function showCartBar(count, subtotal) {

    const link = cartBarLink();

    if (!link || !count || onCartPages()) {
        return false;
    }

    let bar = document.getElementById("cartBar");

    if (!bar) {
        bar = document.createElement("a");
        bar.id = "cartBar";
        bar.className = "cart-bar";
        bar.setAttribute("role", "status");
        bar.setAttribute("aria-live", "polite");
        // "View cart" with the number of products in a pill (same look as the top bar). No price.
        bar.innerHTML =
            '<span class="cart-bar-action"><i class="fa fa-shopping-cart" aria-hidden="true"></i>' +
            'View cart <span class="cart-bar-count"></span> <i class="fa fa-angle-right" aria-hidden="true"></i></span>';

        // Opening the cart is what makes the bar go away
        bar.addEventListener("click", forgetCartBar);
        document.body.appendChild(bar);
    }

    bar.href = link.href;
    bar.querySelector(".cart-bar-count").textContent = count;
    bar.setAttribute("aria-label", "View cart, " + count + (count === 1 ? " item" : " items"));

    // Show it, and keep the page content from hiding behind it
    document.body.classList.add("has-cart-bar");
    bar.classList.add("show");

    try { sessionStorage.setItem(CART_BAR_KEY, JSON.stringify({ subtotal: subtotal })); } catch (e) {}

    return true;
}

// A new page: bring the bar back if the cart has not been opened since the last add
document.addEventListener("DOMContentLoaded", function () {

    if (onCartPages()) {
        forgetCartBar();
        return;
    }

    let saved = null;

    try { saved = JSON.parse(sessionStorage.getItem(CART_BAR_KEY)); } catch (e) {}

    const badge = document.querySelector(".cart-badge");
    const count = badge ? parseInt(badge.textContent, 10) : 0;

    if (saved && count) {
        showCartBar(count, saved.subtotal);
    }
});


// =====================================================
// SIDEBAR CATEGORIES: + / - ICON
// The Bootstrap collapse opens and closes the list,
// this only switches the icon on the button.
// =====================================================

function switchCategoryIcon(event) {

    // Only the list itself (the event also comes up from lists inside it)
    if (!event.target.classList.contains("category-collapse")) {
        return;
    }

    const button = document.querySelector('[data-bs-target="#' + event.target.id + '"]');

    if (!button) {
        return;
    }

    const icon = button.querySelector("i");
    const isOpening = event.type === "show.bs.collapse";

    icon.classList.toggle("fa-minus", isOpening);
    icon.classList.toggle("fa-plus", !isOpening);
}

document.addEventListener("show.bs.collapse", switchCategoryIcon);
document.addEventListener("hide.bs.collapse", switchCategoryIcon);


// =====================================================
// SIDEBAR CATEGORIES: + / - BUTTON
// "+"  opens the subcategories.
// "-"  closes them (and everything open inside them). If the visitor is
//      on a page inside that category, it moves up to the category itself.
// =====================================================

function toggleCategory(button) {

    const panel = document.querySelector(button.getAttribute("data-bs-target"));

    if (!panel) {
        return;
    }

    const collapse = bootstrap.Collapse.getOrCreateInstance(panel, { toggle: false });

    if (!panel.classList.contains("show")) {
        collapse.show();
        return;
    }

    // Close this category and every subcategory list open inside it
    panel.querySelectorAll(".category-collapse.show").forEach(function (inner) {
        bootstrap.Collapse.getOrCreateInstance(inner, { toggle: false }).hide();
    });

    collapse.hide();

    // The visitor is deeper inside this category: move up to the category
    const link = button.parentElement.querySelector("a.cat-link");

    if (link && panel.querySelector(".cat-row.current, .cat-row.in-path")) {

        try {
            sessionStorage.setItem("collapseCategory", panel.id);   // keep it closed after the move
        } catch (error) {}

        window.location.href = link.href;
    }
}

document.addEventListener("click", function (event) {

    const button = event.target.closest(".cat-toggle");

    if (button) {
        toggleCategory(button);
    }
});

document.addEventListener("keydown", function (event) {

    const button = event.target.closest && event.target.closest(".cat-toggle");

    if (button && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        toggleCategory(button);
    }
});

// After moving up to a category, show it closed (as the "-" button asked)
document.addEventListener("DOMContentLoaded", function () {

    let id = null;

    try {
        id = sessionStorage.getItem("collapseCategory");
        sessionStorage.removeItem("collapseCategory");
    } catch (error) {}

    const panel = id ? document.getElementById(id) : null;

    if (!panel) {
        return;
    }

    panel.classList.remove("show");

    const button = document.querySelector('[data-bs-target="#' + id + '"]');

    if (button) {
        button.setAttribute("aria-expanded", "false");
        button.querySelector("i").classList.replace("fa-minus", "fa-plus");
    }
});


// =====================================================
// LIGHTBOX (product images)
// Card image: button.lightbox-trigger with data-lightbox-src / -title
// Product page: the main image (.lightbox-main) opens every thumbnail
// Closes with the X button, a click outside the image, or Esc
// =====================================================

document.addEventListener("DOMContentLoaded", function () {

    const box = document.getElementById("lightbox");

    if (!box) {
        return;
    }

    const image = box.querySelector(".lb-img");
    const caption = box.querySelector(".lb-caption");

    let items = [];
    let index = 0;
    let lastFocus = null;

    function render() {

        const item = items[index];

        image.src = item.src;
        image.alt = item.title || "";

        caption.textContent = item.title
            ? item.title + (items.length > 1 ? "  (" + (index + 1) + " / " + items.length + ")" : "")
            : "";

        box.classList.toggle("lb-single", items.length < 2);
    }

    function openBox(list, start) {

        items = list;
        index = start || 0;
        lastFocus = document.activeElement;

        render();
        box.classList.add("open");
        box.setAttribute("aria-hidden", "false");
        box.querySelector(".lb-close").focus();
    }

    function closeBox() {

        box.classList.remove("open");
        box.setAttribute("aria-hidden", "true");
        image.removeAttribute("src");

        if (lastFocus && lastFocus.focus) {
            lastFocus.focus();
        }
    }

    function step(direction) {

        if (items.length < 2) {
            return;
        }

        index = (index + direction + items.length) % items.length;
        render();
    }

    document.addEventListener("click", function (event) {

        const trigger = event.target.closest(".lightbox-trigger");

        if (trigger) {
            const title = trigger.dataset.lightboxTitle;
            const gallery = (trigger.dataset.lightboxGallery || "").split("|").filter(Boolean);

            // Admin product list: the thumbnail opens all images of that product
            if (gallery.length > 1) {
                const list = gallery.map(function (src) { return { src: src, title: title }; });
                const start = Math.max(0, gallery.indexOf(trigger.dataset.lightboxSrc));
                openBox(list, start);
            } else {
                openBox([{ src: trigger.dataset.lightboxSrc, title: title }], 0);
            }
            return;
        }

        const main = event.target.closest(".lightbox-main");

        if (main) {

            const thumbs = Array.from(document.querySelectorAll("img.thumb-image"));

            const list = thumbs.length
                ? thumbs.map(function (thumb) { return { src: thumb.src, title: main.alt }; })
                : [{ src: main.src, title: main.alt }];

            const start = Math.max(0, list.findIndex(function (item) { return item.src === main.src; }));

            openBox(list, start);
            return;
        }

        if (!box.classList.contains("open")) {
            return;
        }

        if (event.target === box || event.target.closest("[data-lb='close']")) {
            closeBox();
        } else if (event.target.closest("[data-lb='prev']")) {
            step(-1);
        } else if (event.target.closest("[data-lb='next']")) {
            step(1);
        }
    });

    document.addEventListener("keydown", function (event) {

        if (!box.classList.contains("open")) {
            return;
        }

        if (event.key === "Escape") {
            closeBox();
        } else if (event.key === "ArrowLeft") {
            step(-1);
        } else if (event.key === "ArrowRight") {
            step(1);
        }
    });
});


// =====================================================
// FULL SCREEN BUTTON (top bar)
// =====================================================

function syncFullscreenButton() {

    const button = document.getElementById("fullscreenBtn");

    if (!button) {
        return;
    }

    const isFull = !!document.fullscreenElement;

    button.querySelector("i").className = "fa " + (isFull ? "fa-compress" : "fa-expand");
    button.title = isFull ? "Exit full screen" : "Full screen";
}

document.addEventListener("click", function (event) {

    if (!event.target.closest("#fullscreenBtn")) {
        return;
    }

    if (document.fullscreenElement) {
        document.exitFullscreen();
    } else if (document.documentElement.requestFullscreen) {
        document.documentElement.requestFullscreen().catch(function () {});
    }
});

document.addEventListener("fullscreenchange", syncFullscreenButton);

document.addEventListener("DOMContentLoaded", function () {

    const button = document.getElementById("fullscreenBtn");

    // Some browsers (for example iPhone Safari) have no full screen
    if (button && !document.fullscreenEnabled) {
        button.classList.add("d-none");
    }
});


// =====================================================
// SHARE BUTTONS (product page)
// Facebook: real share link. Instagram has no web share link, so on a
// phone the share sheet opens; on a computer the link is copied and
// Instagram opens. Copy link: copies the page address.
// =====================================================

function copyText(text) {

    if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text);
    }

    return new Promise(function (resolve, reject) {

        const box = document.createElement("textarea");

        box.value = text;
        box.style.position = "fixed";
        box.style.opacity = "0";
        document.body.appendChild(box);
        box.select();

        try {
            document.execCommand("copy") ? resolve() : reject();
        } catch (error) {
            reject(error);
        }

        document.body.removeChild(box);
    });
}

document.addEventListener("click", function (event) {

    const toggle = event.target.closest(".share-main");

    // The top button hides / shows the other share buttons
    if (toggle) {
        const closed = toggle.closest(".share-float").classList.toggle("closed");
        toggle.setAttribute("aria-expanded", closed ? "false" : "true");
        return;
    }

    const action = event.target.closest("[data-share]");

    if (!action) {
        return;
    }

    // The short link (/p/<code>/) when the product has one, otherwise the page address
    const box = action.closest(".share-float");
    const url = window.location.origin + (box.dataset.sharePath || window.location.pathname);
    const title = box.dataset.title || document.title;
    const kind = action.dataset.share;

    if (kind === "facebook") {

        window.open(
            "https://www.facebook.com/sharer/sharer.php?u=" + encodeURIComponent(url),
            "_blank", "noopener,width=600,height=500"
        );

    } else if (kind === "instagram") {

        if (navigator.share && /Android|iPhone|iPad/i.test(navigator.userAgent)) {
            navigator.share({ title: title, url: url }).catch(function () {});
            return;
        }

        window.open("https://www.instagram.com/", "_blank", "noopener");

        copyText(url)
            .then(function () { showToast("success", "Link copied. Paste it in Instagram."); })
            .catch(function () { showToast("error", "Could not copy the link."); });

    } else if (kind === "copy") {

        copyText(url)
            .then(function () { showToast("success", "Link copied."); })
            .catch(function () { showToast("error", "Could not copy the link."); });
    }
});


// The share buttons start open on every screen (phones too).
// The top button still hides / shows them when tapped.


// =====================================================
// RELATED PRODUCTS SLIDER
// Moves slowly and keeps looping; CSS pauses it on hover.
// Without JavaScript it is a normal row you can scroll.
// =====================================================

document.addEventListener("DOMContentLoaded", function () {

    document.querySelectorAll(".related-slider").forEach(function (slider) {

        const track = slider.querySelector(".related-track");
        const group = slider.querySelector(".related-group");

        if (!track || !group || !group.children.length) {
            return;
        }

        // Enough cards to fill the width, so there is no empty gap while it moves
        const original = Array.from(group.children);
        let guard = 0;

        while (group.offsetWidth < slider.clientWidth && guard < 10) {
            original.forEach(function (card) {
                group.appendChild(card.cloneNode(true));
            });
            guard++;
        }

        // A second copy makes the loop seamless (the CSS moves by half the track)
        const copy = group.cloneNode(true);
        copy.setAttribute("aria-hidden", "true");
        track.appendChild(copy);

        slider.style.setProperty("--slide-time", (group.children.length * 2) + "s");
        slider.classList.add("is-ready");
    });
});


$(document).ready(function () {

    // =====================================================
    // LOGOUT CONFIRMATION
    // =====================================================

    $("#logoutBtn").on("click", function () {

        Swal.fire({
            title: "Logout?",
            text: "Are you sure you want to logout?",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#0d6efd",
            cancelButtonColor: "#dc3545",
            confirmButtonText: "Yes, logout",
            cancelButtonText: "Cancel"
        }).then(function (result) {

            if (result.isConfirmed) {
                $("#logoutForm")[0].submit();
            }
        });
    });


    // =====================================================
    // DELETE CONFIRMATION
    // Button:  class="delete-btn" data-name="Item name"
    // Form:    class="delete-form" in the same table cell
    // =====================================================

    // "document" is used so it also works for DataTable rows
    $(document).on("click", ".delete-btn", function () {

        const button = $(this);
        const form = button.closest("td").find(".delete-form");
        const name = button.attr("data-name") || "this item";

        Swal.fire({
            title: "Delete?",
            text: 'Are you sure you want to delete "' + name + '"?',
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#dc3545",
            cancelButtonColor: "#6c757d",
            confirmButtonText: "Yes, delete",
            cancelButtonText: "Cancel"
        }).then(function (result) {

            if (result.isConfirmed) {
                form[0].submit();
            }
        });
    });


    // =====================================================
    // ADD TO CART
    // Button: class="add-to-cart-btn" data-url="..." data-variant="variant id"
    // Optional: data-qty-input="#qtyInput" takes the quantity from that field
    // =====================================================

    $(document).on("click", ".add-to-cart-btn", function () {

        const button = $(this);
        const variantId = button.attr("data-variant");

        if (!variantId) {
            return;
        }

        let quantity = 1;

        if (button.attr("data-qty-input")) {
            quantity = parseInt($(button.attr("data-qty-input")).val(), 10) || 1;
        }

        button.prop("disabled", true);

        fetch(button.attr("data-url"), {
            method: "POST",
            headers: {
                "Content-Type": "application/x-www-form-urlencoded",
                "X-CSRFToken": window.CSRF_TOKEN
            },
            body: new URLSearchParams({ variant_id: variantId, quantity: quantity })
        })
        .then(function (response) {
            return response.json();
        })
        .then(function (data) {

            if (!data.ok) {
                showToast("error", data.error || "Unable to add to the cart.");
                return;
            }

            $(".cart-badge").text(data.cart_count);
            $(".cart-nav-item").toggleClass("d-none", !data.cart_count);

            // Phones: the "View cart" bar at the bottom (it also shows the total).
            // Computers have the Cart link in the top bar, so they keep the normal message.
            if (isPhoneScreen() && showCartBar(data.cart_count, data.subtotal)) {

                // The bar already says "added"; only a warning ("only 2 available") still needs saying
                if (data.message !== "Added to your cart.") {
                    showToast("warning", data.message);
                }

            } else {
                showToast("success", data.message);
            }
        })
        .catch(function () {
            showToast("error", "An error occurred. Please try again.");
        })
        .finally(function () {
            button.prop("disabled", false);
        });
    });


    // =====================================================
    // WISHLIST HEART
    // Button: class="wishlist-btn" data-url="..."
    // data-remove-card="1" removes the product card when it is un-hearted
    // =====================================================

    $(document).on("click", ".wishlist-btn", function () {

        const button = $(this);

        button.prop("disabled", true);

        fetch(button.attr("data-url"), {
            method: "POST",
            headers: { "X-CSRFToken": window.CSRF_TOKEN }
        })
        .then(function (response) {
            return response.json();
        })
        .then(function (data) {

            if (!data.ok) {
                Swal.fire("Wishlist", data.error || "Unable to update the wishlist.", "info");
                return;
            }

            const icon = button.find("i");

            if (data.in_wishlist) {
                icon.removeClass("fa-heart-o").addClass("fa-heart text-danger");
                showToast("success", "Added to your wishlist.");
            } else {
                icon.removeClass("fa-heart text-danger").addClass("fa-heart-o");
                showToast("error", "Removed from your wishlist.");

                if (button.attr("data-remove-card") === "1") {
                    button.closest(".product-col").remove();
                }
            }
        })
        .catch(function () {
            Swal.fire("Error", "An error occurred. Please try again.", "error");
        })
        .finally(function () {
            button.prop("disabled", false);
        });
    });


    // =====================================================
    // WISHLIST PAGE: remove a row
    // Button: class="wishlist-remove-btn" data-url="..." (only removes, never adds)
    // =====================================================

    $(document).on("click", ".wishlist-remove-btn", function () {

        const button = $(this);

        if (button.prop("disabled")) {
            return;
        }

        button.prop("disabled", true);

        fetch(button.attr("data-url"), {
            method: "POST",
            headers: { "X-CSRFToken": window.CSRF_TOKEN }
        })
        .then(function (response) {
            return response.json();
        })
        .then(function (data) {

            if (!data.ok) {
                showToast("error", data.error || "Unable to update your wishlist.");
                button.prop("disabled", false);
                return;
            }

            // The last one: show the "wishlist is empty" page (the toast is kept through the reload)
            if (data.remaining === 0) {
                reloadWithToast("error", "Removed from your wishlist.");
                return;
            }

            showToast("error", "Removed from your wishlist.");

            button.closest(".wishlist-line").remove();
        })
        .catch(function () {
            showToast("error", "An error occurred. Please try again.");
            button.prop("disabled", false);
        });
    });


    // =====================================================
    // ACTIVE / INACTIVE SWITCH
    // Switch: class="toggle-switch" data-url="..."
    // The URL answers with {"ok": true, "is_active": true/false}
    // =====================================================

    $(document).on("change", ".toggle-switch", function () {

        const checkbox = $(this);
        const wasChecked = !checkbox.prop("checked");   // value before the click

        checkbox.prop("disabled", true);

        fetch(checkbox.attr("data-url"), {
            method: "POST",
            headers: { "X-CSRFToken": window.CSRF_TOKEN }
        })
        .then(function (response) {
            return response.json();
        })
        .then(function (data) {

            if (!data.ok) {
                checkbox.prop("checked", wasChecked);
                Swal.fire("Error", data.error || "Unable to change the status.", "error");
                return;
            }

            checkbox.prop("checked", data.is_active);

            // Keep the DataTable sorting / filter in step with the switch
            const cell = checkbox.closest("td");

            cell.attr("data-order", data.is_active ? 0 : 1);
            cell.attr("data-search", data.is_active ? "status_active" : "status_inactive");

            const tableElement = checkbox.closest("table");

            if (tableElement.length && $.fn.DataTable.isDataTable(tableElement)) {
                tableElement.DataTable().row(checkbox.closest("tr")).invalidate().draw(false);
            }

            showToast("success", data.is_active ? "Activated successfully." : "Deactivated successfully.");
        })
        .catch(function () {

            checkbox.prop("checked", wasChecked);
            Swal.fire("Error", "An error occurred. Please try again.", "error");
        })
        .finally(function () {

            checkbox.prop("disabled", false);
        });
    });
});
