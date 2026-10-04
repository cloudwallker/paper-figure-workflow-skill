"""Persistent host-image requests and frozen conceptual raster imports.

This adapter performs no model API calls. A host invokes the recorded tool once,
then imports the selected image with review evidence. Rebuilds reuse that image.
"""
from __future__ import annotations

import copy
from pathlib import Path
import re
import shutil
import uuid

from . import project
from .io import file_hash, read_json, resolve_input, resolve_output, write_json

CONCEPTUAL_PURPOSES = {"conceptual", "conceptual_illustration", "illustration", "schematic", "mechanism",
                      "graphical_abstract", "background", "method_illustration", "protocol_illustration"}


def _figure(root, figure_id):
    if not re.fullmatch(r"[A-Z][A-Z0-9_-]{1,31}", str(figure_id)):
        raise ValueError("AI figure ID must be a stable project identifier")
    figure = next((item for item in project.load_project(root)["figures"] if item["id"] == figure_id), None)
    if figure is None:
        raise ValueError("Unknown AI figure: " + figure_id)
    _scope(figure)
    return figure


def _scope(spec):
    purpose = str(spec.get("purpose", "conceptual")).lower()
    if spec.get("type") != "ai" or purpose not in CONCEPTUAL_PURPOSES or spec.get("scientific_evidence"):
        raise ValueError("AI路线仅用于概念插画，禁止生成或修改实验实测图片/科学证据 (experimental evidence)")
    for field in ("source_type", "input_type", "evidence_role"):
        if spec.get(field) in {"experimental", "experimental_evidence", "measured", "evidence", "实验", "证据", "实测"}:
            raise ValueError("AI cannot alter experimental evidence / 实验与证据图片")


def _paths(root, figure_id):
    directory = resolve_output(Path(root), f"requests/ai/{figure_id}")
    return directory, directory / "request.json"


def _save(root, request):
    directory, path = _paths(root, request["figure_id"])
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "prompt.txt").write_text(request["prompt"], encoding="utf-8")
    request["updated_at"] = project.now()
    write_json(path, request)
    return copy.deepcopy(request)


def _load(root, figure_id):
    _figure(root, figure_id)
    _, path = _paths(root, figure_id)
    if not path.is_file():
        raise ValueError("Prepare an AI request before dispatching or accepting a result")
    return _validate_request(read_json(path), figure_id)


def _validate_request(request, figure_id):
    """Treat editable checkpoint files as data, including their archive names."""
    if (not isinstance(request, dict) or request.get("figure_id") != figure_id
            or not re.fullmatch(r"[a-f0-9]{32}", str(request.get("request_id", "")))
            or request.get("status") not in {"PENDING", "BLOCKED", "ACCEPTED", "CANCELLED"}
            or not isinstance(request.get("provider"), str) or not request["provider"].strip()
            or not isinstance(request.get("prompt"), str) or not request["prompt"].strip()
            or not isinstance(request.get("host_task"), dict)):
        raise ValueError("Invalid persistent AI request / 持久请求格式或身份无效")
    budget, current = request.get("max_rounds"), request.get("round")
    if (isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget <= 10
            or isinstance(current, bool) or not isinstance(current, int) or not 0 <= current <= budget
            or not isinstance(request.get("failed_rounds"), list)):
        raise ValueError("Invalid persistent AI request round budget / 请求轮次无效")
    return request


def _evidence(value):
    def contains_text(item):
        if isinstance(item, str):
            return bool(item.strip())
        if isinstance(item, dict):
            return any(contains_text(child) for child in item.values())
        if isinstance(item, (list, tuple)):
            return any(contains_text(child) for child in item)
        return False
    if isinstance(value, dict):
        if not contains_text(value):
            raise ValueError("Provide review/failure evidence / 依据")
    elif not isinstance(value, str) or not value.strip():
        raise ValueError("Provide review/failure evidence / 依据")
    return copy.deepcopy(value)


