from sqlalchemy import (
    Column,
    String,
    DateTime,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
)
from backend.app.models.base import Base


class Outage(Base):
    __tablename__ = "outage"
    __table_args__ = (
        UniqueConstraint("outage_id", "division_id", name="uk_outage_division"),
        ForeignKeyConstraint(
            ["affected_transformer_id", "division_id"],
            ["network_gis.transformer.transformer_id", "network_gis.transformer.division_id"],
            name="fk_outage_transformer_division",
            ondelete="SET NULL (affected_transformer_id)",
        ),
        ForeignKeyConstraint(
            ["affected_feeder_id", "division_id"],
            ["network_gis.feeder.feeder_id", "network_gis.feeder.division_id"],
            name="fk_outage_feeder_division",
            ondelete="SET NULL (affected_feeder_id)",
        ),
        CheckConstraint(
            "affected_transformer_id IS NOT NULL OR affected_feeder_id IS NOT NULL",
            name="chk_affected_asset",
        ),
        Index("idx_outage_transformer", "affected_transformer_id"),
        Index("idx_outage_feeder", "affected_feeder_id"),
        Index("idx_outage_division", "division_id"),
        Index("idx_outage_status", "status"),
        {"schema": "oms"},
    )

    outage_id = Column(String(32), primary_key=True)
    division_id = Column(String(32), nullable=False)
    affected_transformer_id = Column(String(32), nullable=True)
    affected_feeder_id = Column(String(32), nullable=True)
    status = Column(String(20), nullable=False)  # ACTIVE, PARTIALLY_RESTORED, RESTORED, CANCELLED
    cause_code = Column(String(64), nullable=False)  # EQUIPMENT_FAILURE, TREE_FALL, LINE_FAULT, PLANNED_MAINTENANCE
    outage_start_at = Column(DateTime(timezone=True), nullable=False)
    restoration_at = Column(DateTime(timezone=True), nullable=True)  # NULL when active. Never invented.
    source_updated_at = Column(DateTime(timezone=True), nullable=False)
