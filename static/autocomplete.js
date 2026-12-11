// =====================================================
// SEARCH AUTOCOMPLETE
// Any text input with data-autocomplete="url" gets a dropdown of up to 6
// products (the url answers {"results": [...]} for ?q=text).
// Mouse, arrow keys + Enter and Esc work. Pressing Search without choosing
// a suggestion sends the text to the shop page as before.
// The input's form needs class "position-relative".
// =====================================================

(function () {

    const MIN_LETTERS = 2;
    const WAIT_MS = 250;

    function money(value) {
        return "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 });
    }

    function start(input) {

        const form = input.closest("form");

        if (!form) {
            return;
        }

        const box = document.createElement("div");

        box.className = "list-group position-absolute start-0 end-0 shadow text-start d-none";
        box.style.top = "100%";
        box.style.marginTop = "6px";
        box.style.zIndex = "1050";
        box.setAttribute("role", "listbox");

        form.appendChild(box);

        input.setAttribute("role", "combobox");
        input.setAttribute("aria-expanded", "false");

        let timer = null;
        let controller = null;
        let rows = [];          // the links in the dropdown
        let active = -1;

        function close() {
            box.classList.add("d-none");
            box.innerHTML = "";
            rows = [];
            active = -1;
            input.setAttribute("aria-expanded", "false");
        }

        function highlight(index) {

            rows.forEach(function (row, i) {
                row.classList.toggle("active", i === index);
            });

            active = index;
        }

        function addRow(link, children) {

            link.className = "list-group-item list-group-item-action d-flex align-items-center gap-3";
            link.setAttribute("role", "option");

            children.forEach(function (child) {
                link.appendChild(child);
            });

            box.appendChild(link);
            rows.push(link);
        }

        function show(results, text) {

            box.innerHTML = "";
            rows = [];
            active = -1;

            if (!results.length) {
                const empty = document.createElement("div");
                empty.className = "list-group-item text-muted small";
                empty.textContent = "No products found for \"" + text + "\"";
                box.appendChild(empty);
            }

            results.forEach(function (item) {

                const link = document.createElement("a");
                link.href = item.url;

                // Photo (or an icon when the product has none)
                let picture;

                if (item.image) {
                    picture = document.createElement("img");
                    picture.src = item.image;
                    picture.alt = "";
                    picture.width = 44;
                    picture.height = 44;
                    picture.className = "rounded object-fit-cover flex-shrink-0";
                } else {
                    picture = document.createElement("span");
                    picture.className = "d-flex align-items-center justify-content-center bg-secondary-subtle rounded text-secondary flex-shrink-0";
                    picture.style.width = "44px";
                    picture.style.height = "44px";
                    picture.innerHTML = '<i class="fa fa-cube"></i>';
                }

                // Name and brand
                const info = document.createElement("div");
                info.className = "flex-grow-1 overflow-hidden";

                const name = document.createElement("div");
                name.className = "fw-semibold text-truncate";
                name.textContent = item.name;
                info.appendChild(name);

                if (item.brand) {
                    const brand = document.createElement("div");
                    brand.className = "small text-muted text-truncate";
                    brand.textContent = item.brand;
                    info.appendChild(brand);
                }

                // Price and the 3D badge
                const side = document.createElement("div");
                side.className = "text-end flex-shrink-0";

                const price = document.createElement("div");
                price.className = "fw-semibold";
                price.textContent = money(item.price);
                side.appendChild(price);

                if (item.is_3d) {
                    const badge = document.createElement("span");
                    badge.className = "badge text-bg-dark";
                    badge.textContent = "3D";
                    side.appendChild(badge);
                }

                addRow(link, [picture, info, side]);
            });

            // Last row: all results in the shop
            const all = document.createElement("a");
            all.href = form.action + "?" + new URLSearchParams({ q: text }).toString();

            const label = document.createElement("span");
            label.className = "text-primary fw-semibold";
            label.textContent = "See all results for \"" + text + "\"";

            addRow(all, [label]);
            all.classList.remove("d-flex");
            all.classList.add("text-center");

            box.classList.remove("d-none");
            input.setAttribute("aria-expanded", "true");
        }

        function ask() {

            const text = input.value.trim();

            if (text.length < MIN_LETTERS) {
                close();
                return;
            }

            // A newer question cancels the older one
            if (controller) {
                controller.abort();
            }

            controller = new AbortController();

            var query = new URLSearchParams({ q: text }).toString();

            var mine = controller;

            function load(url, extra) {
                return fetch(url + "?" + (extra ? extra + "&" : "") + query, { signal: mine.signal })
                    .then(function (response) {
                        if (!response.ok) {
                            throw new Error("bad answer");
                        }

                        return response.json();
                    });
            }

            // The address may be the API (DATA_SOURCE=api). When it does not answer,
            // ask the website itself (source=db) so the box keeps working.
            var fallback = input.dataset.autocompleteFallback;

            load(input.dataset.autocomplete)
                .catch(function (error) {
                    if (mine.signal.aborted || !fallback || fallback === input.dataset.autocomplete) {
                        throw error;
                    }

                    return load(fallback, "source=db");
                })
                .then(function (data) {

                    // The text changed while waiting: ignore this answer
                    if (input.value.trim() !== text) {
                        return;
                    }

                    show(data.results || [], text);
                })
                .catch(function () {
                    // Cancelled or failed: the normal Search button still works
                });
        }

        input.addEventListener("input", function () {
            clearTimeout(timer);
            timer = setTimeout(ask, WAIT_MS);
        });

        input.addEventListener("keydown", function (event) {

            if (box.classList.contains("d-none")) {
                return;
            }

            if (event.key === "ArrowDown") {
                event.preventDefault();
                highlight(active + 1 >= rows.length ? 0 : active + 1);
            } else if (event.key === "ArrowUp") {
                event.preventDefault();
                highlight(active <= 0 ? rows.length - 1 : active - 1);
            } else if (event.key === "Enter" && active >= 0) {
                event.preventDefault();
                window.location.href = rows[active].href;
            } else if (event.key === "Escape") {
                close();
            }
        });

        // Click outside closes the dropdown
        document.addEventListener("click", function (event) {

            if (!form.contains(event.target)) {
                close();
            }
        });

        form.addEventListener("submit", function () {
            clearTimeout(timer);

            if (controller) {
                controller.abort();
            }

            close();
        });
    }

    function startAll() {
        document.querySelectorAll("input[data-autocomplete]").forEach(start);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", startAll);
    } else {
        startAll();
    }

})();
