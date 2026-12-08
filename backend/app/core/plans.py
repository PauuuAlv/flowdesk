PLAN_TEMPLATES = {
    "basic": {
        "name": "Básico",
        "monthly_price_mxn": 89900,
        "annual_price_mxn": 899000,
        "included_users": 5,
        "max_users": 5,
        "max_clients": 100,
        "max_products": 100,
        "features": ["CRM comercial", "Cotizaciones", "Catálogo de productos", "Roles y permisos"],
        "is_active": True,
    },
    "professional": {
        "name": "Profesional",
        "monthly_price_mxn": 249900,
        "annual_price_mxn": 2499000,
        "included_users": 20,
        "max_users": 20,
        "max_clients": 1000,
        "max_products": 1000,
        "features": ["Todo lo del plan Básico", "Mayor capacidad", "Roles personalizados", "Soporte prioritario"],
        "is_active": True,
    },
    "enterprise": {
        "name": "Empresarial",
        "monthly_price_mxn": 799900,
        "annual_price_mxn": 7999000,
        "included_users": 50,
        "max_users": 500,
        "max_clients": 50000,
        "max_products": 50000,
        "features": ["Todo lo del plan Profesional", "Capacidad empresarial", "Administración avanzada", "Atención especializada"],
        "is_active": True,
    },
}

PLAN_LEVELS = {"basic": 1, "professional": 2, "enterprise": 3}


def get_plan(plan_key: str) -> dict:
    return PLAN_TEMPLATES[plan_key]


def get_plan_price(plan_key: str, billing_cycle: str) -> int:
    """Precio en centavos MXN. Mantener enteros evita errores de redondeo."""
    if billing_cycle not in {"monthly", "annual"}:
        raise ValueError("Unsupported billing cycle")
    return PLAN_TEMPLATES[plan_key][f"{billing_cycle}_price_mxn"]


def is_plan_downgrade(current_plan_key: str, requested_plan_key: str) -> bool:
    """Indica si el cambio reduciría la capacidad contratada."""
    return PLAN_LEVELS[requested_plan_key] < PLAN_LEVELS[current_plan_key]
