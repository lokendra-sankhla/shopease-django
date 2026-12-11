// =====================================================
// SESSION WATCH
// Logs the page out the moment the idle timeout is over, so the user does not
// have to refresh. It only asks the server "how much time is left?"
// (/session/status/) - that request does not count as activity.
//
// Needs on its own <script> tag:  data-status-url  and  data-login-url
// =====================================================
(function () {

    const tag = document.currentScript;

    if (!tag || !tag.dataset.statusUrl) {
        return;
    }

    const statusUrl = tag.dataset.statusUrl;
    const loginUrl = tag.dataset.loginUrl || "/login/";

    let timer = null;
    let isGuest = false;
    let finished = false;

    function sessionOver() {

        if (finished) {
            return;
        }

        finished = true;
        clearTimeout(timer);

        if (isGuest) {
            // A guest has no login page to go to: just show the page as a visitor
            window.location.reload();
            return;
        }

        window.location.replace(
            loginUrl + "?next=" + encodeURIComponent(window.location.pathname + window.location.search)
        );
    }

    function schedule(seconds) {
        clearTimeout(timer);
        // +2 s so the server sees the session as really expired; never poll faster than every 5 s
        timer = setTimeout(check, Math.max(seconds + 2, 5) * 1000);
    }

    function check() {

        if (finished) {
            return;
        }

        fetch(statusUrl, {
            credentials: "same-origin",
            cache: "no-store",
            headers: { "X-Requested-With": "XMLHttpRequest" }
        })
            .then(function (response) { return response.json(); })
            .then(function (data) {

                if (!data.logged_in) {
                    sessionOver();
                    return;
                }

                isGuest = !!data.guest;

                // null = this session never times out
                if (data.remaining !== null && data.remaining !== undefined) {
                    schedule(data.remaining);
                }
            })
            .catch(function () {
                // Network problem: try again later, do not log anybody out
                schedule(30);
            });
    }

    // Browsers slow timers in background tabs: check again as soon as the tab is visible
    document.addEventListener("visibilitychange", function () {
        if (!document.hidden) {
            check();
        }
    });

    check();

})();
