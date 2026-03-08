import base64
import os
import re
import socket
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app.models import CloudInstance, InstanceStatus, SystemImage
BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")

RUNTIME_PROVIDER = os.getenv("RUNTIME_PROVIDER", "docker").lower()


PROFILE_CATALOG: dict[str, dict[str, object]] = {
    "desktop_standard": {
        "key": "desktop_standard",
        "label": "标准桌面",
        "description": "通用办公与浏览环境",
        "recommended_cpu": 2,
        "recommended_ram": 4096,
    },
    "dev_python": {
        "key": "dev_python",
        "label": "Python 开发",
        "description": "偏向 Python 开发调试",
        "recommended_cpu": 2,
        "recommended_ram": 4096,
    },
    "dev_web": {
        "key": "dev_web",
        "label": "Web 全栈",
        "description": "前后端联调场景",
        "recommended_cpu": 4,
        "recommended_ram": 6144,
    },
    "data_science": {
        "key": "data_science",
        "label": "数据分析",
        "description": "偏向数据分析与轻量建模",
        "recommended_cpu": 4,
        "recommended_ram": 8192,
    },
    "ops_toolkit": {
        "key": "ops_toolkit",
        "label": "运维工具",
        "description": "偏向排障与运维巡检",
        "recommended_cpu": 2,
        "recommended_ram": 4096,
    },
}
DEFAULT_PROFILE_KEY = "desktop_standard"


def normalize_profile_key(profile_key: str | None) -> str:
    raw = str(profile_key or "").strip().lower()
    if raw in PROFILE_CATALOG:
        return raw
    return DEFAULT_PROFILE_KEY


def get_profile_meta(profile_key: str | None) -> dict[str, object]:
    key = normalize_profile_key(profile_key)
    return dict(PROFILE_CATALOG.get(key, PROFILE_CATALOG[DEFAULT_PROFILE_KEY]))


def list_runtime_profiles() -> list[dict[str, object]]:
    return [dict(PROFILE_CATALOG[k]) for k in PROFILE_CATALOG.keys()]


def _build_profile_environment(profile_key: str | None) -> dict[str, str]:
    profile = get_profile_meta(profile_key)
    key = str(profile["key"])
    return {
        "CLOUDHUB_PROFILE_KEY": key,
        "CLOUDHUB_PROFILE_LABEL": str(profile.get("label", key))[:64],
        "CLOUDHUB_PROFILE_DESC": str(profile.get("description", ""))[:200],
    }


def _container_name(instance: CloudInstance) -> str:
    return f"cloudhub-{instance.user_id}-{instance.id}"


def _is_container_not_found(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "no such container" in msg or ("404" in msg and "container" in msg)


def is_container_not_found_error(exc: Exception) -> bool:
    return _is_container_not_found(exc)


def _extract_internal_ip(container) -> str | None:
    networks = container.attrs.get("NetworkSettings", {}).get("Networks", {})
    for network_data in networks.values():
        ip = network_data.get("IPAddress")
        if ip:
            return ip
    return None


def _extract_vnc_port(container) -> int | None:
    ports = container.attrs.get("NetworkSettings", {}).get("Ports", {})
    candidate_keys = ("6901/tcp", "3000/tcp", "5900/tcp")
    mappings = []
    for key in candidate_keys:
        mappings = ports.get(key) or []
        if mappings:
            break
    if not mappings:
        return None

    host_port = mappings[0].get("HostPort")
    try:
        return int(host_port) if host_port is not None else None
    except (TypeError, ValueError):
        return None


def _target_port_key(image_tag: str) -> str:
    lowered = image_tag.lower()
    if "webtop" in lowered:
        return "3000/tcp"
    if "vnc" in lowered or "novnc" in lowered or "accetto" in lowered:
        return "6901/tcp"
    return "5900/tcp"


def _get_docker_client():
    try:
        import docker
        from docker.errors import DockerException
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "Docker SDK is not available. Install requirements and ensure docker package is present."
        ) from exc

    try:
        client = docker.from_env()
        client.ping()
        return client
    except DockerException as exc:
        raise RuntimeError(
            "Docker daemon is unavailable. Start Docker Desktop and ensure daemon is running."
        ) from exc