def _available(capability):
    if isinstance(capability, bool):
        return capability
    if isinstance(capability, dict):
        available = capability.get("available", capability.get("imagegen"))
        if isinstance(available, bool):
            return available
    raise ValueError("capability must explicitly declare image-generation availability")


def prepare_request(root: Path, figure_id: str, prompt: str, capability,
                    provider: str = "native", max_rounds: int = 3) -> dict:
    """Persist a host task; resume pending work without issuing another call.

    capability is a bool or {available: bool, tool?: str}. Providers remain fixed
    for a request. An accepted/cancelled request can start a new explicit cycle.
    API execution, prices and successful scientific validation are not inferred.
    """
    root = Path(root).resolve()
    _figure(root, figure_id)
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A nonempty generation prompt is required")
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be explicit")
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or not 1 <= max_rounds <= 10:
        raise ValueError("max_rounds must be an integer from 1 to 10")
    available = _available(capability)
    tool = "image_gen.imagegen" if provider == "native" else (capability.get("tool") if isinstance(capability, dict) else None)
    if not isinstance(tool, str) or not tool.strip():
        tool = None
        available = False
    capability_snapshot = {"available": available, "tool": tool, "provider": provider}
    directory, path = _paths(root, figure_id)
    if path.is_file():
        previous = _validate_request(read_json(path), figure_id)
        if previous["status"] not in {"ACCEPTED", "CANCELLED"}:
            if previous["provider"] != provider:
                raise ValueError("不得在请求或重试中切换provider / 提供方")
            if previous["prompt"] != prompt or previous["max_rounds"] != max_rounds:
                raise ValueError("Pending request differs; explicitly retry or cancel it before changing prompt/budget")
            if previous.get("block_reason") == "capability_missing" and available:
                previous["host_task"]["tool"] = tool
                previous.update(status="PENDING", phase="prepared", round=1, should_dispatch=True, reason=None,
                                block_reason=None, capability=capability_snapshot)
                return _save(root, previous)
            if available and previous["status"] == "PENDING" and previous["host_task"].get("tool") != tool:
                raise ValueError("Pending host tool identity must remain fixed / 不得在请求中切换宿主工具")
            resumed = copy.deepcopy(previous)
            resumed.update(should_dispatch=False, resumed=True,
                           resume_instruction="Inspect the previous host call/result; pending recovery never automatically redispatches a paid request")
            return resumed
        if previous["status"] == "ACCEPTED" and previous["provider"] == provider and previous["prompt"] == prompt:
            resumed = copy.deepcopy(previous)
            resumed.update(should_dispatch=False, resumed=True)
            return resumed
        write_json(directory / "history" / (previous["request_id"] + ".json"), previous)
    if not tool and provider != "native":
        reason = "外部provider需要用户已配置的宿主图像生成工具；本地adapter不自动安装或切换服务"
    else:
        reason = "宿主缺少图像生成能力；其他图件仍可继续，或选择可编辑示意图路线" if not available else None
    request = {"schema_version": 1, "request_id": uuid.uuid4().hex, "figure_id": figure_id,
               "provider": provider, "prompt": prompt, "status": "PENDING" if available else "BLOCKED",
               "phase": "prepared" if available else "blocked", "round": 1 if available else 0,
               "max_rounds": max_rounds, "failed_rounds": [], "created_at": project.now(), "reason": reason,
               "block_reason": None if available else "capability_missing", "should_dispatch": available,
               "capability": capability_snapshot,
               "api_executed": False, "execution_scope": "adapter does not invoke model APIs; host execution requires supplied evidence",
               "request_path": path.relative_to(root).as_posix(), "prompt_path": (directory / "prompt.txt").relative_to(root).as_posix(),
               "host_task": {"provider": provider, "tool": tool, "prompt": prompt, "purpose": "conceptual illustration only",
                             "instruction": "Invoke the explicit host tool once, inspect the raster, then call accept_result; never synthesize measured experimental evidence"}}
    return _save(root, request)


