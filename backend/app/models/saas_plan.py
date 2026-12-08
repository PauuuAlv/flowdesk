from sqlalchemy import Boolean, Column, DateTime, Integer, JSON, String, func

from app.models.base import Base


class SaaSPlanConfiguration(Base):
    """Configuración global de los planes comerciales de Flowdesk."""

    __tablename__ = "saas_plan_configurations"

    key = Column(String(30), primary_key=True)
    name = Column(String(80), nullable=False)
    monthly_price_mxn = Column(Integer, nullable=False)
    annual_price_mxn = Column(Integer, nullable=False)
    included_users = Column(Integer, nullable=False)
    max_users = Column(Integer, nullable=False)
    max_clients = Column(Integer, nullable=False)
    max_products = Column(Integer, nullable=False)
    features = Column(JSON, nullable=False, default=list)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
