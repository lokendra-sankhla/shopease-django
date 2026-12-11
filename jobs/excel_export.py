"""
Job 2: save the whole catalogue (categories -> sub categories -> products) as an
Excel file in the `excel` folder. One new file every hour, never deleted.

File name: year first, so the files sort in time order:
    2026-11-11_02-00_PM.xlsx

Sheets in the file:
    Catalog     the tree: category, its sub categories, its products (use the
                [1] [2] [3] buttons at the top left of Excel to fold levels)
    Categories  one row per category (flat table, easy to filter)
    Products    one row per product (flat table, easy to filter and sort)
    Summary     totals and the time of the export
"""
import logging
import os
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)

RUPEE = '"₹"#,##0.00'

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
# Colour of a category row by depth: master, sub, sub-sub ...
LEVEL_FILLS = ["BDD7EE", "DDEBF7", "EDF4FB"]
GREEN = PatternFill("solid", fgColor="C6EFCE")
AMBER = PatternFill("solid", fgColor="FFEB9C")
RED = PatternFill("solid", fgColor="FFC7CE")
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)

STOCK_FILLS = {"in": GREEN, "low": AMBER, "out": RED}
STOCK_TEXT = {"in": "In stock", "low": "Low stock", "out": "Out of stock"}


def file_name(when=None):
    """2026-11-11_02-00_PM.xlsx"""
    when = timezone.localtime(when or timezone.now())

    return when.strftime("%Y-%m-%d_%I-%M_%p") + ".xlsx"


def export_folder():
    folder = Path(getattr(settings, "EXCEL_EXPORT_DIR", settings.BASE_DIR / "excel"))
    folder.mkdir(parents=True, exist_ok=True)

    return folder


# ---------------------------------------------------------------- data

def _load():
    from categories.models import Category
    from products.models import Product

    categories = list(Category.objects.all())
    children = defaultdict(list)

    for category in categories:
        children[category.parent_id].append(category)

    for group in children.values():
        group.sort(key=lambda c: c.name.lower())

    products = list(
        Product.objects.select_related("category", "brand")
        .prefetch_related("variants")
        .order_by("name")
    )
    by_category = defaultdict(list)

    for product in products:
        by_category[product.category_id].append(product)

    return categories, children, products, by_category


def _walk(children, parent_id=None, depth=0, seen=None):
    """Yield (category, depth) for the whole tree, parents before children."""
    seen = seen if seen is not None else set()

    for category in children.get(parent_id, []):
        if category.pk in seen:  # safety: never loop forever
            continue

        seen.add(category.pk)
        yield category, depth
        yield from _walk(children, category.pk, depth + 1, seen)


def _count_with_subs(category, children, by_category):
    total = len(by_category.get(category.pk, []))

    for child in children.get(category.pk, []):
        total += _count_with_subs(child, children, by_category)

    return total


# ---------------------------------------------------------------- sheet helpers

def _header(ws, titles, widths):
    ws.append(titles)

    for col, width in enumerate(widths, start=1):
        cell = ws.cell(row=1, column=col)
        cell.fill, cell.font, cell.border = HEADER_FILL, HEADER_FONT, BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = width

    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"


def _finish(ws, last_col):
    ws.auto_filter.ref = f"A1:{get_column_letter(last_col)}{max(ws.max_row, 1)}"


def _path(category, by_id):
    names, seen = [], set()

    while category is not None and category.pk not in seen:
        seen.add(category.pk)
        names.append(category.name)
        category = by_id.get(category.parent_id)

    return " > ".join(reversed(names))


def _yes_no(value):
    return "Yes" if value else "No"


def _naive(value):
    """Excel cannot store a time zone."""
    return timezone.localtime(value).replace(tzinfo=None) if value else None


# ---------------------------------------------------------------- sheets

def _catalog_sheet(wb, children, by_category):
    ws = wb.active
    ws.title = "Catalog"
    ws.sheet_properties.outlinePr.summaryBelow = False  # [-] button sits on the parent row
    _header(ws, ["Name", "Category", "Type", "Brand", "MRP", "Selling price", "Stock", "Status", "Active"],
            [48, 26, 14, 18, 14, 14, 10, 14, 9])
    ws.freeze_panes = "B2"

    def add_products(category, depth):
        for product in by_category.get(category.pk, []):
            stock = product.total_stock
            status = product.stock_status
            row = [
                product.name, category.name, "Product", product.brand.name if product.brand else "",
                product.price, product.selling_price, stock, STOCK_TEXT[status],
                _yes_no(product.is_active),
            ]
            ws.append(row)
            r = ws.max_row
            ws.row_dimensions[r].outlineLevel = min(depth + 1, 7)
            ws.cell(r, 1).alignment = Alignment(indent=(depth + 1) * 2)
            ws.cell(r, 5).number_format = ws.cell(r, 6).number_format = RUPEE
            ws.cell(r, 8).fill = STOCK_FILLS[status]

            for col in range(1, 10):
                ws.cell(r, col).border = BORDER

    def add_category(category, depth):
        ws.append([category.name, category.name, "Category", "", "", "", "", "", _yes_no(category.is_active)])
        r = ws.max_row
        ws.row_dimensions[r].outlineLevel = min(depth, 7)
        fill = PatternFill("solid", fgColor=LEVEL_FILLS[min(depth, len(LEVEL_FILLS) - 1)])
        ws.cell(r, 1).alignment = Alignment(indent=depth * 2)

        for col in range(1, 10):
            ws.cell(r, col).fill = fill
            ws.cell(r, col).font = Font(bold=True)
            ws.cell(r, col).border = BORDER

        add_products(category, depth)

    for category, depth in _walk(children):
        add_category(category, depth)

    _finish(ws, 9)


