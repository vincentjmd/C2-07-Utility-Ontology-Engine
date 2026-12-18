from sqlalchemy import (
    Column,
    String,
    Numeric,
    Text,
    DateTime,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
)
from backend.app.models.base import Base


class Consumer(Base):
    __tablename__ = "consumer"
    __table_args__ = (
        UniqueConstraint("customer_id", "division_id", name="uk_consumer_division"),
        Index("idx_consumer_division", "division_id"),
        Index("idx_consumer_status", "account_status"),
        {"schema": "cis"},
    )

    customer_id = Column(String(32), primary_key=True)
    division_id = Column(String(32), nullable=False)
    customer_name = Column(String(128), nullable=False)
    account_status = Column(String(20), nullable=False)  # ACTIVE, SUSPENDED, DISCONNECTED
    consumer_category = Column(String(32), nullable=False)  # DOMESTIC, COMMERCIAL, INDUSTRIAL, AGRICULTURAL
    sanctioned_load_kw = Column(Numeric(6, 2), nullable=False, default=3.00)
    billing_address = Column(Text, nullable=False)
    contact_phone_mask = Column(String(20), nullable=False)
    source_updated_at = Column(DateTime(timezone=True), nullable=False)


class ServiceConnection(Base):
    __tablename__ = "service_connection"
    __table_args__ = (
        ForeignKeyConstraint(
            ["pole_id", "division_id"],
            ["network_gis.pole.pole_id", "network_gis.pole.division_id"],
            name="fk_conn_pole_division",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["customer_id", "division_id"],
            ["cis.consumer.customer_id", "cis.consumer.division_id"],
            name="fk_conn_customer_division",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "((pole_id IS NOT NULL AND connection_status != 'PENDING_POLE_ALLOCATION') OR "
            "(pole_id IS NULL AND connection_status = 'PENDING_POLE_ALLOCATION'))",
            name="chk_conn_pole",
        ),
        Index("idx_conn_pole", "pole_id"),
        Index("idx_conn_customer", "customer_id"),
        Index("idx_conn_division", "division_id"),
        {"schema": "cis"},
    )

    connection_id = Column(String(32), primary_key=True)
    pole_id = Column(String(32), nullable=True)
    customer_id = Column(String(32), nullable=False)
    division_id = Column(String(32), nullable=False)
    connection_status = Column(String(32), nullable=False, default="CONNECTED")  # CONNECTED, PENDING_POLE_ALLOCATION, DISCONNECTED_DEFAULT
    meter_number = Column(String(64), nullable=False, unique=True)
    phase_type = Column(String(16), nullable=False)  # 1_PHASE, 3_PHASE
    source_updated_at = Column(DateTime(timezone=True), nullable=False)


class Complaint(Base):
    __tablename__ = "complaint"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "division_id"],
            ["cis.consumer.customer_id", "cis.consumer.division_id"],
            name="fk_complaint_customer_division",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["related_outage_id", "division_id"],
            ["oms.outage.outage_id", "oms.outage.division_id"],
            name="fk_complaint_outage_division",
            ondelete="SET NULL (related_outage_id)",
        ),
        Index("idx_complaint_customer", "customer_id"),
        Index("idx_complaint_outage", "related_outage_id"),
        Index("idx_complaint_division", "division_id"),
        Index("idx_complaint_status", "status"),
        {"schema": "cis"},
    )

    complaint_id = Column(String(32), primary_key=True)
    customer_id = Column(String(32), nullable=False)
    division_id = Column(String(32), nullable=False)
    related_outage_id = Column(String(32), nullable=True)
    category = Column(String(32), nullable=False)  # NO_POWER, VOLTAGE_FLUCTUATION, SPARKING, BILLING
    status = Column(String(20), nullable=False)  # REGISTERED, ACKNOWLEDGED, IN_PROGRESS, RESOLVED
    complaint_text = Column(Text, nullable=False)
    complaint_created_at = Column(DateTime(timezone=True), nullable=False)
    complaint_updated_at = Column(DateTime(timezone=True), nullable=False)
