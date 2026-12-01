import uuid

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.supplier import Supplier, SupplierProduct
from app.repositories.base import TenantScopedRepository


class SupplierRepository(TenantScopedRepository[Supplier]):
    model = Supplier

    def __init__(self, db: Session):
        super().__init__(db)

    def list_filtered(
        self,
        tenant_id: uuid.UUID,
        *,
        search: str | None = None,
        status: str | None = None,
    ) -> list[Supplier]:
        query = self._base_query(tenant_id)
        if search:
            term = f"%{search.strip()}%"
            query = query.filter(
                or_(
                    Supplier.company_name.ilike(term),
                    Supplier.contact_name.ilike(term),
                    Supplier.email.ilike(term),
                    Supplier.tax_id.ilike(term),
                )
            )
        if status:
            query = query.filter(Supplier.status == status)
        return query.order_by(Supplier.company_name.asc()).all()

    def find_by_tax_id(self, tenant_id: uuid.UUID, tax_id: str) -> Supplier | None:
        return self._base_query(tenant_id).filter(Supplier.tax_id == tax_id).first()


class SupplierProductRepository(TenantScopedRepository[SupplierProduct]):
    model = SupplierProduct

    def __init__(self, db: Session):
        super().__init__(db)

    def list_for_supplier(self, tenant_id: uuid.UUID, supplier_id: uuid.UUID) -> list[SupplierProduct]:
        return (
            self._base_query(tenant_id)
            .filter(SupplierProduct.supplier_id == supplier_id)
            .order_by(SupplierProduct.created_at.asc())
            .all()
        )

    def list_for_product(self, tenant_id: uuid.UUID, product_id: uuid.UUID) -> list[SupplierProduct]:
        return (
            self._base_query(tenant_id)
            .join(Supplier, Supplier.id == SupplierProduct.supplier_id)
            .filter(SupplierProduct.product_id == product_id)
            .order_by(SupplierProduct.cost.asc(), Supplier.company_name.asc())
            .all()
        )

    def get_for_supplier(
        self, tenant_id: uuid.UUID, supplier_id: uuid.UUID, item_id: uuid.UUID
    ) -> SupplierProduct | None:
        return (
            self._base_query(tenant_id)
            .filter(SupplierProduct.supplier_id == supplier_id, SupplierProduct.id == item_id)
            .first()
        )

    def find_by_product(
        self, tenant_id: uuid.UUID, supplier_id: uuid.UUID, product_id: uuid.UUID
    ) -> SupplierProduct | None:
        return (
            self._base_query(tenant_id)
            .filter(SupplierProduct.supplier_id == supplier_id, SupplierProduct.product_id == product_id)
            .first()
        )
