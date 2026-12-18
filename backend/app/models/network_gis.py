from sqlalchemy import (
    Column,
    String,
    Numeric,
    DateTime,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
    func,
)
from backend.app.models.base import Base


class AreaBoundary(Base):
    __tablename__ = "area_boundary"
    __table_args__ = (
        UniqueConstraint("area_id", "division_id", name="uk_area_boundary_division"),
        Index("idx_area_division_name_unique", "division_id", func.lower(Column("area_name", String)), unique=True),
        Index("idx_area_division", "division_id"),
        {"schema": "network_gis"},
    )

    area_id = Column(String(32), primary_key=True)
    area_name = Column(String(64), nullable=False)
    division_id = Column(String(32), nullable=False)
    min_latitude = Column(Numeric(9, 6), nullable=False)
    max_latitude = Column(Numeric(9, 6), nullable=False)
    min_longitude = Column(Numeric(9, 6), nullable=False)
    max_longitude = Column(Numeric(9, 6), nullable=False)
    center_latitude = Column(Numeric(9, 6), nullable=False)
    center_longitude = Column(Numeric(9, 6), nullable=False)
    source_updated_at = Column(DateTime(timezone=True), nullable=False)


class Substation(Base):
    __tablename__ = "substation"
    __table_args__ = (
        UniqueConstraint("substation_id", "division_id", name="uk_substation_division"),
        ForeignKeyConstraint(
            ["area_id", "division_id"],
            ["network_gis.area_boundary.area_id", "network_gis.area_boundary.division_id"],
            name="fk_substation_area_division",
            ondelete="RESTRICT",
        ),
        Index("idx_substation_division", "division_id"),
        Index("idx_substation_area", "area_id"),
        {"schema": "network_gis"},
    )

    substation_id = Column(String(32), primary_key=True)
    division_id = Column(String(32), nullable=False)
    substation_name = Column(String(128), nullable=False)
    area_id = Column(String(32), nullable=False)
    status = Column(String(20), nullable=False)  # ACTIVE, MAINTENANCE, OFFLINE
    latitude = Column(Numeric(9, 6), nullable=False)
    longitude = Column(Numeric(9, 6), nullable=False)
    voltage_kv = Column(Numeric(5, 2), nullable=False, default=33.00)
    capacity_mva = Column(Numeric(6, 2), nullable=False, default=15.00)
    source_updated_at = Column(DateTime(timezone=True), nullable=False)


class Feeder(Base):
    __tablename__ = "feeder"
    __table_args__ = (
        UniqueConstraint("feeder_id", "division_id", name="uk_feeder_division"),
        ForeignKeyConstraint(
            ["substation_id", "division_id"],
            ["network_gis.substation.substation_id", "network_gis.substation.division_id"],
            name="fk_feeder_substation_division",
            ondelete="RESTRICT",
        ),
        Index("idx_feeder_substation", "substation_id"),
        Index("idx_feeder_division", "division_id"),
        {"schema": "network_gis"},
    )

    feeder_id = Column(String(32), primary_key=True)
    substation_id = Column(String(32), nullable=False)
    division_id = Column(String(32), nullable=False)
    feeder_name = Column(String(128), nullable=False)
    status = Column(String(20), nullable=False)  # ENERGIZED, TRIPPED, PLANNED_SHUTDOWN
    operating_voltage_kv = Column(Numeric(5, 2), nullable=False, default=11.00)
    max_capacity_amps = Column(Numeric(6, 2), nullable=False, default=400.00)
    source_updated_at = Column(DateTime(timezone=True), nullable=False)


class Transformer(Base):
    __tablename__ = "transformer"
    __table_args__ = (
        UniqueConstraint("transformer_id", "division_id", name="uk_transformer_division"),
        ForeignKeyConstraint(
            ["feeder_id", "division_id"],
            ["network_gis.feeder.feeder_id", "network_gis.feeder.division_id"],
            name="fk_transformer_feeder_division",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["area_id", "division_id"],
            ["network_gis.area_boundary.area_id", "network_gis.area_boundary.division_id"],
            name="fk_transformer_area_division",
            ondelete="RESTRICT",
        ),
        Index("idx_dts_feeder", "feeder_id"),
        Index("idx_dts_code", "transformer_code"),
        Index("idx_dts_coords", "latitude", "longitude"),
        Index("idx_dts_division", "division_id"),
        {"schema": "network_gis"},
    )

    transformer_id = Column(String(32), primary_key=True)
    feeder_id = Column(String(32), nullable=False)
    transformer_code = Column(String(64), nullable=False, unique=True)
    division_id = Column(String(32), nullable=False)
    area_id = Column(String(32), nullable=False)
    status = Column(String(20), nullable=False)  # IN_SERVICE, FAILED, ISOLATED
    capacity_kva = Column(Numeric(6, 2), nullable=False, default=100.00)
    latitude = Column(Numeric(9, 6), nullable=False)
    longitude = Column(Numeric(9, 6), nullable=False)
    source_updated_at = Column(DateTime(timezone=True), nullable=False)


class Pole(Base):
    __tablename__ = "pole"
    __table_args__ = (
        UniqueConstraint("pole_id", "division_id", name="uk_pole_division"),
        ForeignKeyConstraint(
            ["transformer_id", "division_id"],
            ["network_gis.transformer.transformer_id", "network_gis.transformer.division_id"],
            name="fk_pole_transformer_division",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(transformer_id IS NOT NULL AND mapping_status = 'MAPPED') OR "
            "(transformer_id IS NULL AND mapping_status != 'MAPPED')",
            name="chk_pole_mapping",
        ),
        Index("idx_pole_transformer", "transformer_id"),
        Index("idx_pole_coords", "latitude", "longitude"),
        Index("idx_pole_division", "division_id"),
        Index("idx_pole_mapping_status", "mapping_status"),
        {"schema": "network_gis"},
    )

    pole_id = Column(String(32), primary_key=True)
    transformer_id = Column(String(32), nullable=True)  # Nullable for unmapped poles
    division_id = Column(String(32), nullable=False)
    pole_code = Column(String(64), nullable=False)
    pole_type = Column(String(32), nullable=False)  # CONCRETE_PSCC, STEEL_TUBULAR, RAIL_POLE
    status = Column(String(20), nullable=False)  # ACTIVE, DAMAGED, REPLACED
    mapping_status = Column(String(24), nullable=False, default="MAPPED")  # MAPPED, UNRESOLVED_SURVEY, FIELD_AUDIT_PENDING
    latitude = Column(Numeric(9, 6), nullable=False)
    longitude = Column(Numeric(9, 6), nullable=False)
    source_updated_at = Column(DateTime(timezone=True), nullable=False)
