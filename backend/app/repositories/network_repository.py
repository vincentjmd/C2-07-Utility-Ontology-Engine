"""Deterministic SQL Repository for Utility Network Hierarchy Traversal.

Strict constraints:
- Parameterized SQL queries only (no dynamic string interpolation).
- Deterministic execution through asyncpg (gateway_app_role).
- Enforces caller's division authorization scope. Never trusts user-supplied division inputs.
- Explicit handling of unmapped poles, pending service connections, and missing parents.
"""

from decimal import Decimal
from typing import Dict, List, Optional, Any
import re
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.schemas.range_filter import build_sql_range_clauses
from backend.app.schemas.hierarchy import (
    TopologyStatus,
    SubstationNode,
    FeederNode,
    TransformerNode,
    PoleNode,
    ServiceConnectionNode,
    ConsumerNode,
    ConsumerUpstreamHierarchyResponse,
    FeederDownstreamTreeResponse,
    SubstationDownstreamTreeResponse,
    TransformerHierarchyResponse,
    PoleConnectedConsumersResponse,
    TransformerTreeNode,
    PoleTreeNode,
    FeederTreeNode,
    ConsumerDirectoryItem,
    ConsumerDirectoryResponse,
    ConsumerComplaintItem,
    ComplaintListResponse,
)


class EntityNotFoundError(Exception):
    """Raised when the requested network entity does not exist."""
    pass


class DivisionAccessDeniedError(Exception):
    """Raised when the requested entity is outside the caller's authorized division scope."""
    pass


def mask_contact_phone(raw: Optional[str]) -> Optional[str]:
    """Partially mask telephone numbers to prevent PII exposure (e.g. +91-98XXX-XXXXX)."""
    if not raw:
        return "+91-98XXX-XXXXX"
    s = str(raw).strip()
    if "XXX" in s:
        return s
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 12 and digits.startswith("91"):
        return f"+91-{digits[2:4]}XXX-XXXXX"
    elif len(digits) >= 10:
        return f"+91-{digits[:2]}XXX-XXXXX"
    return "+91-98XXX-XXXXX"


