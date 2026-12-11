$(document).ready(function () {

    // =====================================================
    // LOGIN / REGISTER / GUEST FORM VALIDATION
    // =====================================================

    // Same look for every form on these pages
    const validationLook = {

        errorElement: "div",
        errorClass: "text-danger small mt-1",

        errorPlacement: function (error, element) {
            error.insertAfter(element);
        },

        highlight: function (element) {
            $(element).addClass("is-invalid");
        },

        unhighlight: function (element) {
            $(element).removeClass("is-invalid");
        }
    };

    // ---------- Login ----------
    if ($("#loginForm").length && $.fn.validate) {

        $("#loginForm").validate($.extend({}, validationLook, {

            rules: {
                email: { required: true, email: true },
                password: { required: true }
            },

            messages: {
                email: {
                    required: "Please enter your email.",
                    email: "Please enter a valid email address."
                },
                password: {
                    required: "Please enter your password."
                }
            }
        }));
    }

    // ---------- Guest ----------
    if ($("#guestForm").length && $.fn.validate) {

        $("#guestForm").validate($.extend({}, validationLook, {

            rules: {
                email: { required: true, email: true }
            },

            messages: {
                email: {
                    required: "Please enter your email.",
                    email: "Please enter a valid email address."
                }
            }
        }));
    }

    // ---------- Register ----------
    if ($("#registerForm").length && $.fn.validate) {

        // Same rules as the server (config/utils.py -> check_password_strength)
        $.validator.addMethod(
            "strongPassword",
            function (value) {
                return value.length >= 8
                    && /[A-Z]/.test(value)
                    && /[a-z]/.test(value)
                    && /[0-9]/.test(value)
                    && /[^A-Za-z0-9]/.test(value)
                    && !/\s/.test(value);
            },
            "Password must be at least 8 characters with uppercase, lowercase, number and special character, and no spaces."
        );

        $("#registerForm").validate($.extend({}, validationLook, {

            rules: {
                name: {
                    required: true,
                    maxlength: 100,
                    normalizer: function (value) {
                        return $.trim(value);
                    }
                },
                email: { required: true, email: true },
                password: { required: true, strongPassword: true },
                confirm_password: { required: true, equalTo: "#password" }
            },

            messages: {
                name: {
                    required: "Please enter your name.",
                    maxlength: "Name cannot exceed 100 characters."
                },
                email: {
                    required: "Please enter your email.",
                    email: "Please enter a valid email address."
                },
                password: {
                    required: "Please enter a password."
                },
                confirm_password: {
                    required: "Please confirm your password.",
                    equalTo: "Passwords do not match."
                }
            }
        }));
    }
});