def wait_host_port_ready(host: str, port: int, timeout_sec: int = 60) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(1)
    return False


def _is_host_port_open(host: str, port: int, timeout_sec: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout_sec):
            return True
    except OSError:
        return False


def _probe_http_desktop(host: str, port: int, timeout_sec: float = 3.0) -> tuple[bool, str]:
    url = f"http://{host}:{int(port)}/"
    try:
        with httpx.Client(timeout=timeout_sec, follow_redirects=True) as client:
            resp = client.get(url, headers={"accept": "text/html,application/xhtml+xml,*/*"})
        status = int(resp.status_code)
        content_type = str(resp.headers.get("content-type", "")).lower()
        body = (resp.text or "")[:20000].lower()
        marker_hit = any(
            token in body
            for token in ("novnc", "vnc.html", "websockify", "kasmvnc", "remote desktop")
        )
        if status >= 500:
            return False, f"HTTP {status} from desktop service"
        if marker_hit:
            return True, f"HTTP {status}, desktop marker detected"
        if "text/html" in content_type:
            return True, f"HTTP {status}, HTML reachable"
        return True, f"HTTP {status}, service reachable"
    except httpx.HTTPError as exc:
        return False, f"HTTP probe failed: {exc}"


def _parse_http_status_code(raw_response: str) -> int:
    first_line = raw_response.splitlines()[0] if raw_response else ""
    match = re.search(r"HTTP/\d\.\d\s+(\d{3})", first_line)
    if not match:
        return -1
    try:
        return int(match.group(1))
    except ValueError:
        return -1


def _probe_websocket_upgrade(host: str, port: int, path: str, timeout_sec: float = 3.0) -> tuple[bool, str]:
    ws_path = "/" + str(path or "").lstrip("/")
    sec_key = base64.b64encode(os.urandom(16)).decode("ascii")
    request = (
        f"GET {ws_path} HTTP/1.1\r\n"
        f"Host: {host}:{int(port)}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {sec_key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "Origin: http://127.0.0.1\r\n"
        "\r\n"
    )
    try:
        with socket.create_connection((host, int(port)), timeout=timeout_sec) as sock:
            sock.settimeout(timeout_sec)
            sock.sendall(request.encode("ascii", errors="ignore"))
            raw = sock.recv(4096).decode("latin-1", errors="ignore")
    except OSError as exc:
        return False, f"WS probe connection failed on {ws_path}: {exc}"

    status_code = _parse_http_status_code(raw)
    low_raw = raw.lower()
    if status_code == 101:
        return True, f"WS upgrade 101 on {ws_path}"
    if status_code in (400, 401, 403) and ("websocket" in low_raw or "websockify" in low_raw):
        # Some desktop stacks require auth/query token before full WS upgrade.
        return True, f"WS endpoint reachable ({status_code}) on {ws_path}"
    return False, f"WS not ready on {ws_path} (status={status_code})"


def wait_remote_desktop_ready(host: str, port: int, timeout_sec: int = 75) -> tuple[bool, str]:
    deadline = time.time() + max(int(timeout_sec), 5)
    ws_paths = ("/websockify", "/websockify/", "/ws", "/websocket")
    last_reason = "desktop readiness probe not started"

    while time.time() < deadline:
        if not _is_host_port_open(host, port, timeout_sec=2.0):
            last_reason = "TCP port is not reachable yet"
            time.sleep(1)
            continue

        http_ok, http_reason = _probe_http_desktop(host, port, timeout_sec=3.0)
        if not http_ok:
            last_reason = http_reason
            time.sleep(1)
            continue

        ws_errors: list[str] = []
        for path in ws_paths:
            ws_ok, ws_reason = _probe_websocket_upgrade(host, port, path, timeout_sec=3.0)
            if ws_ok:
                return True, f"{http_reason}; {ws_reason}"
            ws_errors.append(ws_reason)

        last_reason = f"{http_reason}; " + "; ".join(ws_errors[:2])
        time.sleep(1)

    return False, last_reason