def mark_dispatched(root: Path, figure_id: str, dispatch_evidence) -> dict:
    """Checkpoint immediately before the host call; never performs that call."""
    request = _load(root, figure_id)
    evidence = _evidence(dispatch_evidence)
    if request["status"] != "PENDING":
        raise ValueError("Only a pending AI request can be dispatched")
    if request["phase"] == "dispatched":
        return copy.deepcopy(request)
    request.update(phase="dispatched", should_dispatch=False, dispatched_at=project.now(), dispatch_evidence=evidence)
    return _save(root, request)


def retry_request(root: Path, figure_id: str, failure_evidence, *, prompt: str | None = None,
                  provider: str | None = None) -> dict:
    """Reserve one further round only after an explicit failure/review record."""
    request = _load(root, figure_id)
    evidence = _evidence(failure_evidence)
    if provider is not None and provider != request["provider"]:
        raise ValueError("Retry must retain the provider / 提供方")
    if request["status"] != "PENDING":
        raise ValueError("Only a pending request can be explicitly retried")
    request["failed_rounds"].append({"round": request["round"], "prompt": request["prompt"], "evidence": evidence, "at": project.now()})
    if request["round"] >= request["max_rounds"]:
        request.update(status="BLOCKED", phase="blocked", should_dispatch=False, block_reason="round_budget_exhausted",
                       reason="达到已记录的图像生成轮次上限，停止调用并保留请求与失败依据")
    else:
        if prompt is not None:
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("Retry prompt must be nonempty")
            request["prompt"] = prompt
            request["host_task"]["prompt"] = prompt
        request.update(round=request["round"] + 1, phase="prepared", should_dispatch=True)
        request.pop("dispatch_evidence", None)
        request.pop("dispatched_at", None)
    return _save(root, request)


def cancel_request(root: Path, figure_id: str, evidence) -> dict:
    request = _load(root, figure_id)
    request.update(status="CANCELLED", phase="cancelled", should_dispatch=False, cancellation_evidence=_evidence(evidence))
    return _save(root, request)


def accept_result(root: Path, figure_id: str, path: Path, evidence) -> dict:
    """Freeze a reviewed raster, revise the project and preserve every old file."""
    from PIL import Image, UnidentifiedImageError
    root = Path(root).resolve()
    figure = _figure(root, figure_id)
    review = _evidence(evidence)
    request = _load(root, figure_id)
    if request["status"] not in {"PENDING", "ACCEPTED"}:
        raise ValueError("The AI request is blocked/cancelled; no result can be silently accepted")
    source = Path(path).resolve()
    if not source.is_file():
        raise ValueError("Accepted image must be an existing local PNG/JPEG")
    try:
        with Image.open(source) as image:
            format_name = image.format
            image.verify()
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError("Accepted result is not a readable raster image") from exc
    if format_name not in {"PNG", "JPEG"}:
        raise ValueError("Accepted AI images must be PNG or JPEG")
    checksum = file_hash(source)
    if request["status"] == "ACCEPTED":
        if checksum == request["accepted_image"]["sha256"]:
            return copy.deepcopy(request)
        raise ValueError("Prepare a new explicit AI revision before replacing an accepted result")
    suffix = ".png" if format_name == "PNG" else ".jpg"
    relative = f"inputs/ai/{figure_id}/{request['request_id']}-{request['round']}-{checksum[:16]}{suffix}"
    destination = resolve_output(root, relative)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and file_hash(destination) != checksum:
        raise ValueError("Accepted snapshot filename conflicts with a different image")
    if source != destination:
        shutil.copy2(source, destination)
    if file_hash(destination) != checksum:
        raise ValueError("Accepted image changed during import; retry a stable snapshot")
    accepted = {"path": relative, "sha256": checksum, "request_id": request["request_id"], "provider": request["provider"],
                "round": request["round"], "evidence": review, "accepted_at": project.now(), "purpose": "conceptual illustration"}
    existing = figure.get("accepted_image", {})
    # Repeating an import after a crash between project.revise and request save
    # completes the request without another revision or overwritten old files.
    if existing.get("path") != relative or existing.get("sha256") != checksum:
        project.revise(root, figure_id, {"accepted_image": accepted}, "接受已检查的概念插画栅格；科学合理性仍待作者确认")
    request.update(status="ACCEPTED", phase="accepted", should_dispatch=False, accepted_image=accepted)
    return _save(root, request)