class NetworkRepository:
    """Repository providing deterministic hierarchy queries across network_gis and cis schemas."""

    def __init__(self, session: AsyncSession):
        self.session = session

    # -------------------------------------------------------------------------
    # Upstream Traversal: Consumer -> Connection -> Pole -> DTS -> Feeder -> Substation
    # -------------------------------------------------------------------------

    async def get_consumer_upstream_hierarchy(
        self,
        customer_id: str,
        division_scope: str = "ALL"
    ) -> ConsumerUpstreamHierarchyResponse:
        """Trace upstream electrical supply hierarchy from a single consumer account.

        Parameters:
            customer_id: The unique consumer identifier (e.g. 'CONS-VSP-0000001').
            division_scope: Caller's verified division scope from authenticated token (e.g. 'VISAKHAPATNAM-CENTRAL' or 'ALL').
        """
        # Step 1: Fetch consumer with parameterized query
        consumer_query = text(
            """
            SELECT customer_id, customer_name, division_id, account_status,
                   consumer_category, sanctioned_load_kw, billing_address,
                   contact_phone_mask, source_updated_at
            FROM cis.consumer
            WHERE customer_id = :customer_id;
            """
        )
        c_res = await self.session.execute(consumer_query, {"customer_id": customer_id})
        c_row = c_res.mappings().first()

        if not c_row:
            raise EntityNotFoundError(f"Consumer '{customer_id}' not found.")

        # Division scope authorization check
        if division_scope != "ALL" and c_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Consumer '{customer_id}' belongs to division '{c_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        consumer_node = ConsumerNode(
            customer_id=c_row["customer_id"],
            customer_name=c_row["customer_name"],
            division_id=c_row["division_id"],
            account_status=c_row["account_status"],
            consumer_category=c_row["consumer_category"],
            sanctioned_load_kw=Decimal(str(c_row["sanctioned_load_kw"])),
            billing_address=c_row["billing_address"],
            contact_phone_mask=mask_contact_phone(c_row["contact_phone_mask"]),
            source_updated_at=c_row["source_updated_at"],
        )

        path_summary = [consumer_node.customer_id]

        # Step 2: Fetch service connection
        conn_query = text(
            """
            SELECT connection_id, customer_id, pole_id, division_id,
                   connection_status, meter_number, phase_type, source_updated_at
            FROM cis.service_connection
            WHERE customer_id = :customer_id;
            """
        )
        conn_res = await self.session.execute(conn_query, {"customer_id": customer_id})
        conn_row = conn_res.mappings().first()

        if not conn_row:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_NO_SERVICE_CONNECTION,
                missing_parent_entity=None,
                gap_reason=f"Consumer '{customer_id}' has no active service connection record in cis.service_connection.",
                consumer=consumer_node,
                path_summary=path_summary,
            )

        conn_node = ServiceConnectionNode(
            connection_id=conn_row["connection_id"],
            customer_id=conn_row["customer_id"],
            pole_id=conn_row["pole_id"],
            division_id=conn_row["division_id"],
            connection_status=conn_row["connection_status"],
            meter_number=conn_row["meter_number"],
            phase_type=conn_row["phase_type"],
            source_updated_at=conn_row["source_updated_at"],
        )
        path_summary.append(conn_node.connection_id)

        # Handle pending pole allocation gap
        if not conn_node.pole_id:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_PENDING_POLE,
                missing_parent_entity=None,
                gap_reason=(
                    f"Service connection '{conn_node.connection_id}' is in '{conn_node.connection_status}' status. "
                    "No physical pole link exists in GIS records."
                ),
                consumer=consumer_node,
                service_connection=conn_node,
                path_summary=path_summary,
            )

        # Step 3: Fetch pole
        pole_query = text(
            """
            SELECT pole_id, transformer_id, division_id, pole_code,
                   pole_type, status, mapping_status, latitude, longitude, source_updated_at
            FROM network_gis.pole
            WHERE pole_id = :pole_id;
            """
        )
        p_res = await self.session.execute(pole_query, {"pole_id": conn_node.pole_id})
        p_row = p_res.mappings().first()

        if not p_row:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_MISSING_PARENT,
                missing_parent_entity="pole",
                gap_reason=f"Pole '{conn_node.pole_id}' referenced by connection does not exist in network_gis records.",
                consumer=consumer_node,
                service_connection=conn_node,
                path_summary=path_summary + [conn_node.pole_id],
            )

        pole_node = PoleNode(
            pole_id=p_row["pole_id"],
            transformer_id=p_row["transformer_id"],
            division_id=p_row["division_id"],
            pole_code=p_row["pole_code"],
            pole_type=p_row["pole_type"],
            status=p_row["status"],
            mapping_status=p_row["mapping_status"],
            latitude=Decimal(str(p_row["latitude"])) if p_row["latitude"] is not None else None,
            longitude=Decimal(str(p_row["longitude"])) if p_row["longitude"] is not None else None,
            source_updated_at=p_row["source_updated_at"],
        )
        path_summary.append(pole_node.pole_id)

        # Handle unmapped pole gap (e.g. UNRESOLVED_SURVEY)
        if not pole_node.transformer_id:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_UNRESOLVED_POLE,
                missing_parent_entity=None,
                gap_reason=(
                    f"Topology Gap: Pole '{pole_node.pole_id}' exists in network_gis records, "
                    f"but its upstream distribution transformer relationship is UNRESOLVED "
                    f"(reason: {pole_node.mapping_status}). Parent feeder and substation cannot be determined."
                ),
                consumer=consumer_node,
                service_connection=conn_node,
                pole=pole_node,
                path_summary=path_summary,
            )

        # Step 4: Fetch transformer
        t_query = text(
            """
            SELECT transformer_id, feeder_id, transformer_code, division_id,
                   area_id, status, capacity_kva, latitude, longitude, source_updated_at
            FROM network_gis.transformer
            WHERE transformer_id = :transformer_id OR transformer_code = :transformer_id;
            """
        )
        t_res = await self.session.execute(t_query, {"transformer_id": pole_node.transformer_id})
        t_row = t_res.mappings().first()

        if not t_row:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_MISSING_PARENT,
                missing_parent_entity="transformer",
                gap_reason=f"Transformer '{pole_node.transformer_id}' referenced by pole does not exist in network_gis records.",
                consumer=consumer_node,
                service_connection=conn_node,
                pole=pole_node,
                path_summary=path_summary + [pole_node.transformer_id],
            )

        transformer_node = TransformerNode(
            transformer_id=t_row["transformer_id"],
            feeder_id=t_row["feeder_id"],
            transformer_code=t_row["transformer_code"],
            division_id=t_row["division_id"],
            area_id=t_row["area_id"],
            status=t_row["status"],
            capacity_kva=Decimal(str(t_row["capacity_kva"])),
            latitude=Decimal(str(t_row["latitude"])) if t_row["latitude"] is not None else None,
            longitude=Decimal(str(t_row["longitude"])) if t_row["longitude"] is not None else None,
            source_updated_at=t_row["source_updated_at"],
        )
        path_summary.append(transformer_node.transformer_id)

        # Step 5: Fetch feeder
        f_query = text(
            """
            SELECT feeder_id, substation_id, division_id, feeder_name,
                   status, operating_voltage_kv, max_capacity_amps, source_updated_at
            FROM network_gis.feeder
            WHERE feeder_id = :feeder_id;
            """
        )
        f_res = await self.session.execute(f_query, {"feeder_id": transformer_node.feeder_id})
        f_row = f_res.mappings().first()

        if not f_row:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_MISSING_PARENT,
                missing_parent_entity="feeder",
                gap_reason=f"Feeder '{transformer_node.feeder_id}' referenced by transformer does not exist in network_gis records.",
                consumer=consumer_node,
                service_connection=conn_node,
                pole=pole_node,
                transformer=transformer_node,
                path_summary=path_summary + [transformer_node.feeder_id],
            )

        feeder_node = FeederNode(
            feeder_id=f_row["feeder_id"],
            substation_id=f_row["substation_id"],
            division_id=f_row["division_id"],
            feeder_name=f_row["feeder_name"],
            status=f_row["status"],
            operating_voltage_kv=Decimal(str(f_row["operating_voltage_kv"])),
            max_capacity_amps=Decimal(str(f_row["max_capacity_amps"])),
            source_updated_at=f_row["source_updated_at"],
        )
        path_summary.append(feeder_node.feeder_id)

        # Step 6: Fetch substation
        sub_query = text(
            """
            SELECT substation_id, division_id, substation_name, area_id,
                   status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
            FROM network_gis.substation
            WHERE substation_id = :substation_id;
            """
        )
        sub_res = await self.session.execute(sub_query, {"substation_id": feeder_node.substation_id})
        sub_row = sub_res.mappings().first()

        if not sub_row:
            return ConsumerUpstreamHierarchyResponse(
                customer_id=customer_id,
                division_id=consumer_node.division_id,
                topology_status=TopologyStatus.GAP_MISSING_PARENT,
                missing_parent_entity="substation",
                gap_reason=f"Substation '{feeder_node.substation_id}' referenced by feeder does not exist in network_gis records.",
                consumer=consumer_node,
                service_connection=conn_node,
                pole=pole_node,
                transformer=transformer_node,
                feeder=feeder_node,
                path_summary=path_summary + [feeder_node.substation_id],
            )

        substation_node = SubstationNode(
            substation_id=sub_row["substation_id"],
            division_id=sub_row["division_id"],
            substation_name=sub_row["substation_name"],
            area_id=sub_row["area_id"],
            status=sub_row["status"],
            voltage_kv=Decimal(str(sub_row["voltage_kv"])),
            capacity_mva=Decimal(str(sub_row["capacity_mva"])),
            latitude=Decimal(str(sub_row["latitude"])) if sub_row["latitude"] is not None else None,
            longitude=Decimal(str(sub_row["longitude"])) if sub_row["longitude"] is not None else None,
            source_updated_at=sub_row["source_updated_at"],
        )
        path_summary.append(substation_node.substation_id)

        # Fully connected hierarchy
        return ConsumerUpstreamHierarchyResponse(
            customer_id=customer_id,
            division_id=consumer_node.division_id,
            topology_status=TopologyStatus.CONNECTED,
            missing_parent_entity=None,
            gap_reason=None,
            consumer=consumer_node,
            service_connection=conn_node,
            pole=pole_node,
            transformer=transformer_node,
            feeder=feeder_node,
            substation=substation_node,
            path_summary=path_summary,
        )

    # -------------------------------------------------------------------------
    # Downstream Tree: Feeder -> Transformers -> Poles -> Consumer Counts
    # -------------------------------------------------------------------------

    async def get_feeder_downstream_tree(
        self,
        feeder_id: str,
        division_scope: str = "ALL",
        include_consumers: bool = False
    ) -> FeederDownstreamTreeResponse:
        """Retrieve full downstream hierarchical tree under a single 11kV feeder.

        Parameters:
            feeder_id: The unique feeder identifier (e.g. 'FDR-VSP-001').
            division_scope: Caller's verified division scope from token.
            include_consumers: Whether to populate individual consumer models under each pole.
        """
        # Fetch feeder
        f_query = text(
            """
            SELECT feeder_id, substation_id, division_id, feeder_name,
                   status, operating_voltage_kv, max_capacity_amps, source_updated_at
            FROM network_gis.feeder
            WHERE feeder_id = :feeder_id;
            """
        )
        f_res = await self.session.execute(f_query, {"feeder_id": feeder_id})
        f_row = f_res.mappings().first()

        if not f_row:
            raise EntityNotFoundError(f"Feeder '{feeder_id}' not found.")

        if division_scope != "ALL" and f_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Feeder '{feeder_id}' belongs to division '{f_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        feeder_node = FeederNode(
            feeder_id=f_row["feeder_id"],
            substation_id=f_row["substation_id"],
            division_id=f_row["division_id"],
            feeder_name=f_row["feeder_name"],
            status=f_row["status"],
            operating_voltage_kv=Decimal(str(f_row["operating_voltage_kv"])),
            max_capacity_amps=Decimal(str(f_row["max_capacity_amps"])),
            source_updated_at=f_row["source_updated_at"],
        )

        # Fetch upstream substation
        sub_query = text(
            """
            SELECT substation_id, division_id, substation_name, area_id,
                   status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
            FROM network_gis.substation
            WHERE substation_id = :substation_id;
            """
        )
        sub_res = await self.session.execute(sub_query, {"substation_id": feeder_node.substation_id})
        sub_row = sub_res.mappings().first()
        upstream_substation = None
        if sub_row:
            upstream_substation = SubstationNode(
                substation_id=sub_row["substation_id"],
                division_id=sub_row["division_id"],
                substation_name=sub_row["substation_name"],
                area_id=sub_row["area_id"],
                status=sub_row["status"],
                voltage_kv=Decimal(str(sub_row["voltage_kv"])),
                capacity_mva=Decimal(str(sub_row["capacity_mva"])),
                latitude=Decimal(str(sub_row["latitude"])) if sub_row["latitude"] is not None else None,
                longitude=Decimal(str(sub_row["longitude"])) if sub_row["longitude"] is not None else None,
                source_updated_at=sub_row["source_updated_at"],
            )

        # Fetch transformers under feeder
        t_query = text(
            """
            SELECT transformer_id, feeder_id, transformer_code, division_id,
                   area_id, status, capacity_kva, latitude, longitude, source_updated_at
            FROM network_gis.transformer
            WHERE feeder_id = :feeder_id
            ORDER BY transformer_id;
            """
        )
        t_res = await self.session.execute(t_query, {"feeder_id": feeder_id})
        t_rows = t_res.mappings().all()

        transformer_ids = [r["transformer_id"] for r in t_rows]

        # Fetch poles for all transformers under this feeder
        poles_by_transformer: Dict[str, List[PoleNode]] = {t_id: [] for t_id in transformer_ids}
        all_pole_ids: List[str] = []

        if transformer_ids:
            p_query = text(
                """
                SELECT pole_id, transformer_id, division_id, pole_code,
                       pole_type, status, mapping_status, latitude, longitude, source_updated_at
                FROM network_gis.pole
                WHERE transformer_id = ANY(:transformer_ids)
                ORDER BY pole_id;
                """
            )
            p_res = await self.session.execute(p_query, {"transformer_ids": transformer_ids})
            for p_row in p_res.mappings().all():
                p_node = PoleNode(
                    pole_id=p_row["pole_id"],
                    transformer_id=p_row["transformer_id"],
                    division_id=p_row["division_id"],
                    pole_code=p_row["pole_code"],
                    pole_type=p_row["pole_type"],
                    status=p_row["status"],
                    mapping_status=p_row["mapping_status"],
                    latitude=Decimal(str(p_row["latitude"])) if p_row["latitude"] is not None else None,
                    longitude=Decimal(str(p_row["longitude"])) if p_row["longitude"] is not None else None,
                    source_updated_at=p_row["source_updated_at"],
                )
                poles_by_transformer[p_row["transformer_id"]].append(p_node)
                all_pole_ids.append(p_node.pole_id)

        # Fetch consumer counts per pole
        consumer_counts_by_pole: Dict[str, int] = {p_id: 0 for p_id in all_pole_ids}
        consumers_by_pole: Dict[str, List[ConsumerNode]] = {p_id: [] for p_id in all_pole_ids}

        if all_pole_ids:
            count_query = text(
                """
                SELECT pole_id, count(*) as c_count
                FROM cis.service_connection
                WHERE pole_id = ANY(:pole_ids)
                GROUP BY pole_id;
                """
            )
            count_res = await self.session.execute(count_query, {"pole_ids": all_pole_ids})
            for c_row in count_res.mappings().all():
                consumer_counts_by_pole[c_row["pole_id"]] = c_row["c_count"]

            if include_consumers:
                consumers_query = text(
                    """
                    SELECT c.customer_id, c.customer_name, c.division_id, c.account_status,
                           c.consumer_category, c.sanctioned_load_kw, c.billing_address,
                           c.contact_phone_mask, c.source_updated_at, sc.pole_id
                    FROM cis.consumer c
                    JOIN cis.service_connection sc ON c.customer_id = sc.customer_id
                    WHERE sc.pole_id = ANY(:pole_ids)
                    ORDER BY c.customer_id;
                    """
                )
                cons_res = await self.session.execute(consumers_query, {"pole_ids": all_pole_ids})
                for c_row in cons_res.mappings().all():
                    c_node = ConsumerNode(
                        customer_id=c_row["customer_id"],
                        customer_name=c_row["customer_name"],
                        division_id=c_row["division_id"],
                        account_status=c_row["account_status"],
                        consumer_category=c_row["consumer_category"],
                        sanctioned_load_kw=Decimal(str(c_row["sanctioned_load_kw"])),
                        billing_address=c_row["billing_address"],
                        contact_phone_mask=mask_contact_phone(c_row["contact_phone_mask"]),
                        source_updated_at=c_row["source_updated_at"],
                    )
                    consumers_by_pole[c_row["pole_id"]].append(c_node)

        # Assemble tree nodes
        transformer_tree_nodes: List[TransformerTreeNode] = []
        total_feeder_poles = 0
        total_feeder_consumers = 0

        for t_row in t_rows:
            t_id = t_row["transformer_id"]
            t_node = TransformerNode(
                transformer_id=t_id,
                feeder_id=t_row["feeder_id"],
                transformer_code=t_row["transformer_code"],
                division_id=t_row["division_id"],
                area_id=t_row["area_id"],
                status=t_row["status"],
                capacity_kva=Decimal(str(t_row["capacity_kva"])),
                latitude=Decimal(str(t_row["latitude"])) if t_row["latitude"] is not None else None,
                longitude=Decimal(str(t_row["longitude"])) if t_row["longitude"] is not None else None,
                source_updated_at=t_row["source_updated_at"],
            )

            pole_nodes_for_t = poles_by_transformer.get(t_id, [])
            pole_tree_nodes: List[PoleTreeNode] = []
            t_consumer_count = 0

            for p_node in pole_nodes_for_t:
                p_c_count = consumer_counts_by_pole.get(p_node.pole_id, 0)
                t_consumer_count += p_c_count
                pole_tree_nodes.append(
                    PoleTreeNode(
                        pole=p_node,
                        connected_consumer_count=p_c_count,
                        consumers=consumers_by_pole.get(p_node.pole_id) if include_consumers else None,
                    )
                )

            total_feeder_poles += len(pole_tree_nodes)
            total_feeder_consumers += t_consumer_count

            transformer_tree_nodes.append(
                TransformerTreeNode(
                    transformer=t_node,
                    poles=pole_tree_nodes,
                    total_pole_count=len(pole_tree_nodes),
                    total_consumer_count=t_consumer_count,
                )
            )

        return FeederDownstreamTreeResponse(
            feeder=feeder_node,
            upstream_substation=upstream_substation,
            transformers=transformer_tree_nodes,
            total_transformers=len(transformer_tree_nodes),
            total_poles=total_feeder_poles,
            total_consumers=total_feeder_consumers,
        )

    # -------------------------------------------------------------------------
    # Downstream Tree: Substation -> Feeders -> Transformers -> Poles
    # -------------------------------------------------------------------------

    async def get_substation_downstream_tree(
        self,
        substation_id: str,
        division_scope: str = "ALL",
        include_consumers: bool = False
    ) -> SubstationDownstreamTreeResponse:
        """Retrieve full downstream network tree starting at a 33/11kV Substation."""
        # Fetch substation
        sub_query = text(
            """
            SELECT substation_id, division_id, substation_name, area_id,
                   status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
            FROM network_gis.substation
            WHERE substation_id = :substation_id;
            """
        )
        sub_res = await self.session.execute(sub_query, {"substation_id": substation_id})
        sub_row = sub_res.mappings().first()

        if not sub_row:
            raise EntityNotFoundError(f"Substation '{substation_id}' not found.")

        if division_scope != "ALL" and sub_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Substation '{substation_id}' belongs to division '{sub_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        substation_node = SubstationNode(
            substation_id=sub_row["substation_id"],
            division_id=sub_row["division_id"],
            substation_name=sub_row["substation_name"],
            area_id=sub_row["area_id"],
            status=sub_row["status"],
            voltage_kv=Decimal(str(sub_row["voltage_kv"])),
            capacity_mva=Decimal(str(sub_row["capacity_mva"])),
            latitude=Decimal(str(sub_row["latitude"])) if sub_row["latitude"] is not None else None,
            longitude=Decimal(str(sub_row["longitude"])) if sub_row["longitude"] is not None else None,
            source_updated_at=sub_row["source_updated_at"],
        )

        # Fetch all feeders under this substation
        feeders_query = text(
            """
            SELECT feeder_id
            FROM network_gis.feeder
            WHERE substation_id = :substation_id
            ORDER BY feeder_id;
            """
        )
        f_res = await self.session.execute(feeders_query, {"substation_id": substation_id})
        feeder_ids = [r["feeder_id"] for r in f_res.mappings().all()]

        feeder_tree_nodes: List[FeederTreeNode] = []
        total_sub_transformers = 0
        total_sub_poles = 0
        total_sub_consumers = 0

        for f_id in feeder_ids:
            f_tree = await self.get_feeder_downstream_tree(
                feeder_id=f_id,
                division_scope=division_scope,
                include_consumers=include_consumers,
            )
            feeder_tree_nodes.append(
                FeederTreeNode(
                    feeder=f_tree.feeder,
                    transformers=f_tree.transformers,
                    total_transformer_count=f_tree.total_transformers,
                    total_pole_count=f_tree.total_poles,
                    total_consumer_count=f_tree.total_consumers,
                )
            )
            total_sub_transformers += f_tree.total_transformers
            total_sub_poles += f_tree.total_poles
            total_sub_consumers += f_tree.total_consumers

        return SubstationDownstreamTreeResponse(
            substation=substation_node,
            feeders=feeder_tree_nodes,
            total_feeders=len(feeder_tree_nodes),
            total_transformers=total_sub_transformers,
            total_poles=total_sub_poles,
            total_consumers=total_sub_consumers,
        )

    # -------------------------------------------------------------------------
    # Transformer Traversal: Upstream Feeder/Substation + Downstream Poles
    # -------------------------------------------------------------------------

    async def get_transformer_hierarchy(
        self,
        transformer_id: str,
        division_scope: str = "ALL"
    ) -> TransformerHierarchyResponse:
        """Upstream and downstream traversal for a single distribution transformer."""
        t_query = text(
            """
            SELECT transformer_id, feeder_id, transformer_code, division_id,
                   area_id, status, capacity_kva, latitude, longitude, source_updated_at
            FROM network_gis.transformer
            WHERE transformer_id = :transformer_id OR transformer_code = :transformer_id;
            """
        )
        t_res = await self.session.execute(t_query, {"transformer_id": transformer_id})
        t_row = t_res.mappings().first()

        if not t_row:
            raise EntityNotFoundError(f"Transformer '{transformer_id}' not found.")

        if division_scope != "ALL" and t_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Transformer '{transformer_id}' belongs to division '{t_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        transformer_node = TransformerNode(
            transformer_id=t_row["transformer_id"],
            feeder_id=t_row["feeder_id"],
            transformer_code=t_row["transformer_code"],
            division_id=t_row["division_id"],
            area_id=t_row["area_id"],
            status=t_row["status"],
            capacity_kva=Decimal(str(t_row["capacity_kva"])),
            latitude=Decimal(str(t_row["latitude"])) if t_row["latitude"] is not None else None,
            longitude=Decimal(str(t_row["longitude"])) if t_row["longitude"] is not None else None,
            source_updated_at=t_row["source_updated_at"],
        )

        # Upstream feeder
        f_query = text(
            """
            SELECT feeder_id, substation_id, division_id, feeder_name,
                   status, operating_voltage_kv, max_capacity_amps, source_updated_at
            FROM network_gis.feeder
            WHERE feeder_id = :feeder_id;
            """
        )
        f_res = await self.session.execute(f_query, {"feeder_id": transformer_node.feeder_id})
        f_row = f_res.mappings().first()
        upstream_feeder = None
        upstream_substation = None

        if f_row:
            upstream_feeder = FeederNode(
                feeder_id=f_row["feeder_id"],
                substation_id=f_row["substation_id"],
                division_id=f_row["division_id"],
                feeder_name=f_row["feeder_name"],
                status=f_row["status"],
                operating_voltage_kv=Decimal(str(f_row["operating_voltage_kv"])),
                max_capacity_amps=Decimal(str(f_row["max_capacity_amps"])),
                source_updated_at=f_row["source_updated_at"],
            )

            # Upstream substation
            sub_query = text(
                """
                SELECT substation_id, division_id, substation_name, area_id,
                       status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
                FROM network_gis.substation
                WHERE substation_id = :substation_id;
                """
            )
            sub_res = await self.session.execute(sub_query, {"substation_id": upstream_feeder.substation_id})
            sub_row = sub_res.mappings().first()
            if sub_row:
                upstream_substation = SubstationNode(
                    substation_id=sub_row["substation_id"],
                    division_id=sub_row["division_id"],
                    substation_name=sub_row["substation_name"],
                    area_id=sub_row["area_id"],
                    status=sub_row["status"],
                    voltage_kv=Decimal(str(sub_row["voltage_kv"])),
                    capacity_mva=Decimal(str(sub_row["capacity_mva"])),
                    latitude=Decimal(str(sub_row["latitude"])) if sub_row["latitude"] is not None else None,
                    longitude=Decimal(str(sub_row["longitude"])) if sub_row["longitude"] is not None else None,
                    source_updated_at=sub_row["source_updated_at"],
                )

        # Downstream poles
        p_query = text(
            """
            SELECT pole_id, transformer_id, division_id, pole_code,
                   pole_type, status, mapping_status, latitude, longitude, source_updated_at
            FROM network_gis.pole
            WHERE transformer_id = :transformer_id
            ORDER BY pole_id;
            """
        )
        p_res = await self.session.execute(p_query, {"transformer_id": transformer_node.transformer_id})
        p_rows = p_res.mappings().all()

        pole_ids = [r["pole_id"] for r in p_rows]
        consumer_counts: Dict[str, int] = {p_id: 0 for p_id in pole_ids}

        if pole_ids:
            count_query = text(
                """
                SELECT pole_id, count(*) as c_count
                FROM cis.service_connection
                WHERE pole_id = ANY(:pole_ids)
                GROUP BY pole_id;
                """
            )
            count_res = await self.session.execute(count_query, {"pole_ids": pole_ids})
            for row in count_res.mappings().all():
                consumer_counts[row["pole_id"]] = row["c_count"]

        pole_tree_nodes: List[PoleTreeNode] = []
        total_consumers = 0
        for r in p_rows:
            p_node = PoleNode(
                pole_id=r["pole_id"],
                transformer_id=r["transformer_id"],
                division_id=r["division_id"],
                pole_code=r["pole_code"],
                pole_type=r["pole_type"],
                status=r["status"],
                mapping_status=r["mapping_status"],
                latitude=Decimal(str(r["latitude"])) if r["latitude"] is not None else None,
                longitude=Decimal(str(r["longitude"])) if r["longitude"] is not None else None,
                source_updated_at=r["source_updated_at"],
            )
            c_cnt = consumer_counts.get(p_node.pole_id, 0)
            total_consumers += c_cnt
            pole_tree_nodes.append(PoleTreeNode(pole=p_node, connected_consumer_count=c_cnt))

        return TransformerHierarchyResponse(
            transformer=transformer_node,
            upstream_feeder=upstream_feeder,
            upstream_substation=upstream_substation,
            poles=pole_tree_nodes,
            total_poles=len(pole_tree_nodes),
            total_consumers=total_consumers,
        )

    # -------------------------------------------------------------------------
    # Transformer Detail Retrieval (Entity Details vs. Hierarchy)
    # -------------------------------------------------------------------------

    async def get_transformer_details(
        self,
        transformer_id: str,
        division_scope: str = "ALL"
    ) -> TransformerNode:
        """Retrieve physical attributes, specifications, capacity, and coordinates of a transformer.

        Guarantees:
        - Returns a single TransformerNode.
        - Attributes only (no upstream feeder/substation, no downstream connected poles).
        """
        t_query = text(
            """
            SELECT transformer_id, feeder_id, transformer_code, division_id,
                   area_id, status, capacity_kva, latitude, longitude, source_updated_at
            FROM network_gis.transformer
            WHERE transformer_id = :transformer_id OR transformer_code = :transformer_id;
            """
        )
        t_res = await self.session.execute(t_query, {"transformer_id": transformer_id})
        t_row = t_res.mappings().first()

        if not t_row:
            raise EntityNotFoundError(f"Transformer '{transformer_id}' not found.")

        if division_scope != "ALL" and t_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Transformer '{transformer_id}' belongs to division '{t_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        return TransformerNode(
            transformer_id=t_row["transformer_id"],
            feeder_id=t_row["feeder_id"],
            transformer_code=t_row["transformer_code"],
            division_id=t_row["division_id"],
            area_id=t_row["area_id"],
            status=t_row["status"],
            capacity_kva=Decimal(str(t_row["capacity_kva"])),
            latitude=Decimal(str(t_row["latitude"])) if t_row["latitude"] is not None else None,
            longitude=Decimal(str(t_row["longitude"])) if t_row["longitude"] is not None else None,
            source_updated_at=t_row["source_updated_at"],
        )

    # -------------------------------------------------------------------------
    # Pole Detail Retrieval (Entity Details vs. Relationship)
    # -------------------------------------------------------------------------

    async def get_pole_details(
        self,
        pole_id: str,
        division_scope: str = "ALL"
    ) -> PoleNode:
        """Retrieve physical attributes, coordinates, and GIS mapping status for a pole."""
        p_query = text(
            """
            SELECT pole_id, transformer_id, division_id, pole_code,
                   pole_type, status, mapping_status, latitude, longitude, source_updated_at
            FROM network_gis.pole
            WHERE pole_id = :pole_id OR pole_code = :pole_id;
            """
        )
        p_res = await self.session.execute(p_query, {"pole_id": pole_id})
        p_row = p_res.mappings().first()

        if not p_row:
            raise EntityNotFoundError(f"Pole '{pole_id}' not found.")

        if division_scope != "ALL" and p_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Pole '{pole_id}' belongs to division '{p_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        return PoleNode(
            pole_id=p_row["pole_id"],
            transformer_id=p_row["transformer_id"],
            division_id=p_row["division_id"],
            pole_code=p_row["pole_code"],
            pole_type=p_row["pole_type"],
            status=p_row["status"],
            mapping_status=p_row["mapping_status"],
            latitude=Decimal(str(p_row["latitude"])) if p_row["latitude"] is not None else None,
            longitude=Decimal(str(p_row["longitude"])) if p_row["longitude"] is not None else None,
            source_updated_at=p_row["source_updated_at"],
        )

    # -------------------------------------------------------------------------
    # Pole Connected Consumers
    # -------------------------------------------------------------------------

    async def get_pole_connected_consumers(
        self,
        pole_id: str,
        division_scope: str = "ALL"
    ) -> PoleConnectedConsumersResponse:
        """Query consumers physically connected to a distribution pole."""
        p_query = text(
            """
            SELECT pole_id, transformer_id, division_id, pole_code,
                   pole_type, status, mapping_status, latitude, longitude, source_updated_at
            FROM network_gis.pole
            WHERE pole_id = :pole_id OR pole_code = :pole_id;
            """
        )
        p_res = await self.session.execute(p_query, {"pole_id": pole_id})
        p_row = p_res.mappings().first()

        if not p_row:
            raise EntityNotFoundError(f"Pole '{pole_id}' not found.")

        if division_scope != "ALL" and p_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Pole '{pole_id}' belongs to division '{p_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        pole_node = PoleNode(
            pole_id=p_row["pole_id"],
            transformer_id=p_row["transformer_id"],
            division_id=p_row["division_id"],
            pole_code=p_row["pole_code"],
            pole_type=p_row["pole_type"],
            status=p_row["status"],
            mapping_status=p_row["mapping_status"],
            latitude=Decimal(str(p_row["latitude"])) if p_row["latitude"] is not None else None,
            longitude=Decimal(str(p_row["longitude"])) if p_row["longitude"] is not None else None,
            source_updated_at=p_row["source_updated_at"],
        )

        # Upstream transformer, feeder, substation (if pole has transformer link)
        upstream_transformer = None
        upstream_feeder = None
        upstream_substation = None

        if pole_node.transformer_id:
            t_query = text(
                """
                SELECT transformer_id, feeder_id, transformer_code, division_id,
                       area_id, status, capacity_kva, latitude, longitude, source_updated_at
                FROM network_gis.transformer
                WHERE transformer_id = :transformer_id;
                """
            )
            t_res = await self.session.execute(t_query, {"transformer_id": pole_node.transformer_id})
            t_row = t_res.mappings().first()
            if t_row:
                upstream_transformer = TransformerNode(
                    transformer_id=t_row["transformer_id"],
                    feeder_id=t_row["feeder_id"],
                    transformer_code=t_row["transformer_code"],
                    division_id=t_row["division_id"],
                    area_id=t_row["area_id"],
                    status=t_row["status"],
                    capacity_kva=Decimal(str(t_row["capacity_kva"])),
                    latitude=Decimal(str(t_row["latitude"])) if t_row["latitude"] is not None else None,
                    longitude=Decimal(str(t_row["longitude"])) if t_row["longitude"] is not None else None,
                    source_updated_at=t_row["source_updated_at"],
                )

                f_query = text(
                    """
                    SELECT feeder_id, substation_id, division_id, feeder_name,
                           status, operating_voltage_kv, max_capacity_amps, source_updated_at
                    FROM network_gis.feeder
                    WHERE feeder_id = :feeder_id;
                    """
                )
                f_res = await self.session.execute(f_query, {"feeder_id": upstream_transformer.feeder_id})
                f_row = f_res.mappings().first()
                if f_row:
                    upstream_feeder = FeederNode(
                        feeder_id=f_row["feeder_id"],
                        substation_id=f_row["substation_id"],
                        division_id=f_row["division_id"],
                        feeder_name=f_row["feeder_name"],
                        status=f_row["status"],
                        operating_voltage_kv=Decimal(str(f_row["operating_voltage_kv"])),
                        max_capacity_amps=Decimal(str(f_row["max_capacity_amps"])),
                        source_updated_at=f_row["source_updated_at"],
                    )

                    sub_query = text(
                        """
                        SELECT substation_id, division_id, substation_name, area_id,
                               status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
                        FROM network_gis.substation
                        WHERE substation_id = :substation_id;
                        """
                    )
                    sub_res = await self.session.execute(sub_query, {"substation_id": upstream_feeder.substation_id})
                    sub_row = sub_res.mappings().first()
                    if sub_row:
                        upstream_substation = SubstationNode(
                            substation_id=sub_row["substation_id"],
                            division_id=sub_row["division_id"],
                            substation_name=sub_row["substation_name"],
                            area_id=sub_row["area_id"],
                            status=sub_row["status"],
                            voltage_kv=Decimal(str(sub_row["voltage_kv"])),
                            capacity_mva=Decimal(str(sub_row["capacity_mva"])),
                            latitude=Decimal(str(sub_row["latitude"])) if sub_row["latitude"] is not None else None,
                            longitude=Decimal(str(sub_row["longitude"])) if sub_row["longitude"] is not None else None,
                            source_updated_at=sub_row["source_updated_at"],
                        )

        # Connected consumers
        cons_query = text(
            """
            SELECT c.customer_id, c.customer_name, c.division_id, c.account_status,
                   c.consumer_category, c.sanctioned_load_kw, c.billing_address,
                   c.contact_phone_mask, c.source_updated_at
            FROM cis.consumer c
            JOIN cis.service_connection sc ON c.customer_id = sc.customer_id
            WHERE sc.pole_id = :pole_id
            ORDER BY c.customer_id;
            """
        )
        cons_res = await self.session.execute(cons_query, {"pole_id": pole_node.pole_id})
        consumers: List[ConsumerNode] = []
        for c_row in cons_res.mappings().all():
            consumers.append(
                ConsumerNode(
                    customer_id=c_row["customer_id"],
                    customer_name=c_row["customer_name"],
                    division_id=c_row["division_id"],
                    account_status=c_row["account_status"],
                    consumer_category=c_row["consumer_category"],
                    sanctioned_load_kw=Decimal(str(c_row["sanctioned_load_kw"])),
                    billing_address=c_row["billing_address"],
                    contact_phone_mask=mask_contact_phone(c_row["contact_phone_mask"]),
                    source_updated_at=c_row["source_updated_at"],
                )
            )

        return PoleConnectedConsumersResponse(
            pole=pole_node,
            upstream_transformer=upstream_transformer,
            upstream_feeder=upstream_feeder,
            upstream_substation=upstream_substation,
            consumers=consumers,
            total_consumers=len(consumers),
        )

    # -------------------------------------------------------------------------
    # Entity-Specific Count Queries
    # -------------------------------------------------------------------------

    async def count_entities(
        self,
        entity_type: str,
        area_name: Optional[str] = None,
        division_scope: str = "ALL",
        status_filter: Optional[str] = None,
        attribute: Optional[str] = None,
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
        min_inclusive: bool = True,
        max_inclusive: bool = True,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        start_inclusive: bool = True,
        end_inclusive: bool = True,
        time_from: Optional[str] = None,
        time_to: Optional[str] = None,
        timezone_name: str = "Asia/Kolkata",
        range_operation: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute parameterized SQL count for a specific entity type, adhering to division and spatial constraints."""
        clean_entity = entity_type.lower().strip()
        if status_filter and str(status_filter).strip().upper() == "ALL":
            status_filter = None

        # 1. Resolve bounding box if area_name is provided
        bbox = None
        if area_name:
            clean_area = area_name.strip()
            area_query = text(
                """
                SELECT area_id, area_name, division_id,
                       min_latitude, max_latitude, min_longitude, max_longitude
                FROM network_gis.area_boundary
                WHERE LOWER(area_name) = LOWER(:area_name)
                  AND (division_id = :division_scope OR division_id = 'ALL' OR :division_scope = 'ALL')
                ORDER BY area_id ASC;
                """
            )
            area_res = await self.session.execute(area_query, {"area_name": clean_area, "division_scope": division_scope})
            area_rows = area_res.mappings().all()
            if not area_rows:
                # Check whether area exists in any division to raise security error
                check_query = text(
                    """
                    SELECT area_id, area_name, division_id
                    FROM network_gis.area_boundary
                    WHERE LOWER(area_name) = LOWER(:area_name)
                    LIMIT 1;
                    """
                )
                check_res = await self.session.execute(check_query, {"area_name": clean_area})
                other_row = check_res.mappings().first()
                if other_row:
                    raise DivisionAccessDeniedError(
                        f"Access denied: Area '{clean_area}' is located in division '{other_row['division_id']}', "
                        f"which is outside your authorized division scope '{division_scope}'."
                    )
                raise EntityNotFoundError(f"Area '{clean_area}' not found in registered boundaries.")

            min_lat = min(float(r["min_latitude"]) for r in area_rows)
            max_lat = max(float(r["max_latitude"]) for r in area_rows)
            min_lon = min(float(r["min_longitude"]) for r in area_rows)
            max_lon = max(float(r["max_longitude"]) for r in area_rows)
            bbox = (min_lat, max_lat, min_lon, max_lon)

        # 2. Execute count query per entity type
        clean_entity = entity_type.lower().strip()
        params: Dict[str, Any] = {}
        affected_transformer_ids: List[str] = []

        has_num_rng = min_value is not None or max_value is not None
        has_dt_rng = start_date is not None or end_date is not None
        has_tod_rng = time_from is not None or time_to is not None
        has_any_range = bool(has_num_rng or has_dt_rng or has_tod_rng or range_operation)

        def _resolve_range_spec(has_alias: bool) -> Optional[tuple]:
            attr_norm = (attribute or "").strip().lower()
            pfx = ""
            if has_alias:
                pfx = {
                    "feeder": "f.",
                    "consumer": "c.",
                    "outage": "o.",
                }.get(clean_entity, "")
            if clean_entity == "transformer":
                if attr_norm == "source_updated_at" or (not attr_norm and (has_dt_rng or has_tod_rng)):
                    return (f"{pfx}source_updated_at", "transformer_id", "datetime", "IST", "source_updated_at")
                return ("capacity_kva", "transformer_id", "numeric", "kVA", "capacity_kva")
            if clean_entity == "consumer":
                id_c = f"{pfx}customer_id"
                if attr_norm == "source_updated_at" or (not attr_norm and (has_dt_rng or has_tod_rng)):
                    return (f"{pfx}source_updated_at", id_c, "datetime", "IST", "source_updated_at")
                return (f"{pfx}sanctioned_load_kw", id_c, "numeric", "kW", "sanctioned_load_kw")
            if clean_entity == "outage":
                id_o = f"{pfx}outage_id"
                if attr_norm == "restoration_at":
                    return (f"{pfx}restoration_at", id_o, "datetime", "IST", "restoration_at")
                if attr_norm == "source_updated_at":
                    return (f"{pfx}source_updated_at", id_o, "datetime", "IST", "source_updated_at")
                return (f"{pfx}outage_start_at", id_o, "datetime", "IST", "outage_start_at")
            if clean_entity == "feeder":
                id_f = f"{pfx}feeder_id"
                if attr_norm == "max_capacity_amps":
                    return (f"{pfx}max_capacity_amps", id_f, "numeric", "A", "max_capacity_amps")
                if attr_norm == "source_updated_at" or (not attr_norm and (has_dt_rng or has_tod_rng)):
                    return (f"{pfx}source_updated_at", id_f, "datetime", "IST", "source_updated_at")
                return (f"{pfx}operating_voltage_kv", id_f, "numeric", "kV", "operating_voltage_kv")
            if clean_entity == "substation":
                if attr_norm == "capacity_mva":
                    return ("capacity_mva", "substation_id", "numeric", "MVA", "capacity_mva")
                if attr_norm == "source_updated_at" or (not attr_norm and (has_dt_rng or has_tod_rng)):
                    return ("source_updated_at", "substation_id", "datetime", "IST", "source_updated_at")
                return ("voltage_kv", "substation_id", "numeric", "kV", "voltage_kv")
            if clean_entity == "pole" and (attr_norm == "source_updated_at" or has_dt_rng or has_tod_rng):
                return ("source_updated_at", "pole_id", "datetime", "IST", "source_updated_at")
            return None

        range_stats: Dict[str, Any] = {}
        active_rng_clauses: List[str] = []
        active_rng_params: Dict[str, Any] = {}

        async def _execute_with_range(sql_base: str, base_params: Dict[str, Any], has_alias: bool) -> int:
            nonlocal active_rng_clauses, active_rng_params
            spec = _resolve_range_spec(has_alias) if has_any_range else None
            if spec and (has_num_rng or has_dt_rng or has_tod_rng):
                col_expr, id_expr, rkind, r_unit, attr_key = spec
                if has_tod_rng:
                    cl, rp = build_sql_range_clauses(
                        col_expr, kind="time_of_day",
                        lower_bound=time_from, upper_bound=time_to,
                        lower_inclusive=start_inclusive, upper_inclusive=end_inclusive,
                        tz_name=timezone_name, prefix="ent_tod",
                    )
                elif has_dt_rng and rkind == "datetime":
                    cl, rp = build_sql_range_clauses(
                        col_expr, kind="datetime",
                        lower_bound=start_date, upper_bound=end_date,
                        lower_inclusive=start_inclusive, upper_inclusive=end_inclusive,
                        tz_name=timezone_name, prefix="ent_dt",
                    )
                elif has_num_rng and rkind == "numeric":
                    cl, rp = build_sql_range_clauses(
                        col_expr, kind="numeric",
                        lower_bound=min_value, upper_bound=max_value,
                        lower_inclusive=min_inclusive, upper_inclusive=max_inclusive,
                        prefix="ent_num",
                    )
                else:
                    cl, rp = [], {}
                active_rng_clauses = cl
                active_rng_params = rp
                for c_sql in cl:
                    sql_base += f" AND {c_sql}"
                base_params.update(rp)

            cnt_res = await self.session.execute(text(sql_base), base_params)
            cnt_i = int(cnt_res.scalar() or 0)

            if spec and has_any_range:
                col_expr, id_expr, rkind, r_unit, attr_key = spec
                range_stats["attribute"] = attr_key
                range_stats["unit"] = r_unit
                range_stats["range_kind"] = rkind
                if range_operation in ("minimum", "maximum", "min_max") or has_num_rng or has_dt_rng or has_tod_rng:
                    mm_sql = re.sub(
                        r"^\s*SELECT\s+COUNT\([^)]+\)",
                        f"SELECT MIN({col_expr}) AS min_v, MAX({col_expr}) AS max_v",
                        sql_base,
                        count=1,
                        flags=re.IGNORECASE,
                    )
                    mm_row = (await self.session.execute(text(mm_sql), base_params)).mappings().first()
                    if mm_row:
                        mv_lo = mm_row["min_v"]
                        mv_hi = mm_row["max_v"]
                        range_stats["min_value"] = float(mv_lo) if isinstance(mv_lo, Decimal) else (mv_lo.isoformat() if hasattr(mv_lo, "isoformat") else mv_lo)
                        range_stats["max_value"] = float(mv_hi) if isinstance(mv_hi, Decimal) else (mv_hi.isoformat() if hasattr(mv_hi, "isoformat") else mv_hi)

                if range_operation == "distribution" and rkind == "numeric":
                    dist_sql = re.sub(
                        r"^\s*SELECT\s+COUNT\([^)]+\)",
                        f"SELECT {col_expr} AS bucket_val, COUNT(*) AS cnt",
                        sql_base,
                        count=1,
                        flags=re.IGNORECASE,
                    ) + f" GROUP BY {col_expr} ORDER BY {col_expr} ASC LIMIT 20;"
                    d_rows = (await self.session.execute(text(dist_sql), base_params)).mappings().all()
                    range_stats["distribution"] = [
                        {
                            "value": float(r["bucket_val"]) if isinstance(r["bucket_val"], Decimal) else r["bucket_val"],
                            "count": int(r["cnt"]),
                        }
                        for r in d_rows
                    ]

                if (range_operation == "list" or has_num_rng or has_dt_rng or has_tod_rng) and cnt_i > 0:
                    samp_sql = re.sub(
                        r"^\s*SELECT\s+COUNT\([^)]+\)",
                        f"SELECT DISTINCT {id_expr} AS record_id, {col_expr} AS attr_val",
                        sql_base,
                        count=1,
                        flags=re.IGNORECASE,
                    ) + f" ORDER BY attr_val ASC, record_id ASC LIMIT 15;"
                    s_rows = (await self.session.execute(text(samp_sql), base_params)).mappings().all()
                    range_stats["sample_records"] = [
                        {
                            "record_id": r["record_id"],
                            attr_key: float(r["attr_val"]) if isinstance(r["attr_val"], Decimal) else (r["attr_val"].isoformat() if hasattr(r["attr_val"], "isoformat") else r["attr_val"]),
                        }
                        for r in s_rows
                    ]
            return cnt_i

        if clean_entity == "pole":
            if bbox:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.pole
                    WHERE latitude BETWEEN :min_lat AND :max_lat
                      AND longitude BETWEEN :min_lon AND :max_lon
                      AND (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"min_lat": bbox[0], "max_lat": bbox[1], "min_lon": bbox[2], "max_lon": bbox[3], "division_scope": division_scope}
            else:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.pole
                    WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"division_scope": division_scope}

            if status_filter:
                if status_filter.upper() in ("ACTIVE", "IN_SERVICE"):
                    sql_str += " AND status = 'ACTIVE'"
                else:
                    sql_str += " AND (status ILIKE :status_filter OR mapping_status ILIKE :status_filter)"
                    params["status_filter"] = f"%{status_filter}%"

            count_val = await _execute_with_range(sql_str, params, False)

        elif clean_entity == "transformer":
            if bbox:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.transformer
                    WHERE latitude BETWEEN :min_lat AND :max_lat
                      AND longitude BETWEEN :min_lon AND :max_lon
                      AND (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"min_lat": bbox[0], "max_lat": bbox[1], "min_lon": bbox[2], "max_lon": bbox[3], "division_scope": division_scope}
            else:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.transformer
                    WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"division_scope": division_scope}

            if status_filter:
                if status_filter.upper() in ("ACTIVE", "IN_SERVICE"):
                    # Transformers use IN_SERVICE for active operational state
                    sql_str += " AND status = 'IN_SERVICE'"
                else:
                    sql_str += " AND status ILIKE :status_filter"
                    params["status_filter"] = f"%{status_filter}%"

            count_val = await _execute_with_range(sql_str, params, False)

        elif clean_entity == "feeder":
            if bbox:
                sql_str = """
                    SELECT COUNT(DISTINCT f.feeder_id)
                    FROM network_gis.feeder f
                    JOIN network_gis.transformer t ON t.feeder_id = f.feeder_id AND t.division_id = f.division_id
                    WHERE t.latitude BETWEEN :min_lat AND :max_lat
                      AND t.longitude BETWEEN :min_lon AND :max_lon
                      AND (:division_scope = 'ALL' OR f.division_id = :division_scope)
                """
                params = {"min_lat": bbox[0], "max_lat": bbox[1], "min_lon": bbox[2], "max_lon": bbox[3], "division_scope": division_scope}
            else:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.feeder
                    WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"division_scope": division_scope}

            if status_filter:
                if status_filter.upper() in ("ACTIVE", "ENERGIZED"):
                    sql_str += " AND (f.status = 'ENERGIZED')" if bbox else " AND status = 'ENERGIZED'"
                else:
                    sql_str += " AND (f.status ILIKE :status_filter)" if bbox else " AND status ILIKE :status_filter"
                    params["status_filter"] = f"%{status_filter}%"

            count_val = await _execute_with_range(sql_str, params, bool(bbox))

        elif clean_entity == "substation":
            if bbox:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.substation
                    WHERE latitude BETWEEN :min_lat AND :max_lat
                      AND longitude BETWEEN :min_lon AND :max_lon
                      AND (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"min_lat": bbox[0], "max_lat": bbox[1], "min_lon": bbox[2], "max_lon": bbox[3], "division_scope": division_scope}
            else:
                sql_str = """
                    SELECT COUNT(*) FROM network_gis.substation
                    WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"division_scope": division_scope}

            if status_filter:
                if status_filter.upper() in ("ACTIVE", "IN_SERVICE"):
                    sql_str += " AND status = 'ACTIVE'"
                else:
                    sql_str += " AND status ILIKE :status_filter"
                    params["status_filter"] = f"%{status_filter}%"

            count_val = await _execute_with_range(sql_str, params, False)

        elif clean_entity == "consumer":
            has_c_alias = False
            if status_filter and "PENDING" in status_filter.upper():
                has_c_alias = True
                sql_str = """
                    SELECT COUNT(*)
                    FROM cis.service_connection sc
                    JOIN cis.consumer c ON c.customer_id = sc.customer_id AND c.division_id = sc.division_id
                    WHERE (:division_scope = 'ALL' OR sc.division_id = :division_scope)
                      AND (sc.connection_status = 'PENDING_POLE_ALLOCATION' OR sc.pole_id IS NULL)
                """
                params = {"division_scope": division_scope}
            elif bbox:
                has_c_alias = True
                sql_str = """
                    SELECT COUNT(DISTINCT c.customer_id)
                    FROM cis.consumer c
                    JOIN cis.service_connection sc ON sc.customer_id = c.customer_id AND sc.division_id = c.division_id
                    JOIN network_gis.pole p ON p.pole_id = sc.pole_id AND p.division_id = sc.division_id
                    WHERE p.latitude BETWEEN :min_lat AND :max_lat
                      AND p.longitude BETWEEN :min_lon AND :max_lon
                      AND (:division_scope = 'ALL' OR c.division_id = :division_scope)
                """
                params = {"min_lat": bbox[0], "max_lat": bbox[1], "min_lon": bbox[2], "max_lon": bbox[3], "division_scope": division_scope}
            else:
                sql_str = """
                    SELECT COUNT(*) FROM cis.consumer
                    WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"division_scope": division_scope}

            if status_filter and "PENDING" not in status_filter.upper():
                if status_filter.upper() == "ACTIVE":
                    sql_str += " AND (c.account_status = 'ACTIVE')" if has_c_alias else " AND account_status = 'ACTIVE'"
                else:
                    sql_str += " AND (c.account_status ILIKE :status_filter)" if has_c_alias else " AND account_status ILIKE :status_filter"
                    params["status_filter"] = f"%{status_filter}%"

            count_val = await _execute_with_range(sql_str, params, has_c_alias)

        elif clean_entity == "outage":
            if bbox:
                sql_str = """
                    SELECT COUNT(DISTINCT o.outage_id)
                    FROM oms.outage o
                    WHERE (:division_scope = 'ALL' OR o.division_id = :division_scope)
                      AND (
                          EXISTS (
                              SELECT 1 FROM network_gis.transformer t
                              WHERE t.transformer_id = o.affected_transformer_id
                                AND t.division_id = o.division_id
                                AND t.latitude BETWEEN :min_lat AND :max_lat
                                AND t.longitude BETWEEN :min_lon AND :max_lon
                          )
                          OR (
                              o.affected_transformer_id IS NULL
                              AND EXISTS (
                                  SELECT 1 FROM network_gis.transformer t2
                                  WHERE t2.feeder_id = o.affected_feeder_id
                                    AND t2.division_id = o.division_id
                                    AND t2.latitude BETWEEN :min_lat AND :max_lat
                                    AND t2.longitude BETWEEN :min_lon AND :max_lon
                              )
                          )
                      )
                """
                params = {"min_lat": bbox[0], "max_lat": bbox[1], "min_lon": bbox[2], "max_lon": bbox[3], "division_scope": division_scope}
            else:
                sql_str = """
                    SELECT COUNT(*) FROM oms.outage
                    WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                """
                params = {"division_scope": division_scope}

            if status_filter:
                if status_filter.upper() == "ACTIVE":
                    sql_str += " AND (o.status = 'ACTIVE')" if bbox else " AND status = 'ACTIVE'"
                elif status_filter.upper() == "RESTORED":
                    sql_str += " AND (o.status = 'RESTORED')" if bbox else " AND status = 'RESTORED'"
                else:
                    sql_str += " AND (o.status ILIKE :status_filter)" if bbox else " AND status ILIKE :status_filter"
                    params["status_filter"] = f"%{status_filter}%"

            count_val = await _execute_with_range(sql_str, params, bool(bbox))
            distinct_tx_count = None
            if bbox and count_val > 0:
                tx_sql = """
                    SELECT DISTINCT o.affected_transformer_id
                    FROM oms.outage o
                    WHERE (:division_scope = 'ALL' OR o.division_id = :division_scope)
                      AND o.affected_transformer_id IS NOT NULL
                      AND EXISTS (
                          SELECT 1 FROM network_gis.transformer t
                          WHERE t.transformer_id = o.affected_transformer_id
                            AND t.division_id = o.division_id
                            AND t.latitude BETWEEN :min_lat AND :max_lat
                            AND t.longitude BETWEEN :min_lon AND :max_lon
                      )
                """
                if status_filter:
                    if status_filter.upper() == "ACTIVE":
                        tx_sql += " AND o.status = 'ACTIVE'"
                    elif status_filter.upper() == "RESTORED":
                        tx_sql += " AND o.status = 'RESTORED'"
                    else:
                        tx_sql += " AND o.status ILIKE :status_filter"
                for c_sql in active_rng_clauses:
                    tx_sql += f" AND {c_sql}"
                tx_sql += " ORDER BY o.affected_transformer_id ASC"
                tx_rows = (await self.session.execute(text(tx_sql), params)).fetchall()
                affected_transformer_ids = [r[0] for r in tx_rows if r[0]]
                distinct_tx_count = len(affected_transformer_ids)
            elif bbox:
                distinct_tx_count = 0

        else:
            raise ValueError(f"Entity type '{entity_type}' is not supported for count operations.")

        # 3. Establish verifiable domain totals and unmapped/unresolvable counts for spatial context
        total_domain_records = None
        unmapped_records_count = None
        if area_name:
            if clean_entity == "consumer":
                tot_res = await self.session.execute(
                    text("SELECT COUNT(*) FROM cis.consumer WHERE (:division_scope = 'ALL' OR division_id = :division_scope)"),
                    {"division_scope": division_scope},
                )
                total_domain_records = tot_res.scalar() or 0
                unmapped_res = await self.session.execute(
                    text("""
                        SELECT COUNT(*) FROM cis.consumer c
                        WHERE (:division_scope = 'ALL' OR c.division_id = :division_scope)
                          AND NOT EXISTS (
                            SELECT 1 FROM cis.service_connection sc
                            JOIN network_gis.pole p ON p.pole_id = sc.pole_id AND p.division_id = sc.division_id
                            WHERE sc.customer_id = c.customer_id
                              AND sc.division_id = c.division_id
                              AND p.latitude IS NOT NULL
                              AND p.longitude IS NOT NULL
                              AND p.mapping_status = 'MAPPED'
                          )
                    """),
                    {"division_scope": division_scope},
                )
                unmapped_records_count = unmapped_res.scalar() or 0

            elif clean_entity == "outage":
                tot_res = await self.session.execute(
                    text("SELECT COUNT(*) FROM oms.outage WHERE (:division_scope = 'ALL' OR division_id = :division_scope)"),
                    {"division_scope": division_scope},
                )
                total_domain_records = tot_res.scalar() or 0
                unmapped_res = await self.session.execute(
                    text("""
                        SELECT COUNT(*) FROM oms.outage o
                        WHERE (:division_scope = 'ALL' OR o.division_id = :division_scope)
                          AND NOT (
                            EXISTS (
                              SELECT 1 FROM network_gis.transformer t
                              WHERE t.transformer_id = o.affected_transformer_id
                                AND t.division_id = o.division_id
                                AND t.latitude IS NOT NULL
                                AND t.longitude IS NOT NULL
                            )
                            OR (
                              o.affected_transformer_id IS NULL
                              AND EXISTS (
                                SELECT 1 FROM network_gis.transformer t2
                                WHERE t2.feeder_id = o.affected_feeder_id
                                  AND t2.division_id = o.division_id
                                  AND t2.latitude IS NOT NULL
                                  AND t2.longitude IS NOT NULL
                              )
                            )
                          )
                    """),
                    {"division_scope": division_scope},
                )
                unmapped_records_count = unmapped_res.scalar() or 0

            elif clean_entity == "pole":
                tot_res = await self.session.execute(
                    text("SELECT COUNT(*) FROM network_gis.pole WHERE (:division_scope = 'ALL' OR division_id = :division_scope)"),
                    {"division_scope": division_scope},
                )
                total_domain_records = tot_res.scalar() or 0
                unmapped_res = await self.session.execute(
                    text("""
                        SELECT COUNT(*) FROM network_gis.pole
                        WHERE (:division_scope = 'ALL' OR division_id = :division_scope)
                          AND (mapping_status != 'MAPPED' OR latitude IS NULL OR longitude IS NULL)
                    """),
                    {"division_scope": division_scope},
                )
                unmapped_records_count = unmapped_res.scalar() or 0

            elif clean_entity == "feeder":
                tot_res = await self.session.execute(
                    text("SELECT COUNT(*) FROM network_gis.feeder WHERE (:division_scope = 'ALL' OR division_id = :division_scope)"),
                    {"division_scope": division_scope},
                )
                total_domain_records = tot_res.scalar() or 0
                unmapped_records_count = None

            elif clean_entity in ("transformer", "substation"):
                tot_res = await self.session.execute(
                    text(f"SELECT COUNT(*) FROM network_gis.{clean_entity} WHERE (:division_scope = 'ALL' OR division_id = :division_scope)"),
                    {"division_scope": division_scope},
                )
                total_domain_records = tot_res.scalar() or 0
                unmapped_records_count = None

        coverage_note = "Count reflects the calibrated synthetic demonstration network (Siripuram and Madhurawada corridors) and does not represent an exhaustive municipal census."

        out_payload = {
            "entity_type": clean_entity,
            "count": count_val,
            "area_name": area_name,
            "division_scope": division_scope,
            "status_filter": status_filter,
            "total_domain_records": total_domain_records,
            "unmapped_records_count": unmapped_records_count,
            "affected_transformer_ids": affected_transformer_ids,
            "is_synthetic": True,
            "coverage_note": coverage_note,
        }
        if clean_entity == "outage" and area_name:
            out_payload["distinct_affected_transformer_count"] = distinct_tx_count if 'distinct_tx_count' in locals() else len(affected_transformer_ids)
        if range_stats:
            out_payload["range_stats"] = range_stats
            if range_stats.get("sample_records"):
                out_payload["sample_records"] = range_stats["sample_records"]
            if "min_value" in range_stats:
                out_payload["min_value"] = range_stats["min_value"]
            if "max_value" in range_stats:
                out_payload["max_value"] = range_stats["max_value"]
        return out_payload

    # -------------------------------------------------------------------------
    # Consumer Directory & CIS Operational Operations
    # -------------------------------------------------------------------------

    async def search_consumers(
        self,
        query: Optional[str] = None,
        division: Optional[str] = None,
        locality: Optional[str] = None,
        status: Optional[str] = None,
        supply_status: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
        division_scope: str = "ALL",
    ) -> ConsumerDirectoryResponse:
        """Search and filter consumers across divisions, localities, connection statuses, and supply conditions.

        Enforces caller's division authorization scope.
        """
        # Enforce division scope authorization
        if division_scope != "ALL":
            if division and division != "ALL" and division != division_scope:
                raise DivisionAccessDeniedError(
                    f"Access denied: Requested division '{division}' is outside caller authorized scope '{division_scope}'."
                )
            effective_division = division_scope
        else:
            effective_division = division if (division and division != "ALL") else None

        clauses: List[str] = []
        params: Dict[str, Any] = {"limit": limit, "offset": offset}

        if effective_division:
            clauses.append("c.division_id = :effective_division")
            params["effective_division"] = effective_division

        if query and query.strip():
            q_strip = query.strip()
            q_upper = q_strip.upper()
            if q_strip.isdigit() and len(q_strip) >= 3:
                # Check Tier 1/2 exact normalized numeric suffix before falling back to middle-digit substring
                div_clause = "AND c.division_id = :eff_div " if effective_division else ""
                suffix_check = text(
                    f"SELECT 1 FROM cis.consumer c "
                    f"WHERE 1=1 {div_clause}"
                    f"  AND UPPER(c.customer_id) LIKE :suffix_pat LIMIT 1;"
                )
                s_params: Dict[str, Any] = {"suffix_pat": f"%{q_upper}"}
                if effective_division:
                    s_params["eff_div"] = effective_division
                has_suffix = (await self.session.execute(suffix_check, s_params)).first()
                if has_suffix:
                    clauses.append("UPPER(c.customer_id) LIKE :suffix_pat")
                    params["suffix_pat"] = f"%{q_upper}"
                else:
                    clauses.append("(c.customer_id ILIKE :q OR sc.meter_number ILIKE :q OR sc.pole_id ILIKE :q OR c.customer_name ILIKE :q)")
                    params["q"] = f"%{q_strip}%"
            else:
                clauses.append("(c.customer_id ILIKE :q OR sc.meter_number ILIKE :q OR sc.pole_id ILIKE :q OR c.customer_name ILIKE :q)")
                params["q"] = f"%{q_strip}%"

        # Connection status filter: CONNECTED / POLE_ALLOCATED vs PENDING_POLE_ALLOCATION
        if status and status != "ALL":
            if status in ("CONNECTED", "POLE_ALLOCATED"):
                clauses.append("(sc.connection_status = 'CONNECTED' AND sc.pole_id IS NOT NULL)")
            elif status == "PENDING_POLE_ALLOCATION":
                clauses.append("(sc.connection_status = 'PENDING_POLE_ALLOCATION' OR sc.pole_id IS NULL)")
            else:
                clauses.append("sc.connection_status = :status_filter")
                params["status_filter"] = status

        # Supply condition filter: UPSTREAM_OUTAGE_DETECTED, NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED, NOT_ENERGIZED_NOT_APPLICABLE
        if supply_status and supply_status != "ALL":
            if supply_status == "UPSTREAM_OUTAGE_DETECTED":
                clauses.append("(active_out.outage_id IS NOT NULL AND sc.pole_id IS NOT NULL)")
            elif supply_status == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED":
                clauses.append("(active_out.outage_id IS NULL AND sc.pole_id IS NOT NULL AND sc.connection_status = 'CONNECTED')")
            elif supply_status in ("NOT_ENERGIZED", "NOT_ENERGIZED_NOT_APPLICABLE"):
                clauses.append("(sc.connection_status = 'PENDING_POLE_ALLOCATION' OR sc.pole_id IS NULL)")

        if locality and locality != "ALL":
            if locality in ("Siripuram (Unassigned Pole)", "Unassigned"):
                clauses.append("(a.area_name = :loc_filter OR (sc.pole_id IS NULL AND c.billing_address ILIKE '%Siripuram%'))")
            else:
                clauses.append("a.area_name = :loc_filter")
            params["loc_filter"] = locality

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        # Step 1: Summary counts across division scope (baseline population)
        summary_query = text(f"""
            SELECT 
                COUNT(*) as total_accounts,
                COUNT(*) FILTER (WHERE sc.pole_id IS NOT NULL AND sc.connection_status = 'CONNECTED') as connected_count,
                COUNT(*) FILTER (WHERE sc.pole_id IS NULL OR sc.connection_status = 'PENDING_POLE_ALLOCATION') as pending_count
            FROM cis.consumer c
            LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id AND c.division_id = sc.division_id
            {"WHERE c.division_id = :summary_div" if effective_division else ""};
        """)
        summary_params = {"summary_div": effective_division} if effective_division else {}
        summary_res = await self.session.execute(summary_query, summary_params)
        summary_row = summary_res.mappings().first()
        total_accounts = summary_row["total_accounts"] if summary_row else 12001
        connected_count = summary_row["connected_count"] if summary_row else 12000
        pending_count = summary_row["pending_count"] if summary_row else 1

        # Step 2: Count total matching consumers for active filter
        count_query = text(f"""
            SELECT COUNT(*)
            FROM cis.consumer c
            LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id AND c.division_id = sc.division_id
            LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id AND sc.division_id = p.division_id
            LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id AND p.division_id = t.division_id
            LEFT JOIN network_gis.feeder f ON t.feeder_id = f.feeder_id AND t.division_id = f.division_id
            LEFT JOIN network_gis.area_boundary a ON t.area_id = a.area_id AND t.division_id = a.division_id
            LEFT JOIN LATERAL (
                SELECT o.outage_id, o.status AS outage_status, o.cause_code
                FROM oms.outage o
                WHERE (o.affected_transformer_id = t.transformer_id OR o.affected_feeder_id = f.feeder_id)
                  AND o.status = 'ACTIVE'
                ORDER BY o.outage_start_at DESC
                LIMIT 1
            ) active_out ON true
            {where_sql};
        """)
        count_res = await self.session.execute(count_query, params)
        total_count = count_res.scalar() or 0

        # Step 3: Fetch paginated items with joined hierarchy, independently derived connection & supply status
        order_by_sql = "ORDER BY c.customer_id ASC"
        if query and query.strip():
            q_raw = query.strip()
            params["exact_q"] = q_raw.upper()
            params["suffix_q"] = f"%{q_raw.upper()}"
            params["prefix_q"] = f"{q_raw.upper()}%"
            order_by_sql = (
                "ORDER BY CASE "
                "WHEN UPPER(c.customer_id) = :exact_q THEN 0 "
                "WHEN UPPER(c.customer_id) LIKE :suffix_q THEN 1 "
                "WHEN UPPER(c.customer_id) LIKE :prefix_q THEN 2 "
                "ELSE 3 END, c.customer_id ASC"
            )

        items_query = text(f"""
            SELECT 
                c.customer_id, c.customer_name, c.division_id, c.account_status,
                c.consumer_category, c.sanctioned_load_kw, c.billing_address, c.contact_phone_mask,
                sc.connection_id, sc.meter_number, sc.connection_status, sc.phase_type,
                p.pole_id, p.pole_type, t.transformer_id, t.feeder_id, f.substation_id,
                COALESCE(a.area_name, 
                    CASE 
                        WHEN sc.pole_id IS NULL AND c.billing_address ILIKE '%Siripuram%' THEN 'Siripuram (Unassigned Pole)'
                        ELSE 'Unassigned'
                    END
                ) AS locality,
                CASE
                    WHEN sc.connection_status = 'PENDING_POLE_ALLOCATION' OR sc.pole_id IS NULL THEN 'NOT_ENERGIZED_NOT_APPLICABLE'
                    WHEN active_out.outage_id IS NOT NULL THEN 'UPSTREAM_OUTAGE_DETECTED'
                    WHEN sc.pole_id IS NOT NULL THEN 'NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED'
                    ELSE 'UNKNOWN'
                END AS supply_status,
                active_out.outage_id AS active_outage_id,
                active_out.outage_status AS active_outage_status,
                active_out.cause_code AS active_outage_cause
            FROM cis.consumer c
            LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id AND c.division_id = sc.division_id
            LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id AND sc.division_id = p.division_id
            LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id AND p.division_id = t.division_id
            LEFT JOIN network_gis.feeder f ON t.feeder_id = f.feeder_id AND t.division_id = f.division_id
            LEFT JOIN network_gis.area_boundary a ON t.area_id = a.area_id AND t.division_id = a.division_id
            LEFT JOIN LATERAL (
                SELECT o.outage_id, o.status AS outage_status, o.cause_code
                FROM oms.outage o
                WHERE (o.affected_transformer_id = t.transformer_id OR o.affected_feeder_id = f.feeder_id)
                  AND o.status = 'ACTIVE'
                ORDER BY o.outage_start_at DESC
                LIMIT 1
            ) active_out ON true
            {where_sql}
            {order_by_sql}
            LIMIT :limit OFFSET :offset;
        """)

        items_res = await self.session.execute(items_query, params)
        items: List[ConsumerDirectoryItem] = []

        for r in items_res.mappings().all():
            items.append(ConsumerDirectoryItem(
                customer_id=r["customer_id"],
                customer_name=r["customer_name"],
                division_id=r["division_id"],
                account_status=r["account_status"],
                consumer_category=r["consumer_category"],
                sanctioned_load_kw=Decimal(str(r["sanctioned_load_kw"])) if r["sanctioned_load_kw"] is not None else Decimal("0.0"),
                billing_address=r["billing_address"],
                contact_phone_mask=mask_contact_phone(r["contact_phone_mask"]),
                connection_id=r["connection_id"],
                meter_number=r["meter_number"],
                connection_status=r["connection_status"],
                phase_type=r["phase_type"],
                pole_id=r["pole_id"],
                pole_type=r["pole_type"],
                transformer_id=r["transformer_id"],
                feeder_id=r["feeder_id"],
                substation_id=r["substation_id"],
                locality=r["locality"] or "Unassigned",
                supply_status=r["supply_status"],
                active_outage_id=r["active_outage_id"],
                active_outage_status=r["active_outage_status"],
                active_outage_cause=r["active_outage_cause"],
            ))

        return ConsumerDirectoryResponse(
            items=items,
            total=total_count,
            limit=limit,
            offset=offset,
            division_scope=division_scope,
            total_accounts=total_accounts,
            connected_count=connected_count,
            pending_count=pending_count,
        )

    async def get_consumer_complaints(
        self,
        customer_id: str,
        division_scope: str = "ALL",
    ) -> List[ConsumerComplaintItem]:
        """Retrieve CIS customer complaints linked to an individual consumer.

        Enforces caller's division authorization scope.
        """
        # Step 1: Verify consumer exists and check division scope
        c_query = text("SELECT customer_id, division_id FROM cis.consumer WHERE customer_id = :customer_id;")
        c_res = await self.session.execute(c_query, {"customer_id": customer_id})
        c_row = c_res.mappings().first()
        if not c_row:
            raise EntityNotFoundError(f"Consumer '{customer_id}' not found.")

        if division_scope != "ALL" and c_row["division_id"] != division_scope:
            raise DivisionAccessDeniedError(
                f"Access denied: Consumer '{customer_id}' belongs to division '{c_row['division_id']}', "
                f"which is outside caller authorized scope '{division_scope}'."
            )

        cmp_query = text("""
            SELECT complaint_id, customer_id, division_id, related_outage_id,
                   category, status, complaint_text, complaint_created_at, complaint_updated_at
            FROM cis.complaint
            WHERE customer_id = :customer_id
            ORDER BY complaint_created_at DESC;
        """)
        res = await self.session.execute(cmp_query, {"customer_id": customer_id})
        items: List[ConsumerComplaintItem] = []
        for row in res.mappings().all():
            items.append(ConsumerComplaintItem(
                complaint_id=row["complaint_id"],
                customer_id=row["customer_id"],
                division_id=row["division_id"],
                related_outage_id=row["related_outage_id"],
                category=row["category"],
                status=row["status"],
                complaint_text=row["complaint_text"],
                complaint_created_at=row["complaint_created_at"],
                complaint_updated_at=row["complaint_updated_at"],
            ))
        return items

    async def list_complaints(
        self,
        division_scope: str = "ALL",
        status_filter: Optional[str] = None,
        locality: Optional[str] = None,
        search: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ComplaintListResponse:
        """List CIS customer complaints strictly scoped by caller division authorization."""
        scope = (division_scope or "ALL").strip().upper()
        st_filter = status_filter.strip().upper() if status_filter and status_filter.strip().upper() != "ALL" else None
        loc_filter = locality.strip() if locality and locality.strip().upper() != "ALL" else None
        search_filter = search.strip() if search and search.strip() else None
        cat_filter = category.strip().upper() if category and category.strip().upper() != "ALL" else None

        where_clauses = ["(:scope = 'ALL' OR cmp.division_id = :scope)"]
        params: Dict[str, Any] = {"scope": scope, "limit": limit, "offset": offset}
        if st_filter == "OPEN":
            where_clauses.append("cmp.status IN ('REGISTERED', 'IN_PROGRESS')")
        elif st_filter:
            where_clauses.append("cmp.status = :st_filter")
            params["st_filter"] = st_filter
        if loc_filter:
            where_clauses.append("LOWER(COALESCE(ab.area_name, '')) = LOWER(:loc_filter)")
            params["loc_filter"] = loc_filter
        if cat_filter:
            where_clauses.append("UPPER(COALESCE(cmp.category, '')) = :cat_filter")
            params["cat_filter"] = cat_filter
        if search_filter:
            where_clauses.append(
                "(cmp.complaint_id ILIKE :search_q OR cmp.customer_id ILIKE :search_q OR COALESCE(cmp.category, '') ILIKE :search_q OR COALESCE(cmp.complaint_text, '') ILIKE :search_q)"
            )
            params["search_q"] = f"%{search_filter}%"

        where_sql = " AND ".join(where_clauses)
        counts_sql = text(
            f"""
            SELECT
                COUNT(*) AS total_matching,
                COUNT(*) FILTER (WHERE cmp.status IN ('REGISTERED', 'IN_PROGRESS')) AS open_count,
                COUNT(*) FILTER (WHERE cmp.status = 'CLOSED') AS closed_count
            FROM cis.complaint cmp
            LEFT JOIN LATERAL (
                SELECT sc_inner.pole_id
                FROM cis.service_connection sc_inner
                WHERE sc_inner.customer_id = cmp.customer_id
                ORDER BY sc_inner.connection_id ASC
                LIMIT 1
            ) sc ON TRUE
            LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id
            LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id
            LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
            WHERE {where_sql};
            """
        )
        c_row = (await self.session.execute(counts_sql, params)).mappings().first()

        rows_sql = text(
            f"""
            SELECT cmp.complaint_id, cmp.customer_id, cmp.division_id, ab.area_name AS locality,
                   cmp.related_outage_id, cmp.category, cmp.status, cmp.complaint_text,
                   cmp.complaint_created_at, cmp.complaint_updated_at
            FROM cis.complaint cmp
            LEFT JOIN LATERAL (
                SELECT sc_inner.pole_id
                FROM cis.service_connection sc_inner
                WHERE sc_inner.customer_id = cmp.customer_id
                ORDER BY sc_inner.connection_id ASC
                LIMIT 1
            ) sc ON TRUE
            LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id
            LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id
            LEFT JOIN network_gis.area_boundary ab ON t.area_id = ab.area_id
            WHERE {where_sql}
            ORDER BY CASE WHEN cmp.status IN ('REGISTERED', 'IN_PROGRESS') THEN 0 ELSE 1 END,
                     cmp.complaint_created_at DESC
            LIMIT :limit OFFSET :offset;
            """
        )
        rows = (await self.session.execute(rows_sql, params)).mappings().all()
        items = [
            ConsumerComplaintItem(
                complaint_id=r["complaint_id"],
                customer_id=r["customer_id"],
                division_id=r["division_id"],
                locality=r["locality"],
                related_outage_id=r["related_outage_id"],
                category=r["category"],
                status=r["status"],
                complaint_text=r["complaint_text"],
                complaint_created_at=r["complaint_created_at"],
                complaint_updated_at=r["complaint_updated_at"],
            )
            for r in rows
        ]
        return ComplaintListResponse(
            total_matching=int(c_row["total_matching"] or 0) if c_row else 0,
            open_count=int(c_row["open_count"] or 0) if c_row else 0,
            closed_count=int(c_row["closed_count"] or 0) if c_row else 0,
            division_scope=scope,
            items=items,
        )
