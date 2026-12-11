$(document).ready(function () {

    // =====================================================
    // ADD / EDIT PRODUCT FORM
    // =====================================================

    const productForm = $("#productForm");

    if (productForm.length && $.fn.validate) {

        // ---------- Validation ----------
        $.validator.addMethod(
            "lowerThanPrice",
            function (value) {

                const price = parseFloat($("#price").val());

                if (!value || isNaN(price)) {
                    return true;
                }

                return parseFloat(value) < price;
            },
            "Discount price must be lower than the price."
        );

        // 3D model: one .glb file, up to data-max-mb
        $.validator.addMethod(
            "modelFile",
            function (value, element) {

                const file = element.files && element.files[0];

                if (!file) {
                    return true;
                }

                const maxMb = parseInt($(element).attr("data-max-mb"), 10) || 50;

                if (!/\.glb$/i.test(file.name)) {
                    $.validator.messages.modelFile = "The 3D model must be a .glb file.";
                    return false;
                }

                if (file.size > maxMb * 1024 * 1024) {
                    $.validator.messages.modelFile = file.name + " is larger than " + maxMb + " MB.";
                    return false;
                }

                return true;
            },
            "Please choose a valid 3D model."
        );

        // Pictures: JPG, PNG or WEBP, up to 2 MB each, and a limit for the whole product
        $.validator.addMethod(
            "productImages",
            function (value, element) {

                const files = Array.from(element.files || []);

                if (!files.length) {
                    return true;
                }

                const maxImages = parseInt(element.dataset.maxImages, 10) || 8;
                const keep = $("#existingImages .existing-image").length - $(".remove-image:checked").length;

                if (keep + files.length > maxImages) {
                    $.validator.messages.productImages = "A product can have at most " + maxImages + " pictures.";
                    return false;
                }

                for (const file of files) {

                    if (!/\.(jpe?g|png|webp)$/i.test(file.name)) {
                        $.validator.messages.productImages = file.name + " must be a JPG, PNG or WEBP file.";
                        return false;
                    }

                    if (file.size > 2 * 1024 * 1024) {
                        $.validator.messages.productImages = file.name + " is larger than 2 MB.";
                        return false;
                    }
                }

                return true;
            },
            "Please choose valid pictures."
        );

        productForm.validate({

            rules: {
                name: {
                    required: true,
                    maxlength: 200,
                    normalizer: function (value) {
                        return $.trim(value);
                    }
                },
                category: { required: true },
                price: { required: true, number: true, min: 0.01 },
                discount_price: { number: true, min: 0.01, lowerThanPrice: true },
                stock: { required: true, digits: true },
                sku: { maxlength: 50 },
                model_3d: { modelFile: true },
                images: { productImages: true }
            },

            messages: {
                name: {
                    required: "Please enter product name.",
                    maxlength: "Product name cannot exceed 200 characters."
                },
                category: {
                    required: "Please select a category."
                },
                price: {
                    required: "Please enter the price.",
                    number: "Please enter a valid price.",
                    min: "Price must be greater than 0."
                },
                discount_price: {
                    number: "Please enter a valid discount price.",
                    min: "Discount price must be greater than 0."
                },
                stock: {
                    required: "Please enter the stock.",
                    digits: "Stock must be a whole number (0 or more)."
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
    // DATATABLES (manage products / low stock)
    // =====================================================

    function startTable(selector, unsortableColumns, visibleColumns, totalColumns) {

        const element = $(selector);

        if (!element.length) {
            return null;
        }

        const table = element.DataTable({

            responsive: DT_RESPONSIVE,

            // Keep the order sent by the server
            order: [],

            columnDefs: [
                { targets: unsortableColumns, orderable: false, searchable: false },

                // Phone: the chosen columns stay in the row, the rest is in the + button
                ...responsiveColumns(visibleColumns, totalColumns)
            ]
        });

        // Renumber the S.No. column after every sort / search / page change
        table.on("order.dt search.dt draw.dt", function () {

            table
                .column(0, { search: "applied", order: "applied" })
                .nodes()
                .each(function (cell, i) {
                    cell.innerHTML = i + 1;
                });

        }).draw();

        return table;
    }

    // S.No., Image and Actions columns cannot be sorted or searched
    const productsTable = startTable("#productsTable", [0, 1, 9], [0, 2, 9], 10);

    if (productsTable) {

        // Column 8 (Status) holds data-search="status_active" or "status_inactive"
        $("#statusFilter").on("change", function () {
            productsTable.column(8).search(this.value).draw();
        });
    }

    startTable("#lowStockTable", [0, 5], [0, 1, 5], 6);


    // =====================================================
    // SHOP: SORT DROPDOWN
    // =====================================================

    // Changing the sort reloads the list with the filters kept
    $("#sortSelect").on("change", function () {
        $("#filterForm").trigger("submit");
    });
});
