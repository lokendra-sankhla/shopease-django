// Review popup for My Orders and the order page.
// A button holds the products it can review (data-products, JSON) and the order
// (data-order). The server decides again whether the review is allowed.
$(document).ready(function () {

    const modalElement = document.getElementById("reviewModal");

    if (!modalElement) {
        return;
    }

    const modal = bootstrap.Modal.getOrCreateInstance(modalElement);
    const form = $("#reviewForm");
    const select = $("#reviewProduct");
    const urlTemplate = modalElement.getAttribute("data-url-template");

    let products = [];

    // Fill the form with the chosen product (and the old review, if there is one)
    function showProduct(index) {

        const product = products[index];

        form.attr("action", urlTemplate.replace("__slug__", encodeURIComponent(product.slug)));

        $("#reviewProductName").text(product.name);
        $("#reviewModalTitle").html('<i class="fa fa-star text-warning me-2"></i>' +
            (product.rating ? "Edit your review" : "Write a review"));
        $("#reviewSubmit").html('<i class="fa fa-check me-1"></i>' +
            (product.rating ? "Update review" : "Submit review"));

        form.find("input[name='rating']").prop("checked", false);

        if (product.rating) {
            form.find("input[name='rating'][value='" + product.rating + "']").prop("checked", true);
        }

        $("#reviewComment").val(product.comment || "");
        $("#reviewCount").text(($("#reviewComment").val() || "").length);
        $("#reviewRatingError").addClass("d-none");
    }

    $(document).on("click", ".review-btn", function () {

        try {
            products = JSON.parse($(this).attr("data-products") || "[]");
        } catch (e) {
            products = [];
        }

        if (!products.length) {
            return;
        }

        form.find("input[name='back']").val($(this).attr("data-back") || "orders");
        form.find("input[name='order']").val($(this).attr("data-order") || "");

        select.empty();

        products.forEach(function (product, index) {
            select.append($("<option>").val(index).text(product.name + (product.rating ? "  (reviewed)" : "")));
        });

        // The list is only needed when there is more than one product
        $("#reviewProductRow").toggleClass("d-none", products.length < 2);
        $("#reviewProductName").toggleClass("d-none", products.length > 1);

        showProduct(0);
        modal.show();
    });

    select.on("change", function () {
        showProduct(parseInt(this.value, 10));
    });

    $("#reviewComment").on("input", function () {
        $("#reviewCount").text(this.value.length);
    });

    // A rating is needed (the server checks it again)
    form.on("submit", function (event) {

        if (!form.find("input[name='rating']:checked").length) {
            event.preventDefault();
            $("#reviewRatingError").removeClass("d-none");
            return;
        }

        $("#reviewSubmit").prop("disabled", true);
    });
});
