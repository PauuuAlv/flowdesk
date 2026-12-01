import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.currencies import tenant_currency
from app.core.database import get_db
from app.models.product import Product
from app.models.supplier import Supplier, SupplierProduct
from app.models.user import User
from app.repositories.supplier_repository import SupplierProductRepository, SupplierRepository
from app.schemas.supplier import (
    CreateSupplierRequest,
    SupplierProductPayload,
    SupplierProductResponse,
    SupplierResponse,
    UpdateSupplierRequest,
    UpdateSupplierStatusRequest,
)
from app.security.permissions import require_permission
from app.services.quantities import allows_fractions, ensure_quantity_allowed

router = APIRouter()
# Montado en /api/products/{product_id}/suppliers: proveedores de un producto.
product_suppliers_router = APIRouter()

DUPLICATE_TAX_ID = "Supplier tax id already exists"
DUPLICATE_PRODUCT = "Product already registered for this supplier"


def _serialize(supplier: Supplier) -> SupplierResponse:
    return SupplierResponse(
        id=str(supplier.id),
        company_name=supplier.company_name,
        tax_id=supplier.tax_id,
        contact_name=supplier.contact_name,
        email=supplier.email,
        phone=supplier.phone,
        website=supplier.website,
        address=supplier.address,
        payment_terms=supplier.payment_terms,
        credit_days=supplier.credit_days,
        lead_time_days=supplier.lead_time_days,
        currency=supplier.currency,
        status=supplier.status,
        notes=supplier.notes,
        product_count=len(supplier.products),
        created_at=supplier.created_at,
        updated_at=supplier.updated_at,
    )


def _serialize_item(item: SupplierProduct) -> SupplierProductResponse:
    lead_time = item.lead_time_days if item.lead_time_days is not None else item.supplier.lead_time_days
    return SupplierProductResponse(
        id=str(item.id),
        supplier_id=str(item.supplier_id),
        supplier_name=item.supplier.company_name,
        supplier_status=item.supplier.status,
        product_id=str(item.product_id),
        product_name=item.product.name,
        product_sku=item.product.sku,
        product_status=item.product.status,
        product_allows_fractions=allows_fractions(item.product),
        supplier_sku=item.supplier_sku,
        cost=item.cost,
        currency=item.currency,
        lead_time_days=item.lead_time_days,
        effective_lead_time_days=lead_time,
        min_order_quantity=item.min_order_quantity,
        notes=item.notes,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _parse_uuid(value: str, detail: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _supplier_or_404(db: Session, tenant_id, supplier_id: uuid.UUID) -> Supplier:
    supplier = SupplierRepository(db).get(tenant_id, supplier_id)
    if not supplier:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier not found")
    return supplier


def _ensure_unique_tax_id(db: Session, tenant_id, tax_id: str | None, current_id=None) -> None:
    if not tax_id:
        return
    duplicate = SupplierRepository(db).find_by_tax_id(tenant_id, tax_id)
    if duplicate and duplicate.id != current_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=DUPLICATE_TAX_ID)


def _commit(db: Session, conflict_detail: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail)


# --- Proveedores ------------------------------------------------------------

@router.get("", response_model=list[SupplierResponse])
def list_suppliers(
    search: str | None = Query(default=None, max_length=120),
    supplier_status: str | None = Query(default=None, alias="status", pattern="^(active|inactive)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.view")),
):
    suppliers = SupplierRepository(db).list_filtered(
        current_user.tenant_id, search=search, status=supplier_status
    )
    return [_serialize(supplier) for supplier in suppliers]


@router.post("", response_model=SupplierResponse, status_code=status.HTTP_201_CREATED)
def create_supplier(
    payload: CreateSupplierRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.create")),
):
    _ensure_unique_tax_id(db, current_user.tenant_id, payload.tax_id)
    values = payload.model_dump()
    values["currency"] = payload.currency or tenant_currency(db, current_user.tenant_id)
    supplier = Supplier(tenant_id=current_user.tenant_id, status="active", **values)
    db.add(supplier)
    _commit(db, DUPLICATE_TAX_ID)
    db.refresh(supplier)
    return _serialize(supplier)


@router.get("/offers", response_model=list[SupplierProductResponse])
def list_supplier_offers(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.view")),
):
    """Todos los costos registrados de proveedores activos (qué proveedor surte qué
    producto). Lo usa el formulario de órdenes de compra para filtrar proveedores,
    cotizaciones y productos entre sí. Va antes de /{supplier_id} para que
    "offers" no se interprete como un identificador."""
    items = (
        db.query(SupplierProduct)
        .join(Supplier, Supplier.id == SupplierProduct.supplier_id)
        .filter(SupplierProduct.tenant_id == current_user.tenant_id, Supplier.status == "active")
        .order_by(SupplierProduct.cost.asc())
        .all()
    )
    return [_serialize_item(item) for item in items]


