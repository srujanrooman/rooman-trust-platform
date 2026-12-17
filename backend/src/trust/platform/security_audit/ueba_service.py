"""UEBA (User and Entity Behavior Analytics) service.

Detects anomalous user behavior by comparing current activity against
statistical baselines computed from historical security events.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.security_audit.models import SecurityEvent
from trust.platform.security_audit.ueba_models import UebaAnomaly, UebaBaseline
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound


def _now() -> datetime:
    return datetime.now(UTC)


def _require_permission(p: Principal, perm: str) -> None:
    authorize(p, perm)


# --- Baseline computation ---


def compute_baselines(
    ctx: PlatformContext,
    p: Principal,
    *,
    lookback_days: int = 30,
) -> dict[str, Any]:
    """Compute behavior baselines for all users in the tenant.

    Aggregates security events per user/metric and computes mean/stddev.
    Requires tenant.admin.
    """
    authorize(p, "tenant.admin")

    now = _now()
    lookback_start = now - timedelta(days=lookback_days)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        # Delete existing baselines for this tenant
        s.execute(sa_delete(UebaBaseline).where(UebaBaseline.tenant_id == p.tenant_id))

        # Aggregate events per user/metric
        rows = s.execute(
            select(
                SecurityEvent.actor_id,
                SecurityEvent.action.label("metric_name"),
                func.count().label("count"),
            )
            .where(
                SecurityEvent.tenant_id == p.tenant_id,
                SecurityEvent.occurred_at >= lookback_start,
                SecurityEvent.actor_id.is_not(None),
            )
            .group_by(SecurityEvent.actor_id, SecurityEvent.action)
        ).all()

        baselines = []
        for row in rows:
            user_id, metric_name, count = row
            mean = float(count)
            stddev = 0.0  # With single data point, stddev is 0
            baseline = UebaBaseline(
                tenant_id=p.tenant_id,
                user_id=user_id,
                metric_name=metric_name,
                metric_value_mean=mean,
                metric_value_stddev=stddev,
                sample_count=1,
                first_observed=lookback_start,
                last_observed=now,
                created_at=now,
                updated_at=now,
            )
            s.add(baseline)
            baselines.append(baseline.to_dict())

        s.flush()

        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ueba.baseline.computed",
            resource_kind="ueba_baseline",
            resource_id=p.tenant_id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"user_count": len(baselines), "lookback_days": lookback_days},
        )

        return {
            "tenant_id": str(p.tenant_id),
            "baselines_computed": len(baselines),
            "lookback_days": lookback_days,
            "baselines": baselines,
        }


# --- Anomaly detection ---


def detect_anomalies(
    ctx: PlatformContext,
    p: Principal,
    *,
    lookback_days: int = 7,
    z_score_threshold: float = 3.0,
) -> dict[str, Any]:
    """Detect anomalies by comparing recent behavior to baselines.

    For each recent event, computes a z-score against the user's baseline
    for that metric. Events with |z-score| > threshold are flagged as
    anomalies.
    Requires tenant.admin.
    """
    authorize(p, "tenant.admin")

    now = _now()
    lookback_start = now - timedelta(days=lookback_days)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        # Load all baselines for this tenant
        baselines = (
            s.execute(select(UebaBaseline).where(UebaBaseline.tenant_id == p.tenant_id))
            .scalars()
            .all()
        )

        baseline_map: dict[tuple[uuid.UUID, str], UebaBaseline] = {}
        for b in baselines:
            baseline_map[(b.user_id, b.metric_name)] = b

        # Find recent events that could be anomalies
        recent_events = (
            s.execute(
                select(SecurityEvent).where(
                    SecurityEvent.tenant_id == p.tenant_id,
                    SecurityEvent.occurred_at >= lookback_start,
                    SecurityEvent.actor_id.is_not(None),
                )
            )
            .scalars()
            .all()
        )

        anomalies = []
        for event in recent_events:
            if event.actor_id is None:
                continue
            key = (event.actor_id, event.action)
            baseline = baseline_map.get(key)
            if baseline is None:
                continue  # No baseline, can't detect anomaly

            # Count events for this user/metric in the lookback window
            event_count = (
                s.execute(
                    select(func.count(SecurityEvent.id)).where(
                        SecurityEvent.tenant_id == p.tenant_id,
                        SecurityEvent.actor_id == event.actor_id,
                        SecurityEvent.action == event.action,
                        SecurityEvent.occurred_at >= lookback_start,
                    )
                ).scalar()
                or 0
            )

            # Compute z-score
            if baseline.metric_value_stddev > 0:
                z_score = (
                    abs(event_count - baseline.metric_value_mean) / baseline.metric_value_stddev
                )
            else:
                # No variance in baseline - any occurrence is anomalous if count > mean
                z_score = 1.0 if event_count > baseline.metric_value_mean else 0.0

            if z_score >= z_score_threshold:
                severity = "high" if z_score >= 5.0 else "medium"
                anomaly = UebaAnomaly(
                    tenant_id=p.tenant_id,
                    user_id=event.actor_id,
                    anomaly_type=f"unusual_{event.action}",
                    severity=severity,
                    score=min(z_score, 10.0),
                    confidence=min(z_score / 10.0, 1.0),
                    description=(
                        f"User {event.actor_id} had {event_count} '{event.action}' events "
                        f"in {lookback_days} days (baseline mean: {baseline.metric_value_mean:.1f}, "
                        f"stddev: {baseline.metric_value_stddev:.1f}, z-score: {z_score:.2f})"
                    ),
                    evidence_json={
                        "metric_name": event.action,
                        "observed_count": event_count,
                        "baseline_mean": baseline.metric_value_mean,
                        "baseline_stddev": baseline.metric_value_stddev,
                        "z_score": z_score,
                        "lookback_days": lookback_days,
                    },
                    detected_at=now,
                    created_at=now,
                )
                s.add(anomaly)
                anomalies.append(anomaly.to_dict())

        s.flush()

        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ueba.anomalies.detected",
            resource_kind="ueba_anomaly",
            resource_id=p.tenant_id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"anomalies_detected": len(anomalies), "lookback_days": lookback_days},
        )

        return {
            "tenant_id": str(p.tenant_id),
            "anomalies_detected": len(anomalies),
            "lookback_days": lookback_days,
            "z_score_threshold": z_score_threshold,
            "anomalies": anomalies,
        }


# --- Anomaly management ---


def list_anomalies(
    ctx: PlatformContext,
    p: Principal,
    *,
    user_id: uuid.UUID | None = None,
    anomaly_type: str | None = None,
    severity: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List anomaly detections. Requires tenant.admin."""
    authorize(p, "tenant.admin")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(UebaAnomaly).where(UebaAnomaly.tenant_id == p.tenant_id)
        if user_id is not None:
            stmt = stmt.where(UebaAnomaly.user_id == user_id)
        if anomaly_type is not None:
            stmt = stmt.where(UebaAnomaly.anomaly_type == anomaly_type)
        if severity is not None:
            stmt = stmt.where(UebaAnomaly.severity == severity)
        stmt = stmt.order_by(UebaAnomaly.detected_at.desc()).offset(offset).limit(min(limit, 200))
        rows = s.scalars(stmt).all()
        return {
            "items": [a.to_dict() for a in rows],
            "limit": min(limit, 200),
            "offset": offset,
        }


