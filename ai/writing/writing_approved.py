"""Load the approved local Writing profile and its inference-only bundle."""
from functools import partial
import json
import os
from pathlib import Path

import joblib

from data import ROOT
from gec_postedit import keep_safe_edits
from gec_safety import GUARD_VERSION
from inference import WritingEngine
from writing_candidate_models import WEIGHTS, digest, verified_weights

DEFAULT_CEFR = ROOT / "artifacts/cefr-my-first-run"
CEFR_SHA = "1c51e4e33b2cc423ba8dd6372cb0ff6c1eeffb9e2c4911045998a796c188e161"
PRONUNCIATION_SHA = "b60748aaaa0ac74b4a8c9c2640a8e31498cc82f8f6f77fb251a82a530ac8eb06"


def load_profile(config, cefr):
    """Validate the installed bundle before constructing either model."""
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    import errant
    import torch
    from approved_article.deletion import deletion_guard
    from approved_article.runtime import ApprovedGector
    from local_feedback import LlamaRuntime
    from writing_candidate import RUNTIME_SHA256, VerifiedChecklistFeedback

    if cefr.resolve() != DEFAULT_CEFR.resolve():
        raise ValueError("The approved Writing profile requires the pinned DeBERTa adapter")
    bundle = ROOT / config["bundle"]
    manifest_file = bundle / "manifest.json"
    if digest(manifest_file) != config["manifestSha256"]:
        raise ValueError("Approved Writing bundle manifest hash mismatch")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    for location, directory in (("source", ROOT), ("binaries", bundle)):
        for name, expected in manifest[location].items():
            if digest(directory / name) != expected:
                raise ValueError(f"Approved Writing asset hash mismatch: {name}")
    stats = bundle / "statistics.joblib"
    if digest(stats) != manifest["statisticsSha256"]:
        raise ValueError("Approved Writing inference statistics hash mismatch")
    assets = joblib.load(stats)
    pronunciation = ROOT.parents[1] / "backend/EnglishLearning.Api/Resources/Pronunciation/en_US.txt.gz"
    if digest(pronunciation) != PRONUNCIATION_SHA:
        raise ValueError("Approved Writing pronunciation dictionary hash mismatch")

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    allows = deletion_guard(assets["noun_prior"], assets["deletion_model"], assets["deletion_policy"])
    engine = WritingEngine(cefr, device="cpu",
                           gec_factory=lambda: ApprovedGector(errant.load("en"), bundle, assets, pronunciation),
                           edit_guard=partial(keep_safe_edits, allow_article_deletion=allows),
                           guard_version=GUARD_VERSION + "+trained-the-deletion-v1")
    if engine.cefr.adapter_sha256 != CEFR_SHA:
        raise ValueError("Approved Writing DeBERTa hash mismatch")

    residual = manifest.get("residualDeletion")
    if residual is not None:
        from approved_article.residual_deletion import ResidualArticleGate, VERSION

        classifier_path = bundle / "residual-deletion.joblib"
        if (residual["version"] != VERSION or residual["cut"] != .90
                or digest(classifier_path) != residual["sha256"]):
            raise ValueError("Approved Writing residual deletion assets mismatch")
        engine.edit_guard = ResidualArticleGate(allows, engine.gec, joblib.load(classifier_path), residual["cut"])
        engine.gec.run_name += VERSION
        engine.guard_version += VERSION

    runtime = bundle / "llama/llama-server.exe"
    if digest(runtime) != RUNTIME_SHA256:
        raise ValueError("Approved Writing llama-server hash mismatch")
    model = verified_weights("qwen", bundle)
    weights = {"modelId":"ggml-org/Qwen3.5-4B-GGUF", "modelSha256":WEIGHTS["qwen"][1],
               "runtimePath":str(runtime), "modelPath":str(model)}
    device = os.getenv("WRITING_CANDIDATE_VULKAN_DEVICE", "Vulkan1")
    feedback = VerifiedChecklistFeedback(LlamaRuntime(weights, gpu_device=device, output_tokens=432,
                                                      retain_on_cancel=True), configured=True)
    return engine, feedback
