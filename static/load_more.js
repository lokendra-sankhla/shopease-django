// =====================================================
// LOAD MORE (automatic when the visitor scrolls to the bottom)
// Button: class="load-more-btn" data-target="#gridId" data-query="filters"
// Asks the same page for the next 10 products (?ajax=1&offset=N, where N is
// the number of cards already in the grid) and adds them to the grid.
// The button stays as a fallback: it can be clicked, and it is the only way
// when the browser has no IntersectionObserver.
// =====================================================

(function () {

    let observer = null;
    let loading = false;

    function loadMore(button) {

        if (loading || !button || button.disabled) {
            return;
        }

        const grid = document.querySelector(button.dataset.target);

        if (!grid) {
            return;
        }

        const offset = grid.querySelectorAll(".product-col").length;
        const query = button.dataset.query ? button.dataset.query + "&" : "";
        const url = window.location.pathname + "?" + query + "ajax=1&offset=" + offset;

        const label = button.innerHTML;
        const box = button.closest("#loadMoreBox");

        function restore() {
            loading = false;
            button.disabled = false;
            button.innerHTML = label;
        }

        loading = true;
        button.disabled = true;
        button.innerHTML = '<span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Loading...';

        fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
            .then(function (response) {
                return response.json();
            })
            .then(function (data) {

                if (!data.ok) {
                    throw new Error("bad answer");
                }

                grid.insertAdjacentHTML("beforeend", data.html);

                if (data.has_more) {
                    restore();

                    // Look again: if the button is still on screen (a tall window)
                    // the next 10 load too, otherwise it waits for the next scroll
                    if (observer && box) {
                        observer.unobserve(box);
                        observer.observe(box);
                    }
                } else {
                    loading = false;

                    if (observer && box) {
                        observer.unobserve(box);
                    }

                    box.remove();
                }
            })
            .catch(function () {

                restore();

                // Do not retry by itself (it would loop): the button stays for a manual try
                if (observer && box) {
                    observer.unobserve(box);
                }

                showToast("error", "Could not load more products. Please try again.");
            });
    }

    // ---------- Click (fallback) ----------
    document.addEventListener("click", function (event) {

        const button = event.target.closest(".load-more-btn");

        if (button) {
            loadMore(button);
        }
    });

    // ---------- Scroll to the bottom ----------
    function startScrollLoading() {

        const box = document.getElementById("loadMoreBox");

        if (!box || !("IntersectionObserver" in window)) {
            return;
        }

        // The page scrolls inside the main area, not the window; the observer
        // still sees it. 300px before the end, so the next cards are ready in time.
        observer = new IntersectionObserver(function (entries) {

            entries.forEach(function (entry) {

                if (entry.isIntersecting) {
                    loadMore(box.querySelector(".load-more-btn"));
                }
            });
        }, { rootMargin: "0px 0px 300px 0px" });

        observer.observe(box);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", startScrollLoading);
    } else {
        startScrollLoading();
    }

})();