def _categories_sheet(wb, categories, children, by_category):
    ws = wb.create_sheet("Categories")
    _header(ws, ["ID", "Full path", "Name", "Parent", "Level", "Products here",
                 "Products incl. sub categories", "Active", "Created"],
            [7, 46, 26, 26, 8, 14, 16, 9, 18])
    by_id = {c.pk: c for c in categories}

    for category, depth in _walk(children):
        parent = by_id.get(category.parent_id)
        ws.append([
            category.pk, _path(category, by_id), category.name,
            parent.name if parent else "(master category)", depth + 1,
            len(by_category.get(category.pk, [])),
            _count_with_subs(category, children, by_category),
            _yes_no(category.is_active), _naive(category.created_at),
        ])
        ws.cell(ws.max_row, 9).number_format = "yyyy-mm-dd hh:mm"

    _finish(ws, 9)


def _products_sheet(wb, products, by_id):
    ws = wb.create_sheet("Products")
    _header(ws, ["ID", "Name", "Category", "Master category", "Category (full path)", "Brand", "MRP", "Selling price",
                 "Discount %", "Variants", "Stock", "Status", "Rating", "Reviews",
                 "Active", "Featured", "Created"],
            [7, 40, 26, 26, 40, 16, 13, 13, 11, 9, 9, 14, 8, 9, 9, 10, 18])

    for product in products:
        status = product.stock_status
        ws.append([
            product.pk, product.name, product.category.name,
            _path(product.category, by_id).split(" > ")[0], _path(product.category, by_id),
            product.brand.name if product.brand else "",
            product.price, product.selling_price, product.discount_percent,
            len([v for v in product.variants.all() if v.is_active]),
            product.total_stock, STOCK_TEXT[status],
            float(product.avg_rating), product.review_count,
            _yes_no(product.is_active), _yes_no(product.is_featured),
            _naive(product.created_at),
        ])
        r = ws.max_row
        ws.cell(r, 7).number_format = ws.cell(r, 8).number_format = RUPEE
        ws.cell(r, 9).number_format = '0"%"'
        ws.cell(r, 13).number_format = "0.0"
        ws.cell(r, 17).number_format = "yyyy-mm-dd hh:mm"
        ws.cell(r, 12).fill = STOCK_FILLS[status]

    _finish(ws, 17)


def _summary_sheet(wb, categories, products, now):
    ws = wb.create_sheet("Summary", 0)
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 26
    ws["A1"] = "ShopEase catalogue export"
    ws["A1"].font = Font(bold=True, size=14)

    rows = [
        ("Exported on", now.strftime("%d %b %Y, %I:%M %p")),
        ("Master categories", sum(1 for c in categories if c.parent_id is None)),
        ("Sub categories", sum(1 for c in categories if c.parent_id is not None)),
        ("Products", len(products)),
        ("Active products", sum(1 for p in products if p.is_active)),
        ("Low stock products", sum(1 for p in products if p.stock_status == "low")),
        ("Out of stock products", sum(1 for p in products if p.stock_status == "out")),
    ]

    for i, (label, value) in enumerate(rows, start=3):
        ws.cell(i, 1, label).font = Font(bold=True)
        ws.cell(i, 2, value).alignment = Alignment(horizontal="left")


# ---------------------------------------------------------------- the job

def build_workbook(now=None):
    now = timezone.localtime(now or timezone.now())
    categories, children, products, by_category = _load()
    by_id = {c.pk: c for c in categories}

    wb = Workbook()
    _catalog_sheet(wb, children, by_category)
    _categories_sheet(wb, categories, children, by_category)
    _products_sheet(wb, products, by_id)
    _summary_sheet(wb, categories, products, now)
    wb.active = 0

    return wb


def export_catalog(now=None):
    """Create the file. Returns its path."""
    now = timezone.localtime(now or timezone.now())
    path = export_folder() / file_name(now)
    temp = path.with_suffix(".tmp")

    # Write to a temporary name first, so a half written file is never seen
    build_workbook(now).save(temp)
    os.replace(temp, path)

    logger.info("export_catalog: saved %s", path)

    try:
        from audit.utils import log_event

        log_event("export", "Products", summary=f"Catalogue Excel saved: {path.name}",
                  object_type="File", object_repr=path.name)
    except Exception:
        logger.exception("Could not write the audit entry for the Excel export.")

    return path
