$(document).ready(function () {

    // =====================================================
    // ADMIN ORDER LIST (DataTables, same style as Manage Products)
    // =====================================================

    const element = $("#ordersTable");

    if (element.length) {

        const table = element.DataTable({
            responsive: DT_RESPONSIVE,

            // Keep the order sent by the server (newest first)
            order: [],

            // S.No. and Actions cannot be sorted or searched
            columnDefs: [
                { targets: [0, 8], orderable: false, searchable: false },

                // Phone: S.No., Order and Actions stay in the row, the rest is in the + button
                ...responsiveColumns([0, 1, 8], 9)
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
    }

    // =====================================================
    // QUICK DATE BUTTONS (today, yesterday, this month)
    // Button: class="quick-range" data-from="YYYY-MM-DD" data-to="YYYY-MM-DD"
    // =====================================================

    $(".quick-range").on("click", function () {
        $("#dateFrom").val($(this).attr("data-from"));
        $("#dateTo").val($(this).attr("data-to"));
        $("#filterForm")[0].submit();
    });

    // =====================================================
    // CHANGE ORDER STATUS (confirmation)
    // =====================================================

    $("#statusForm").on("submit", function (event) {

        const form = this;
        const chosen = $("#newStatus option:selected");

        if (!chosen.val()) {
            event.preventDefault();
            return;
        }

        if (form.dataset.confirmed === "yes") {
            return;
        }

        event.preventDefault();

        const isCancel = chosen.val() === "cancelled";

        Swal.fire({
            title: isCancel ? "Cancel this order?" : "Change status?",
            text: isCancel
                ? "The items will go back to stock. This cannot be undone."
                : "Move the order to " + chosen.text() + "? It cannot go back.",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: isCancel ? "#dc3545" : "#0d6efd",
            cancelButtonColor: "#6c757d",
            confirmButtonText: "Yes, continue",
            cancelButtonText: "Back"
        }).then(function (result) {

            if (result.isConfirmed) {
                form.dataset.confirmed = "yes";
                form.submit();
            }
        });
    });
});
