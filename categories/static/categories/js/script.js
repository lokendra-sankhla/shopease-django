$(document).ready(function () {

    // =====================================================
    // ADD / EDIT CATEGORY FORM VALIDATION
    // =====================================================

    const categoryForm = $("#categoryForm");

    if (categoryForm.length && $.fn.validate) {

        // Image must be jpg, png or webp and up to 2 MB
        $.validator.addMethod(
            "imageType",
            function (value, element) {

                if (!element.files || !element.files.length) {
                    return true;
                }

                return /\.(jpe?g|png|webp)$/i.test(element.files[0].name);
            },
            "Image must be a JPG, PNG or WEBP file."
        );

        $.validator.addMethod(
            "imageSize",
            function (value, element) {

                if (!element.files || !element.files.length) {
                    return true;
                }

                return element.files[0].size <= 2 * 1024 * 1024;
            },
            "Image size cannot exceed 2 MB."
        );

        categoryForm.validate({

            rules: {
                name: {
                    required: true,
                    maxlength: 100,
                    normalizer: function (value) {
                        return $.trim(value);
                    }
                },

                image: {
                    imageType: true,
                    imageSize: true
                }
            },

            messages: {
                name: {
                    required: "Please enter category name.",
                    maxlength: "Category name cannot exceed 100 characters."
                }
            },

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
        });
    }


    // =====================================================
    // MANAGE CATEGORIES / DATATABLE
    // =====================================================

    const categoriesTable = $("#categoriesTable");

    // Only run this code on pages that contain the categories table
    if (categoriesTable.length) {

        const table = categoriesTable.DataTable({

            responsive: DT_RESPONSIVE,

            // Keep the order sent by the server (newest first)
            order: [],

            columnDefs: [
                // S.No., Image and Actions cannot be sorted or searched
                { targets: [0, 1, 6], orderable: false, searchable: false },

                // Phone: S.No., Name and Actions stay in the row, the rest is in the + button
                ...responsiveColumns([0, 2, 6], 7)
            ]
        });

        // ---------- S.No. numbering ----------
        // Renumber after every sort / search / page change
        table.on("order.dt search.dt draw.dt", function () {

            table
                .column(0, { search: "applied", order: "applied" })
                .nodes()
                .each(function (cell, i) {
                    cell.innerHTML = i + 1;
                });

        }).draw();

        // ---------- Active / Inactive filter ----------
        // Column 5 (Status) holds data-search="status_active" or "status_inactive"
        $("#statusFilter").on("change", function () {

            table.column(5).search(this.value).draw();

        });
    }
});