def render_accepted(spec: dict, project_dir: Path, out_dir: Path, theme: dict | None = None) -> dict:
    """Rebuild the frozen raster and independent live annotations, with no API."""
    from .images import standardize_image
    _scope(spec)
    accepted = spec.get("accepted_image")
    if not isinstance(accepted, dict) or not accepted.get("path"):
        raise ValueError("AI图片尚未接受；先执行持久宿主请求并导入检查结果")
    if not re.fullmatch(r"[a-f0-9]{64}", str(accepted.get("sha256", ""))):
        raise ValueError("AI重建必须使用已接受版本的 SHA256/hash 哈希锁定图片")
    if spec.get("calibration") or spec.get("scale_bar"):
        raise ValueError("Conceptual AI images cannot be calibrated as measured experimental evidence")
    source = resolve_input(Path(project_dir), accepted["path"])
    checksum = file_hash(source)
    if accepted["sha256"] != checksum:
        raise ValueError("Accepted AI image SHA256/hash changed / 接受图片哈希已变化")
    image_spec = {key: copy.deepcopy(spec[key]) for key in ("id", "width_mm", "height_mm", "dpi", "annotations", "formats", "crop") if key in spec}
    image_spec.update(type="image", input=accepted["path"])
    result = standardize_image(image_spec, Path(project_dir), Path(out_dir), theme)
    result["kind"] = "ai"
    result["metadata"].update(accepted_image=copy.deepcopy(accepted), accepted_sha256=checksum,
                              generation_provider=accepted.get("provider"), generation_request_id=accepted.get("request_id"),
                              reproducibility="accepted pixels reused; new AI generation is a new revision and cannot promise identical pixels")
    for raster in result["metadata"]["raster_layers"]:
        raster["content"] = "AI-generated conceptual illustration"
    result["checks"] = [check for check in result["checks"] if check["code"] not in {"image_scientific_review", "image_calibrated_scale", "image_batch_policy"}]
    result["checks"].extend([
        {"code": "ai_accepted_hash", "status": "PASS", "evidence": {"sha256": checksum, "accepted_sha256": accepted["sha256"]}, "scope": "Frozen raster bytes match the supplied acceptance hash"},
        {"code": "ai_scientific_review", "status": "UNVERIFIED", "evidence": accepted.get("evidence", "Review conceptual relationships and AI disclosure"), "scope": "Conceptual image, no experimental evidence or measured data; author must review scientific meaning"}])
    result["editable"].update(ai_pixels="frozen raster; replace only through a new accepted revision", annotations="live independent SVG overlay")
    source_dir = Path(out_dir) / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, source_dir / ("accepted" + source.suffix.lower()))
    write_json(source_dir / "accepted.json", accepted)
    directory, request_path = _paths(project_dir, spec["id"])
    if request_path.is_file():
        request = read_json(request_path)
        if request.get("request_id") != accepted.get("request_id") and re.fullmatch(r"[a-f0-9]{32}", str(accepted.get("request_id", ""))):
            old = directory / "history" / (accepted["request_id"] + ".json")
            request = read_json(old) if old.is_file() else None
        if request and request.get("request_id") == accepted.get("request_id"):
            write_json(source_dir / "request.json", request)
            (source_dir / "prompt.txt").write_text(request["prompt"], encoding="utf-8")
    (source_dir / "README.txt").write_text("Accepted conceptual raster is frozen. Rebuild layout/annotations from the project; never regenerate pixels automatically. New generation needs a new explicit request and review.\n", encoding="utf-8")
    return result