def _ensure_image(client, docker_image_tag: str) -> None:
    try:
        client.images.get(docker_image_tag)
    except Exception:
        try:
            client.images.pull(docker_image_tag)
        except Exception as exc:
            raise RuntimeError(f"Failed to pull image '{docker_image_tag}': {exc}") from exc


def _ensure_mock_provider() -> bool:
    return RUNTIME_PROVIDER == "mock"


def _mock_provision(instance: CloudInstance) -> None:
    # Deterministic values for development fallback when Docker is unavailable.
    instance.internal_ip = f"10.10.{instance.user_id % 250}.{(instance.id % 250) + 2}"
    instance.vnc_port = 5900 + ((instance.id or 1) % 99)
    instance.status = InstanceStatus.STOPPED


def provision_runtime(instance: CloudInstance, image: SystemImage) -> None:
    if _ensure_mock_provider():
        _mock_provision(instance)
        return

    client = _get_docker_client()
    name = _container_name(instance)
    image_tag = str(image.docker_image_tag or "").strip()
    if not image_tag:
        raise RuntimeError("System image docker tag is empty")

    profile_key = normalize_profile_key(getattr(instance, "profile_key", None))
    profile_meta = get_profile_meta(profile_key)
    if hasattr(instance, "profile_key"):
        instance.profile_key = profile_key

    _ensure_image(client, image_tag)
    target_port = _target_port_key(image_tag)
    profile_env = _build_profile_environment(profile_key)

    labels = {
        "cloudhub.managed": "true",
        "cloudhub.instance_id": str(instance.id),
        "cloudhub.user_id": str(instance.user_id),
        "cloudhub.profile_key": profile_key,
        "cloudhub.profile_label": str(profile_meta.get("label", profile_key))[:64],
    }

    try:
        existing = client.containers.get(name)
        existing.remove(force=True)
    except Exception:
        pass

    try:
        container = client.containers.create(
            image=image_tag,
            name=name,
            detach=True,
            tty=True,
            stdin_open=True,
            labels=labels,
            environment=profile_env,
            ports={target_port: None},
            nano_cpus=int(instance.cpu_limit * 1_000_000_000),
            mem_limit=f"{instance.ram_limit}m",
        )

        container.start()
        container.reload()

        instance.internal_ip = _extract_internal_ip(container)
        instance.vnc_port = _extract_vnc_port(container)

        container.stop(timeout=5)
        instance.status = InstanceStatus.STOPPED
    except Exception as exc:
        raise RuntimeError(f"Failed to provision Docker runtime: {exc}") from exc


def start_runtime(instance: CloudInstance) -> None:
    if _ensure_mock_provider():
        instance.status = InstanceStatus.RUNNING
        return

    client = _get_docker_client()
    name = _container_name(instance)

    try:
        container = client.containers.get(name)
        container.start()
        container.reload()
        if container.status != "running":
            logs = ""
            try:
                logs = container.logs(tail=40).decode("utf-8", errors="ignore")
            except Exception:
                logs = "<no logs available>"
            raise RuntimeError(f"Container failed to stay running. Logs:\n{logs}")
        instance.internal_ip = _extract_internal_ip(container)
        instance.vnc_port = _extract_vnc_port(container)
        instance.status = InstanceStatus.RUNNING
    except Exception as exc:
        raise RuntimeError(f"Failed to start instance container: {exc}") from exc


def stop_runtime(instance: CloudInstance) -> None:
    if _ensure_mock_provider():
        instance.status = InstanceStatus.STOPPED
        return

    client = _get_docker_client()
    name = _container_name(instance)

    try:
        container = client.containers.get(name)
        container.stop(timeout=5)
        instance.status = InstanceStatus.STOPPED
    except Exception as exc:
        if _is_container_not_found(exc):
            # DB record exists but runtime container is already gone; treat as idempotent stop.
            instance.status = InstanceStatus.STOPPED
            instance.internal_ip = None
            instance.vnc_port = None
            return
        raise RuntimeError(f"Failed to stop instance container: {exc}") from exc


