// Admin notifications: the bell in the top bar and pop-ups for new audit events
// (logins, logouts, failed logins, changes, new orders).
// Asks the server every 30 seconds while the tab is open.
(function () {

    const bells = document.querySelectorAll(".audit-bell");

    if (!bells.length || !window.fetch) {
        return;
    }

    const FEED_URL = "/audit/notifications/";
    const READ_URL = "/audit/notifications/read/";
    const EVERY_MS = 30000;
    const KEY = "auditToastCursor";

    let timer = null;

    function readCursor() {
        try { return sessionStorage.getItem(KEY); } catch (e) { return null; }
    }

    function saveCursor(value) {
        try { sessionStorage.setItem(KEY, String(value)); } catch (e) {}
    }

    function escapeHtml(text) {
        return String(text).replace(/[&<>"']/g, function (c) {
            return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
        });
    }

    // ---------- Bell ----------
    function drawBells(data) {

        const text = data.unread > 99 ? "99+" : String(data.unread);

        let html = "";

        data.items.forEach(function (item) {
            html +=
                '<a class="audit-bell-item' + (item.new ? " is-new" : "") + '" href="' + escapeHtml(item.url) + '">' +
                    '<span class="badge text-bg-' + escapeHtml(item.badge) + '">' + escapeHtml(item.action) + "</span>" +
                    '<span class="who">' + escapeHtml(item.who) + "</span>: " + escapeHtml(item.what) +
                    '<span class="when">' + escapeHtml(item.time) + "</span>" +
                "</a>";
        });

        bells.forEach(function (bell) {

            const count = bell.querySelector(".audit-bell-count");

            count.textContent = text;
            count.classList.toggle("d-none", data.unread < 1);

            bell.querySelector(".audit-bell-list").innerHTML =
                html || '<div class="audit-bell-empty">No notifications yet.</div>';

            bell.querySelector(".audit-bell-readall").classList.toggle("d-none", data.unread < 1);
        });
    }

    // ---------- Pop-ups ----------
    function popUp(data) {

        if (!data.fresh.length) {
            return true;
        }

        // Never replace a window the admin is working in (for example a delete confirmation);
        // the same events are tried again at the next check
        if (window.Swal && Swal.isVisible()) {
            return false;
        }

        if (!window.showToast) {
            return true;
        }

        if (data.fresh_total === 1) {
            const item = data.fresh[0];
            showToast(item.icon, item.who + ": " + item.what);
        } else {
            showToast("info", data.fresh_total + " new events in the Audit Log");
        }

        return true;
    }

    // ---------- Ask the server ----------
    function check() {

        const cursor = readCursor();

        fetch(FEED_URL + (cursor ? "?after=" + encodeURIComponent(cursor) : ""), {
            headers: { "X-Requested-With": "XMLHttpRequest" },
            credentials: "same-origin"
        })
            .then(function (response) {
                // A login page or an error page is not for us (the session may have ended)
                return response.ok && (response.headers.get("content-type") || "").indexOf("json") > -1
                    ? response.json() : null;
            })
            .then(function (data) {

                if (!data) {
                    return;
                }

                drawBells(data);

                if (cursor === null) {
                    // First check of this visit: no pop-ups for what is already there
                    saveCursor(data.newest_id);
                } else if (popUp(data)) {
                    saveCursor(Math.max(parseInt(cursor, 10) || 0, data.newest_id));
                }
            })
            .catch(function () { /* offline or a hiccup: try again next time */ });
    }

    function schedule() {
        clearInterval(timer);
        timer = setInterval(function () {
            if (!document.hidden) { check(); }
        }, EVERY_MS);
    }

    // ---------- Mark all as read ----------
    document.addEventListener("click", function (event) {

        if (!event.target.closest(".audit-bell-readall")) {
            return;
        }

        fetch(READ_URL, {
            method: "POST",
            headers: { "X-CSRFToken": window.CSRF_TOKEN },
            credentials: "same-origin"
        }).then(check);
    });

    // Coming back to the tab: look straight away
    document.addEventListener("visibilitychange", function () {
        if (!document.hidden) { check(); }
    });

    check();
    schedule();
})();
