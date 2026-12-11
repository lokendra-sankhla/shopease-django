$(document).ready(function () {

    // =====================================================
    // AUDIT LOG TABLE (DataTables, same style as the other admin tables)
    // =====================================================

    const element = $("#auditTable");

    if (element.length) {

        const table = element.DataTable({
            responsive: DT_RESPONSIVE,

            // Keep the order sent by the server (newest first)
            order: [],

            columnDefs: [
                // S.No. and Actions cannot be sorted or searched
                { targets: [0, 7], orderable: false, searchable: false },

                // Phone: S.No., Event and the View button stay in the row, the rest is in the + button
                ...responsiveColumns([0, 3, 7], 8)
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
    // =====================================================

    $(".quick-range").on("click", function () {
        $("#dateFrom").val($(this).attr("data-from"));
        $("#dateTo").val($(this).attr("data-to"));
        $("#filterForm")[0].submit();
    });
});
