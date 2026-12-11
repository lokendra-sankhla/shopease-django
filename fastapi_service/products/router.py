from fastapi import APIRouter, Depends, HTTPException

from fastapi_service.dependencies import database_connection
from fastapi_service.products.services import (
    get_all_products,
    get_product_by_id,
)

router = APIRouter()


@router.get("/")
def list_products(db=Depends(database_connection)):
    products = get_all_products()

    return {
        "status": True,
        "message": "Products fetched successfully",
        "data": products,
    }


@router.get("/{product_id}")
def product_detail(product_id: int, db=Depends(database_connection)):
    product = get_product_by_id(product_id)

    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    return {
        "status": True,
        "message": "Product fetched successfully",
        "data": product,
    }