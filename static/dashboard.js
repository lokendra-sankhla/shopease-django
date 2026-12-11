$(document).ready(function () {

    // =====================================================
    // SALES CHART (Chart.js): 15 days first, then 30 / 60 / 90 on click
    // =====================================================

    const canvas = document.getElementById("salesChart");

    if (canvas && window.Chart) {

        const rupees = function (value) {
            return "₹" + Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 });
        };

        let current = JSON.parse(document.getElementById("salesData").textContent);
        let requestNumber = 0;

        const chart = new Chart(canvas, {
            type: "line",
            data: {
                labels: current.labels,
                datasets: [{
                    label: "Sales",
                    data: current.amounts,
                    borderColor: "#4f46e5",
                    backgroundColor: "rgba(79, 70, 229, 0.12)",
                    borderWidth: 2,
                    fill: true,
                    tension: 0.3,
                    pointRadius: 3,
                    pointHoverRadius: 5
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                const orders = current.orders[context.dataIndex];
                                return rupees(context.parsed.y) + "  (" + orders + (orders === 1 ? " order)" : " orders)");
                            }
                        }
                    }
                },
                scales: {
                    x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 14 } },
                    y: {
                        beginAtZero: true,
                        ticks: { callback: function (value) { return "₹" + Number(value).toLocaleString("en-IN"); } }
                    }
                }
            }
        });

        function show(data) {
            current = data;

            chart.data.labels = data.labels;
            chart.data.datasets[0].data = data.amounts;

            // Many days: smaller dots so the line stays clean
            chart.data.datasets[0].pointRadius = data.days > 30 ? 0 : 3;
            chart.update();

            $("#salesRangeText").text("Last " + data.days + " days");
            $("#salesTotal").text(rupees(data.total));
            $("#salesOrders").text(data.orders_total);
        }

        show(current);

        $(".range-btn").on("click", function () {

            const button = $(this);
            const days = button.data("days");

            // Only the answer of the latest click is used
            const thisRequest = ++requestNumber;

            $(".range-btn")
                .removeClass("btn-primary").addClass("btn-outline-primary")
                .prop("disabled", true);

            button.removeClass("btn-outline-primary").addClass("btn-primary");

            fetch(window.SALES_URL + "?days=" + days, {
                headers: { "X-Requested-With": "XMLHttpRequest" }
            })
                .then(function (response) {
                    if (!response.ok) { throw new Error("bad answer"); }
                    return response.json();
                })
                .then(function (data) {
                    if (thisRequest === requestNumber) { show(data); }
                })
                .catch(function () {
                    if (thisRequest === requestNumber) {
                        showToast("error", "Could not load the sales. Please try again.");

                        // Put the highlight back on the range that is still shown
                        $(".range-btn").removeClass("btn-primary").addClass("btn-outline-primary");
                        $(".range-btn[data-days='" + current.days + "']")
                            .removeClass("btn-outline-primary").addClass("btn-primary");
                    }
                })
                .finally(function () {
                    if (thisRequest === requestNumber) { $(".range-btn").prop("disabled", false); }
                });
        });
    }

    // =====================================================
    // TODAY'S ORDERS (DataTables, same style as the Orders page)
    // =====================================================

    const element = $("#todayOrdersTable");

    if (element.length) {

        const table = element.DataTable({
            responsive: DT_RESPONSIVE,

            // Keep the order sent by the server (newest first)
            order: [],

            // S.No. and Actions cannot be sorted or searched
            columnDefs: [
                { targets: [0, 7], orderable: false, searchable: false },

                // Phone: S.No., Order and Actions stay in the row, the rest is in the + button
                ...responsiveColumns([0, 1, 7], 8)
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
});
