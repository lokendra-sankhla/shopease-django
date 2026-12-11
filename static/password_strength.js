// =====================================================
// STRONG PASSWORD CHECKLIST (jQuery)
//
//   <input type="password" data-strong-password>           shows the rules with tick boxes + a strength bar
//   <input type="password" data-match="#password">          shows "Passwords match" against that field
//
// The rules are the same as the server's check_password_strength():
// 8+ characters, uppercase, lowercase, number, special character, no spaces.
// The server still checks everything again; this only helps the person while typing.
// =====================================================

(function ($) {

    "use strict";

    if (!$) { return; }

    var RULES = [
        { key: "length",  label: "At least 8 characters",            test: function (v) { return v.length >= 8; } },
        { key: "upper",   label: "One uppercase letter (A-Z)",       test: function (v) { return /[A-Z]/.test(v); } },
        { key: "lower",   label: "One lowercase letter (a-z)",       test: function (v) { return /[a-z]/.test(v); } },
        { key: "number",  label: "One number (0-9)",                 test: function (v) { return /[0-9]/.test(v); } },
        { key: "special", label: "One special character (! @ # $ %)", test: function (v) { return /[^A-Za-z0-9\s]/.test(v); } },
        { key: "space",   label: "No spaces",                        test: function (v) { return v.length > 0 && !/\s/.test(v); } }
    ];

    var LEVELS = [
        { text: "Too weak",  bar: "bg-danger",  width: 8 },
        { text: "Weak",      bar: "bg-danger",  width: 25 },
        { text: "Fair",      bar: "bg-warning", width: 50 },
        { text: "Good",      bar: "bg-info",    width: 75 },
        { text: "Strong",    bar: "bg-success", width: 100 }
    ];

    var UNCHECKED = "fa-square-o text-muted";
    var CHECKED = "fa-check-square text-success";
    var FAILED = "fa-square-o text-danger";

    // With the eye icon the input sits inside a .pw-field wrapper; add things after the wrapper
    function anchorOf($input) {

        var $wrap = $input.parent(".pw-field");

        return $wrap.length ? $wrap : $input;
    }

    function check(value) {

        var results = {};
        var passed = 0;

        RULES.forEach(function (rule) {
            results[rule.key] = rule.test(value);

            if (results[rule.key]) { passed++; }
        });

        return { results: results, passed: passed, ok: passed === RULES.length };
    }

    function level(report) {

        // Five groups of characters decide the bar; spaces and a short password pull it down
        var score = 0;

        ["length", "upper", "lower", "number", "special"].forEach(function (key) {
            if (report.results[key]) { score++; }
        });

        // Too short, or with spaces, can never rate above "Fair"
        if (!report.results.length || !report.results.space) { score = Math.min(score, 2); }

        // "Strong" only when every rule is met
        return LEVELS[report.ok ? 4 : Math.min(score, 3)];
    }

    function addStyle() {

        if (document.getElementById("pwStrengthStyle")) { return; }

        $("<style id='pwStrengthStyle'>" +
            ".pw-checklist { list-style: none; margin: .5rem 0 0; padding: 0; font-size: .8rem; }" +
            ".pw-checklist li { display: flex; align-items: center; gap: .45rem; padding: .1rem 0; }" +
            ".pw-checklist li.is-ok { color: var(--bs-success); }" +
            ".pw-checklist li.is-failed { color: var(--bs-danger); }" +
            ".pw-checklist .fa { width: 1rem; text-align: center; font-size: 1rem; }" +
            ".pw-meter { height: 5px; margin-top: .5rem; }" +
            ".pw-meter .progress-bar { transition: width .2s ease; }" +
            "@media (min-width: 576px) { .pw-checklist.pw-two-columns { display: grid; grid-template-columns: 1fr 1fr; column-gap: 1rem; } }" +
          "</style>").appendTo("head");
    }

    function setItem($item, state) {

        $item.removeClass("is-ok is-failed");
        $item.find(".fa").attr("class", "fa " + (state === "ok" ? CHECKED : state === "failed" ? FAILED : UNCHECKED));

        if (state === "ok") { $item.addClass("is-ok"); }
        if (state === "failed") { $item.addClass("is-failed"); }

        $item.attr("data-state", state);
    }

    // ---------- the new password field ----------
    function setupStrong($input) {

        var $box = $("<div class='pw-box' aria-live='polite'></div>");
        var $meter = $("<div class='progress pw-meter' role='progressbar' aria-label='Password strength'><div class='progress-bar' style='width:0'></div></div>");
        var $label = $("<div class='small mt-1 text-muted pw-level'>&nbsp;</div>");
        var $list = $("<ul class='pw-checklist pw-two-columns'></ul>");

        RULES.forEach(function (rule) {
            $list.append("<li data-rule='" + rule.key + "'><i class='fa " + UNCHECKED + "' aria-hidden='true'></i><span>" + rule.label + "</span></li>");
        });

        $box.append($meter, $label, $list);

        // The checklist replaces the plain help text that comes right after the field
        var $anchor = anchorOf($input);
        var $help = $anchor.next(".form-text");

        if ($help.length) { $help.addClass("d-none"); }

        $anchor.after($box);

        function update(showFailures) {

            var value = $input.val();
            var report = check(value);
            var current = level(report);

            RULES.forEach(function (rule) {

                var state = report.results[rule.key] ? "ok" : (showFailures ? "failed" : "idle");

                setItem($list.find("[data-rule='" + rule.key + "']"), state);
            });

            $meter.find(".progress-bar")
                .attr("class", "progress-bar " + current.bar)
                .css("width", value ? current.width + "%" : "0");

            $label.text(value ? "Strength: " + current.text : "\u00a0");

            $input.toggleClass("is-valid", !!value && report.ok).toggleClass("is-invalid", false);

            return report.ok;
        }

        $input.on("input keyup change", function () { update(false); });

        $input.data("pwUpdate", update);

        update(false);
    }

    // ---------- the confirm field ----------
    function setupMatch($input) {

        var $other = $($input.data("match"));

        if (!$other.length) { return; }

        var $note = $("<ul class='pw-checklist' aria-live='polite'><li data-state='idle'><i class='fa " + UNCHECKED + "' aria-hidden='true'></i><span>Both passwords match</span></li></ul>");

        anchorOf($input).after($note);

        function update(showFailure) {

            var value = $input.val();
            var matches = value.length > 0 && value === $other.val();
            var state = matches ? "ok" : (showFailure && !matches ? "failed" : "idle");

            setItem($note.find("li"), state);

            $input.toggleClass("is-valid", matches);

            return matches;
        }

        $input.on("input keyup change", function () { update(false); });
        $other.on("input keyup change", function () { if ($input.val()) { update(false); } });

        $input.data("pwUpdate", update);
    }

    // ---------- stop a form that has a weak password or two different ones ----------
    function guardForm($form) {

        if ($form.data("pwGuarded")) { return; }

        $form.data("pwGuarded", true);

        $form.on("submit", function (event) {

            var blocked = null;

            $form.find("[data-strong-password], [data-match]").each(function () {

                var update = $(this).data("pwUpdate");

                if (update && !update(true) && !blocked) {
                    blocked = $(this);
                }
            });

            if (blocked) {
                event.preventDefault();
                event.stopImmediatePropagation();
                blocked.trigger("focus");
            }
        });
    }

    $(function () {

        addStyle();

        $("input[data-strong-password]").each(function () {
            setupStrong($(this));
            guardForm($(this).closest("form"));
        });

        $("input[data-match]").each(function () {
            setupMatch($(this));
            guardForm($(this).closest("form"));
        });
    });

    // for tests and for pages that add a field later
    window.PasswordStrength = { check: check, level: level, rules: RULES };

})(window.jQuery);