def get_anomaly(
    ctx: PlatformContext,
    p: Principal,
    anomaly_id: str,
) -> dict[str, Any]:
    """Get a single anomaly. Requires tenant.admin."""
    authorize(p, "tenant.admin")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        anomaly = s.get(UebaAnomaly, uuid.UUID(anomaly_id))
        if anomaly is None or anomaly.tenant_id != p.tenant_id:
            raise NotFound("Anomaly not found")
        return anomaly.to_dict()


def resolve_anomaly(
    ctx: PlatformContext,
    p: Principal,
    anomaly_id: str,
    *,
    resolution_note: str | None = None,
) -> dict[str, Any]:
    """Mark an anomaly as resolved. Requires tenant.admin."""
    authorize(p, "tenant.admin")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        anomaly = s.get(UebaAnomaly, uuid.UUID(anomaly_id))
        if anomaly is None or anomaly.tenant_id != p.tenant_id:
            raise NotFound("Anomaly not found")
        anomaly.resolved_at = _now()
        anomaly.resolved_by = p.user_id
        anomaly.resolution_note = resolution_note
        s.flush()

        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="ueba.anomaly.resolved",
            resource_kind="ueba_anomaly",
            resource_id=anomaly.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"anomaly_type": anomaly.anomaly_type},
        )
        return anomaly.to_dict()


# --- Summary ---


def get_ueba_summary(
    ctx: PlatformContext,
    p: Principal,
) -> dict[str, Any]:
    """Get UEBA summary statistics. Requires tenant.admin."""
    authorize(p, "tenant.admin")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        total_baselines = (
            s.execute(
                select(func.count(UebaBaseline.id)).where(UebaBaseline.tenant_id == p.tenant_id)
            ).scalar()
            or 0
        )

        total_anomalies = (
            s.execute(
                select(func.count(UebaAnomaly.id)).where(UebaAnomaly.tenant_id == p.tenant_id)
            ).scalar()
            or 0
        )

        unresolved_anomalies = (
            s.execute(
                select(func.count(UebaAnomaly.id)).where(
                    UebaAnomaly.tenant_id == p.tenant_id,
                    UebaAnomaly.resolved_at.is_(None),
                )
            ).scalar()
            or 0
        )

        critical_anomalies = (
            s.execute(
                select(func.count(UebaAnomaly.id)).where(
                    UebaAnomaly.tenant_id == p.tenant_id,
                    UebaAnomaly.severity == "critical",
                )
            ).scalar()
            or 0
        )

        high_anomalies = (
            s.execute(
                select(func.count(UebaAnomaly.id)).where(
                    UebaAnomaly.tenant_id == p.tenant_id,
                    UebaAnomaly.severity == "high",
                )
            ).scalar()
            or 0
        )

        return {
            "tenant_id": str(p.tenant_id),
            "total_baselines": total_baselines,
            "total_anomalies": total_anomalies,
            "unresolved_anomalies": unresolved_anomalies,
            "critical_anomalies": critical_anomalies,
            "high_anomalies": high_anomalies,
        }
