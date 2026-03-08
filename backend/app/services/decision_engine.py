from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from math import log

from app.models import AuditLog, CloudInstance, SystemImage


def _normalize_columns(matrix: list[list[float]]) -> list[list[float]]:
    if not matrix:
        return []

    cols = len(matrix[0])
    denom = [0.0] * cols
    for row in matrix:
        for j, value in enumerate(row):
            denom[j] += value * value
    denom = [d**0.5 if d > 0 else 1.0 for d in denom]

    normalized: list[list[float]] = []
    for row in matrix:
        normalized.append([row[j] / denom[j] for j in range(cols)])
    return normalized


def _topsis_scores(
    matrix: list[list[float]],
    weights: list[float],
    benefit_flags: list[bool],
) -> list[float]:
    if not matrix:
        return []

    normalized = _normalize_columns(matrix)

    weighted = []
    for row in normalized:
        weighted.append([row[j] * weights[j] for j in range(len(weights))])

    ideal_best = []
    ideal_worst = []
    for j in range(len(weights)):
        col = [row[j] for row in weighted]
        if benefit_flags[j]:
            ideal_best.append(max(col))
            ideal_worst.append(min(col))
        else:
            ideal_best.append(min(col))
            ideal_worst.append(max(col))

    scores = []
    for row in weighted:
        d_pos = sum((row[j] - ideal_best[j]) ** 2 for j in range(len(weights))) ** 0.5
        d_neg = sum((row[j] - ideal_worst[j]) ** 2 for j in range(len(weights))) ** 0.5
        score = d_neg / (d_pos + d_neg) if (d_pos + d_neg) > 0 else 0.0
        scores.append(score)
    return scores


def recommend_instance_plans(
    images: list[SystemImage],
    user_instances: list[CloudInstance],
    top_k: int = 3,
) -> list[dict[str, object]]:
    if not images:
        return []

    usage_count: dict[int, int] = defaultdict(int)
    for ins in user_instances:
        usage_count[ins.image_id] += 1

    total_used = max(sum(usage_count.values()), 1)

    user_cpu_samples = [int(i.cpu_limit) for i in user_instances if i.cpu_limit]
    user_ram_samples = [int(i.ram_limit) for i in user_instances if i.ram_limit]
    median_cpu = median(user_cpu_samples) if user_cpu_samples else 2
    median_ram = median(user_ram_samples) if user_ram_samples else 4096

    matrix: list[list[float]] = []
    candidates: list[SystemImage] = []

    for image in images:
        cpu = max(float(image.default_cpu), 1.0)
        ram = max(float(image.default_ram), 512.0)

        performance = cpu * (ram / 1024.0)
        cost = cpu * ram
        familiarity = usage_count[image.id] / total_used

        tag = image.docker_image_tag.lower()
        stability = 0.8
        if "ubuntu" in tag:
            stability = 0.95
        elif "debian" in tag:
            stability = 0.92
        elif "fedora" in tag:
            stability = 0.87
        elif "alpine" in tag:
            stability = 0.78

        matrix.append([performance, cost, familiarity, stability])
        candidates.append(image)

    # performance, cost, familiarity, stability
    weights = [0.38, 0.24, 0.20, 0.18]
    benefit_flags = [True, False, True, True]
    scores = _topsis_scores(matrix, weights, benefit_flags)

    ranked = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)

    recommendations = []
    for image, score in ranked[: max(top_k, 1)]:
        rec_cpu = max(1, int(round(image.default_cpu * 0.7 + median_cpu * 0.3)))
        rec_ram = max(1024, int(round(image.default_ram * 0.7 + median_ram * 0.3)))

        recommendations.append(
            {
                "image_id": image.id,
                "image_name": image.name,
                "docker_image_tag": image.docker_image_tag,
                "score": round(float(score), 4),
                "recommended_cpu": rec_cpu,
                "recommended_ram": rec_ram,
                "reason": "TOPSIS multi-criteria ranking based on performance/cost/familiarity/stability",
            }
        )

    return recommendations


def _entropy_weights(matrix: list[list[float]], benefit_flags: list[bool]) -> list[float]:
    if not matrix:
        return []

    rows = len(matrix)
    cols = len(matrix[0])
    eps = 1e-12

    normalized: list[list[float]] = [[0.0] * cols for _ in range(rows)]
    for j in range(cols):
        col = [float(matrix[i][j]) for i in range(rows)]
        if benefit_flags[j]:
            work_col = col
        else:
            cmin = min(col)
            cmax = max(col)
            work_col = [cmax + cmin - v for v in col]

        wmin = min(work_col)
        wmax = max(work_col)
        denom = (wmax - wmin) if (wmax - wmin) > 0 else 1.0
        for i in range(rows):
            normalized[i][j] = (work_col[i] - wmin) / denom + eps

    p = [[0.0] * cols for _ in range(rows)]
    for j in range(cols):
        col_sum = sum(normalized[i][j] for i in range(rows))
        if col_sum <= 0:
            for i in range(rows):
                p[i][j] = 1.0 / rows
        else:
            for i in range(rows):
                p[i][j] = normalized[i][j] / col_sum

    k = 1.0 / log(rows) if rows > 1 else 0.0
    d = [0.0] * cols
    for j in range(cols):
        e_j = 0.0
        for i in range(rows):
            pij = max(p[i][j], eps)
            e_j += pij * log(pij)
        e_j = -k * e_j if rows > 1 else 0.0
        d[j] = max(1.0 - e_j, eps)

    total = sum(d)
    if total <= 0:
        return [1.0 / cols] * cols
    return [v / total for v in d]


