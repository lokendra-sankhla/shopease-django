// =====================================================
// SHOW / HIDE PASSWORD (eye icon)
// Adds an eye button inside every <input type="password"> on the page.
// Add data-no-toggle to an input to leave it without the eye.
// Plain JavaScript, loaded before password_strength.js
// =====================================================

(function () {

    "use strict";

    var STYLE_ID = "pwToggleStyle";

    function addStyle() {

        if (document.getElementById(STYLE_ID)) { return; }

        var style = document.createElement("style");

        style.id = STYLE_ID;
        style.textContent =
            ".pw-field { position: relative; }" +
            ".pw-field > .form-control { padding-right: 2.75rem; }" +
            /* Bootstrap's own green tick sits where the eye is; the checklist already shows it */
            ".pw-field > .form-control.is-valid, .pw-field > .form-control.is-invalid { background-image: none; padding-right: 2.75rem; }" +
            ".pw-toggle { position: absolute; top: 0; right: 0; z-index: 5; width: 2.75rem;" +
            "  height: calc(1.5em + .75rem + 2px); padding: 0; border: 0; background: transparent;" +
            "  color: var(--bs-secondary-color, #6c757d); display: flex; align-items: center; justify-content: center;" +
            "  cursor: pointer; }" +
            ".pw-toggle:hover { color: var(--bs-body-color, #212529); }" +
            ".pw-toggle:focus-visible { outline: 2px solid var(--bs-primary, #0d6efd); outline-offset: -2px; border-radius: .375rem; }" +
            ".pw-toggle .fa { font-size: 1.05rem; }" +
            /* Edge / IE draw their own eye in password boxes */
            "input[type='password']::-ms-reveal, input[type='password']::-ms-clear { display: none; }";

        document.head.appendChild(style);
    }

    function setState(input, button, visible) {

        input.type = visible ? "text" : "password";

        button.setAttribute("aria-pressed", visible ? "true" : "false");
        button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
        button.setAttribute("title", visible ? "Hide password" : "Show password");

        button.querySelector(".fa").className = "fa " + (visible ? "fa-eye-slash" : "fa-eye");
    }

    function attach(input) {

        if (input.hasAttribute("data-no-toggle") || (input.parentNode && input.parentNode.classList.contains("pw-field"))) {
            return;
        }

        var wrap = document.createElement("div");
        wrap.className = "pw-field";

        input.parentNode.insertBefore(wrap, input);
        wrap.appendChild(input);

        var button = document.createElement("button");

        button.type = "button";
        button.className = "pw-toggle";
        button.innerHTML = "<i class='fa fa-eye' aria-hidden='true'></i>";

        wrap.appendChild(button);

        setState(input, button, false);

        // Same height as the box itself (the CSS formula is only the fallback for a hidden box)
        function matchHeight() {

            if (input.offsetHeight > 0) { button.style.height = input.offsetHeight + "px"; }
        }

        matchHeight();
        window.addEventListener("resize", matchHeight);

        button.addEventListener("click", function () {

            matchHeight();
            setState(input, button, input.type === "password");

            input.focus();
        });
    }

    function init() {

        addStyle();

        document.querySelectorAll("input[type='password']").forEach(attach);
    }

    // Never leave a password showing when the person comes back with the Back button
    window.addEventListener("pagehide", function () {

        document.querySelectorAll(".pw-field > input").forEach(function (input) {

            var button = input.parentNode.querySelector(".pw-toggle");

            if (button && input.type !== "password") { setState(input, button, false); }
        });
    });

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

})();