def delete_runtime(instance: CloudInstance) -> None:
    if _ensure_mock_provider():
        return

    client = _get_docker_client()
    name = _container_name(instance)

    try:
        container = client.containers.get(name)
    except Exception:
        instance.internal_ip = None
        instance.vnc_port = None
        instance.status = InstanceStatus.STOPPED
        return

    try:
        container.remove(force=True)
        instance.internal_ip = None
        instance.vnc_port = None
        instance.status = InstanceStatus.STOPPED
    except Exception as exc:
        raise RuntimeError(f"Failed to delete instance container: {exc}") from exc


def _to_mb(value: float | int | None) -> float:
    if not value:
        return 0.0
    return round(float(value) / (1024 * 1024), 2)


def _docker_runtime_metrics(instance: CloudInstance) -> dict[str, object] | None:
    client = _get_docker_client()
    name = _container_name(instance)

    try:
        container = client.containers.get(name)
    except Exception:
        return None

    container.reload()
    if container.status != "running":
        return None

    try:
        stats = container.stats(stream=False)
    except Exception as exc:
        raise RuntimeError(f"Failed to get container stats: {exc}") from exc

    cpu_stats = stats.get("cpu_stats", {})
    pre_cpu_stats = stats.get("precpu_stats", {})
    cpu_total = cpu_stats.get("cpu_usage", {}).get("total_usage", 0.0)
    pre_cpu_total = pre_cpu_stats.get("cpu_usage", {}).get("total_usage", 0.0)
    system_total = cpu_stats.get("system_cpu_usage", 0.0)
    pre_system_total = pre_cpu_stats.get("system_cpu_usage", 0.0)
    online_cpus = cpu_stats.get("online_cpus") or len(
        cpu_stats.get("cpu_usage", {}).get("percpu_usage", []) or []
    )
    online_cpus = max(int(online_cpus or 1), 1)

    cpu_delta = float(cpu_total) - float(pre_cpu_total)
    system_delta = float(system_total) - float(pre_system_total)
    cpu_percent = 0.0
    if cpu_delta > 0 and system_delta > 0:
        cpu_percent = (cpu_delta / system_delta) * online_cpus * 100.0

    memory_stats = stats.get("memory_stats", {})
    memory_usage = float(memory_stats.get("usage", 0.0))
    memory_cache = float(memory_stats.get("stats", {}).get("cache", 0.0))
    memory_limit = float(memory_stats.get("limit", 0.0))
    memory_working_set = max(memory_usage - memory_cache, 0.0)
    memory_percent = (memory_working_set / memory_limit * 100.0) if memory_limit > 0 else 0.0

    networks = stats.get("networks", {})
    rx_bytes = 0.0
    tx_bytes = 0.0
    for nic in networks.values():
        rx_bytes += float(nic.get("rx_bytes", 0.0))
        tx_bytes += float(nic.get("tx_bytes", 0.0))

    blk_read = 0.0
    blk_write = 0.0
    for item in stats.get("blkio_stats", {}).get("io_service_bytes_recursive", []) or []:
        op = str(item.get("op", "")).lower()
        value = float(item.get("value", 0.0))
        if op == "read":
            blk_read += value
        elif op == "write":
            blk_write += value

    return {
        "instance_id": instance.id,
        "instance_name": instance.name,
        "user_id": instance.user_id,
        "status": instance.status,
        "cpu_percent": round(cpu_percent, 2),
        "memory_usage_mb": _to_mb(memory_working_set),
        "memory_limit_mb": _to_mb(memory_limit),
        "memory_percent": round(memory_percent, 2),
        "net_rx_mb": _to_mb(rx_bytes),
        "net_tx_mb": _to_mb(tx_bytes),
        "blk_read_mb": _to_mb(blk_read),
        "blk_write_mb": _to_mb(blk_write),
        "sampled_at": datetime.now(timezone.utc),
    }


def get_runtime_metrics(instance: CloudInstance) -> dict[str, object] | None:
    # Metrics are only sourced from real container runtime data.
    if _ensure_mock_provider():
        return None
    return _docker_runtime_metrics(instance)