@router.get("/{supplier_id}", response_model=SupplierResponse)
def get_supplier(
    supplier_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.view")),
):
    return _serialize(_supplier_or_404(db, current_user.tenant_id, supplier_id))


@router.patch("/{supplier_id}", response_model=SupplierResponse)
def update_supplier(
    supplier_id: uuid.UUID,
    payload: UpdateSupplierRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.update")),
):
    supplier = _supplier_or_404(db, current_user.tenant_id, supplier_id)
    _ensure_unique_tax_id(db, current_user.tenant_id, payload.tax_id, supplier.id)
    values = payload.model_dump()
    values["currency"] = payload.currency or supplier.currency
    for field, value in values.items():
        setattr(supplier, field, value)
    _commit(db, DUPLICATE_TAX_ID)
    db.refresh(supplier)
    return _serialize(supplier)


@router.patch("/{supplier_id}/status", response_model=SupplierResponse)
def update_supplier_status(
    supplier_id: uuid.UUID,
    payload: UpdateSupplierStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.delete")),
):
    supplier = _supplier_or_404(db, current_user.tenant_id, supplier_id)
    supplier.status = payload.status
    db.commit()
    db.refresh(supplier)
    return _serialize(supplier)


# --- Productos que surte el proveedor (precios de compra) -------------------

def _product_or_422(db: Session, tenant_id, product_id: str) -> Product:
    product_uuid = _parse_uuid(product_id, "Invalid product")
    product = db.query(Product).filter(Product.tenant_id == tenant_id, Product.id == product_uuid).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid product")
    return product


def _item_or_404(db: Session, tenant_id, supplier_id: uuid.UUID, item_id: uuid.UUID) -> SupplierProduct:
    item = SupplierProductRepository(db).get_for_supplier(tenant_id, supplier_id, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier product not found")
    return item


@router.get("/{supplier_id}/products", response_model=list[SupplierProductResponse])
def list_supplier_products(
    supplier_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.view")),
):
    _supplier_or_404(db, current_user.tenant_id, supplier_id)
    items = SupplierProductRepository(db).list_for_supplier(current_user.tenant_id, supplier_id)
    return [_serialize_item(item) for item in items]


@router.post(
    "/{supplier_id}/products",
    response_model=SupplierProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_supplier_product(
    supplier_id: uuid.UUID,
    payload: SupplierProductPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.update")),
):
    supplier = _supplier_or_404(db, current_user.tenant_id, supplier_id)
    product = _product_or_422(db, current_user.tenant_id, payload.product_id)
    ensure_quantity_allowed(product, payload.min_order_quantity, field="min_order_quantity")
    if SupplierProductRepository(db).find_by_product(current_user.tenant_id, supplier.id, product.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=DUPLICATE_PRODUCT)
    values = payload.model_dump(exclude={"product_id"})
    values["currency"] = payload.currency or supplier.currency
    item = SupplierProduct(
        tenant_id=current_user.tenant_id, supplier_id=supplier.id, product_id=product.id, **values
    )
    db.add(item)
    _commit(db, DUPLICATE_PRODUCT)
    db.refresh(item)
    return _serialize_item(item)


@router.patch("/{supplier_id}/products/{item_id}", response_model=SupplierProductResponse)
def update_supplier_product(
    supplier_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: SupplierProductPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.update")),
):
    _supplier_or_404(db, current_user.tenant_id, supplier_id)
    item = _item_or_404(db, current_user.tenant_id, supplier_id, item_id)
    product = _product_or_422(db, current_user.tenant_id, payload.product_id)
    ensure_quantity_allowed(product, payload.min_order_quantity, field="min_order_quantity")
    if product.id != item.product_id:
        duplicate = SupplierProductRepository(db).find_by_product(current_user.tenant_id, supplier_id, product.id)
        if duplicate:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=DUPLICATE_PRODUCT)
    values = payload.model_dump(exclude={"product_id"})
    values["currency"] = payload.currency or item.currency
    item.product_id = product.id
    for field, value in values.items():
        setattr(item, field, value)
    _commit(db, DUPLICATE_PRODUCT)
    db.refresh(item)
    return _serialize_item(item)


@router.delete("/{supplier_id}/products/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_supplier_product(
    supplier_id: uuid.UUID,
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.update")),
):
    _supplier_or_404(db, current_user.tenant_id, supplier_id)
    item = _item_or_404(db, current_user.tenant_id, supplier_id, item_id)
    db.delete(item)
    db.commit()


@product_suppliers_router.get("", response_model=list[SupplierProductResponse])
def list_product_suppliers(
    product_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("suppliers.view")),
):
    """Proveedores que surten un producto (puede no tener ninguno o varios)."""
    product = (
        db.query(Product)
        .filter(Product.tenant_id == current_user.tenant_id, Product.id == product_id)
        .first()
    )
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    items = SupplierProductRepository(db).list_for_product(current_user.tenant_id, product.id)
    return [_serialize_item(item) for item in items]
