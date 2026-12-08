from sqlalchemy.orm import Session

from app.core.plans import PLAN_TEMPLATES
from app.models.saas_plan import SaaSPlanConfiguration


EDITABLE_FIELDS = (
    "name", "monthly_price_mxn", "annual_price_mxn", "included_users",
    "max_users", "max_clients", "max_products", "features", "is_active",
)


def sync_plan_catalog(db: Session) -> None:
    """Crea configuraciones faltantes y carga el catálogo persistido en memoria."""
    for key, defaults in PLAN_TEMPLATES.items():
        item = db.query(SaaSPlanConfiguration).filter(SaaSPlanConfiguration.key == key).first()
        if item is None:
            item = SaaSPlanConfiguration(key=key, **{field: defaults[field] for field in EDITABLE_FIELDS})
            db.add(item)
    db.commit()
    load_plan_catalog(db)


def load_plan_catalog(db: Session) -> None:
    for item in db.query(SaaSPlanConfiguration).all():
        if item.key not in PLAN_TEMPLATES:
            continue
        PLAN_TEMPLATES[item.key].update({field: getattr(item, field) for field in EDITABLE_FIELDS})


def update_plan_cache(item: SaaSPlanConfiguration) -> None:
    PLAN_TEMPLATES[item.key].update({field: getattr(item, field) for field in EDITABLE_FIELDS})
