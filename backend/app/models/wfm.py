from sqlalchemy import (
    Column,
    String,
    DateTime,
    ForeignKeyConstraint,
    Index,
)
from backend.app.models.base import Base


class WorkOrder(Base):
    __tablename__ = "work_order"
    __table_args__ = (
        ForeignKeyConstraint(
            ["outage_id", "division_id"],
            ["oms.outage.outage_id", "oms.outage.division_id"],
            name="fk_work_order_outage_division",
            ondelete="RESTRICT",
        ),
        Index("idx_wo_outage", "outage_id"),
        Index("idx_wo_division", "division_id"),
        Index("idx_wo_status", "status"),
        {"schema": "wfm"},
    )

    work_order_id = Column(String(32), primary_key=True)
    outage_id = Column(String(32), nullable=False)
    division_id = Column(String(32), nullable=False)
    status = Column(String(20), nullable=False)  # CREATED, ASSIGNED, EN_ROUTE, ON_SITE, COMPLETED
    restoration_status = Column(String(32), nullable=False)  # PENDING_INSPECTION, REPAIRING, TESTING, POWER_RESTORED
    assigned_crew_id = Column(String(32), nullable=False)
    priority = Column(String(16), nullable=False)  # HIGH, MEDIUM, CRITICAL
    source_updated_at = Column(DateTime(timezone=True), nullable=False)