def recommend_instance_plans_ewm_topsis(
    images: list[SystemImage],
    user_instances: list[CloudInstance],
    top_k: int = 3,
) -> tuple[list[dict[str, object]], dict[str, float]]:
    if not images:
        return [], {
            "performance": 0.0,
            "cost": 0.0,
            "familiarity": 0.0,
            "stability": 0.0,
        }

    usage_count: dict[int, int] = defaultdict(int)
    for ins in user_instances:
        usage_count[ins.image_id] += 1

    total_used = max(sum(usage_count.values()), 1)
    user_cpu_samples = [int(i.cpu_limit) for i in user_instances if i.cpu_limit]
    user_ram_samples = [int(i.ram_limit) for i in user_instances if i.ram_limit]
    median_cpu = median(user_cpu_samples) if user_cpu_samples else 2
    median_ram = median(user_ram_samples) if user_ram_samples else 4096

    matrix: list[list[float]] = []
    candidates: list[SystemImage] = []
    for image in images:
        cpu = max(float(image.default_cpu), 1.0)
        ram = max(float(image.default_ram), 512.0)
        performance = cpu * (ram / 1024.0)
        cost = cpu * ram
        familiarity = usage_count[image.id] / total_used

        tag = image.docker_image_tag.lower()
        stability = 0.8
        if "ubuntu" in tag:
            stability = 0.95
        elif "debian" in tag:
            stability = 0.92
        elif "fedora" in tag:
            stability = 0.87
        elif "alpine" in tag:
            stability = 0.78

        matrix.append([performance, cost, familiarity, stability])
        candidates.append(image)

    benefit_flags = [True, False, True, True]
    weights = _entropy_weights(matrix, benefit_flags)
    scores = _topsis_scores(matrix, weights, benefit_flags)
    ranked = sorted(zip(candidates, scores), key=lambda x: x[1], reverse=True)

    recommendations: list[dict[str, object]] = []
    for image, score in ranked[: max(top_k, 1)]:
        rec_cpu = max(1, int(round(image.default_cpu * 0.7 + median_cpu * 0.3)))
        rec_ram = max(1024, int(round(image.default_ram * 0.7 + median_ram * 0.3)))
        recommendations.append(
            {
                "image_id": image.id,
                "image_name": image.name,
                "docker_image_tag": image.docker_image_tag,
                "score": round(float(score), 4),
                "recommended_cpu": rec_cpu,
                "recommended_ram": rec_ram,
                "reason": "Entropy Weight Method + TOPSIS ranking",
            }
        )

    weight_map = {
        "performance": round(float(weights[0]), 4),
        "cost": round(float(weights[1]), 4),
        "familiarity": round(float(weights[2]), 4),
        "stability": round(float(weights[3]), 4),
    }
    return recommendations, weight_map


def detect_audit_anomalies(
    logs: list[AuditLog],
    window_hours: int = 24,
) -> list[dict[str, object]]:
    if not logs:
        return []

    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=window_hours)

    sensitive_actions = {
        "DELETE_INSTANCE",
        "OPEN_REMOTE_DESKTOP",
        "START_INSTANCE_AUTO",
        "REBOOT_INSTANCE",
    }

    by_user_hour: dict[int, dict[datetime, int]] = defaultdict(lambda: defaultdict(int))

    for log in logs:
        ts = log.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if ts < start:
            continue

        weight = 1
        if log.action in sensitive_actions:
            weight = 3

        bucket = ts.replace(minute=0, second=0, microsecond=0)
        by_user_hour[log.user_id][bucket] += weight

    result = []
    for user_id, hours in by_user_hour.items():
        values = list(hours.values())
        if not values:
            continue

        avg = sum(values) / len(values)
        variance = sum((v - avg) ** 2 for v in values) / max(len(values), 1)
        std = variance**0.5

        latest_bucket = max(hours.keys())
        latest_value = hours[latest_bucket]

        z = (latest_value - avg) / std if std > 0 else 0.0
        burst = latest_value / (avg + 1.0)

        risk_score = min(100.0, max(0.0, z * 25.0 + burst * 18.0))

        reasons: list[str] = []
        if z >= 2:
            reasons.append("Abnormal burst against historical baseline")
        if burst >= 2.5:
            reasons.append("High short-term action density")
        if latest_value >= 8:
            reasons.append("Large number of sensitive operations")
        if not reasons:
            reasons.append("Normal range")

        result.append(
            {
                "user_id": user_id,
                "risk_score": round(risk_score, 2),
                "latest_hour_actions": latest_value,
                "baseline_avg": round(avg, 2),
                "z_score": round(z, 2),
                "reasons": reasons,
            }
        )

    result.sort(key=lambda x: x["risk_score"], reverse=True)
    return result
