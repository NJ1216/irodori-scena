"""Portable identities of optional downloads; never import application startup code."""
import ast
import json
import re
from pathlib import PurePosixPath

# The current oMLX recommendation and retained ones that existing model cards can still install.
OMLX_MANIFESTS = ("tools/omlx-runtime-requirements.txt", "tools/omlx-runtime-requirements-0.6.4.txt")


def static_value(node, values):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        items = [static_value(item, values) for item in node.elts]
        return tuple(items) if isinstance(node, ast.Tuple) else items
    if isinstance(node, ast.JoinedStr):
        return "".join(str(static_value(item.value, values)) if isinstance(item, ast.FormattedValue) else item.value for item in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
        left, right = static_value(node.left, values), static_value(node.right, values)
        return left + right if isinstance(node.op, ast.Add) else left * right
    raise ValueError("Not a supported static catalogue expression")


def catalog_literal(tree, field):
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and key.value == field:
                return ast.literal_eval(value.orelse if isinstance(value, ast.IfExp) else value)
    raise ValueError(f"Missing static catalogue field: {field}")


def quantized_distributions(tree, values):
    """Every (repo, revision) pair of the QUANTIZED_REPOS table, so a new distribution cannot be left out."""
    table = next(node.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "QUANTIZED_REPOS")
    for distribution in table.values:
        fields = {key.value: static_value(value, values) for key, value in zip(distribution.keys, distribution.values) if isinstance(key, ast.Constant) and key.value in {"repo", "revision"}}
        yield fields["repo"], fields["revision"]


def watermark_download(root):
    """The SilentCipher watermark model SCENA downloads for every PyTorch engine, pinned in tts_watermark.py."""
    tree = ast.parse((root / "server/modules/tts_watermark.py").read_text())
    values = {node.targets[0].id: node.value.value for node in tree.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
    return values["WATERMARK_REPO"], values["WATERMARK_REVISION"], "huggingface"


def mlx_distributions(root):
    """Repository and runtime identities of the Mac MLX catalogue and the supported oMLX target model."""
    tree = ast.parse((root / "server/modules/tts_mlx_variants.py").read_text())
    values = {node.targets[0].id: node.value.value for node in tree.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
    identities = [(call.args[1].value, call.args[2].value, "huggingface") for call in ast.walk(tree)
                  if isinstance(call, ast.Call) and getattr(call.func, "id", "") in {"_variant", "_large_variant", "_v5_variant"} and len(call.args) > 2 and isinstance(call.args[1], ast.Constant)]
    values["LARGE_MLX_PACKAGE"] = static_value(next(node.value for node in tree.body if isinstance(node, ast.Assign) and node.targets[0].id == "LARGE_MLX_PACKAGE"), values)
    runtimes = next(node.value for node in tree.body if isinstance(node, ast.Assign) and node.targets[0].id == "MLX_RUNTIMES")
    for runtime in runtimes.values:
        version = next(static_value(value, values) for key, value in zip(runtime.keys, runtime.values) if key.value == "version")
        if re.fullmatch(r"[a-f0-9]{40}", version):
            repository = re.search(r"codeload\.github\.com/([^/]+/[^/]+)/tar\.gz/", values["LARGE_MLX_PACKAGE"]).group(1)
            identities.append(("mlx-audio", version, "github:" + repository))
        else:
            identities.append(("pypi:mlx-audio", version, "pypi"))
    constants = ast.parse((root / "server/modules/constants.py").read_text())
    target = {node.targets[0].id: node.value.value for node in constants.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in {"MTP_TARGET_REPO", "MTP_TARGET_REVISION"}}
    identities.append((target["MTP_TARGET_REPO"], target["MTP_TARGET_REVISION"], "huggingface"))
    return identities


def service_downloads(root):
    """Runtime assets pinned outside the TTS catalogue: the MTP draft model, the llama.cpp runtime and the Rhubarb add-on."""
    tree = ast.parse((root / "server/modules/mtp_assets.py").read_text())
    mtp = {node.targets[0].id: node.value.value for node in tree.body
           if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
    llama = json.loads((root / "server/catalogs/llama-cpp-runtime.json").read_text())
    rhubarb = json.loads((root / "server/catalogs/rhubarb-runtime.json").read_text())
    rhubarb_repository = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)", rhubarb["sourceUrl"]).group(1)
    return [(mtp["MTP_DRAFT_REPO"], mtp["MTP_DRAFT_REVISION"], "huggingface"),
            (rhubarb_repository, rhubarb["upstreamCommit"], "github")] + [
        entry for release in [llama, *llama.get("retained", [])] for entry in _llama_downloads(release)]


def _llama_downloads(release):
    """The recommended llama.cpp build and the retained ones that bound model cards can still download."""
    repository = re.fullmatch(r"https://raw\.githubusercontent\.com/([^/]+/[^/]+)/[^/]+/LICENSE", release["license"]["url"]).group(1)
    version = release["version"]
    return [(repository, version, "github")] + [
        (PurePosixPath(artifact["url"]).stem, version, "asset:" + artifact["url"])
        for artifact in release["backends"]["cuda"]["artifacts"] if PurePosixPath(artifact["url"]).name.startswith("cudart-")] + [
        ("llvm-openmp-bundled-in-llama-cpp-windows", version, "asset:" + release["backends"]["cpu"]["artifacts"][0]["url"])]


def runtime_entries(root):
    values = {}
    tree = ast.parse((root / "server/modules/tts_catalog.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = static_value(node.value, values)
            except (KeyError, ValueError, TypeError):
                pass
    identities = [(values["ENGINE_REPO"], values[commit], "github") for commit in ("ENGINE_COMMIT", "MEANFLOW_ENGINE_COMMIT", "V5_ENGINE_COMMIT")]
    identities.extend((spec[0], spec[2], "huggingface") for spec in values["MODEL_SPECS"])
    large_tree = ast.parse((root / "server/modules/tts_large_assets.py").read_text())
    large = {node.targets[0].id: ast.literal_eval(node.value) for node in large_tree.body if isinstance(node, ast.Assign)}
    identities.append((large["LARGE_QUANTIZED_REPO"], large["LARGE_QUANTIZED_REVISION"], "huggingface"))
    quantized_tree = ast.parse((root / "server/modules/tts_windows_quantized_variants.py").read_text())
    quantized = {node.targets[0].id: node.value.value for node in quantized_tree.body
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
    identities.extend((repo, revision, "huggingface") for repo, revision in quantized_distributions(quantized_tree, {**large, **quantized}))
    identities.extend(mlx_distributions(root))
    identities.append(watermark_download(root))
    identities.extend(service_downloads(root))
    identities.extend([(catalog_literal(tree, "codecRepo"), values["CODEC_REVISION"], "huggingface"), (catalog_literal(tree, "tokenizerRepo"), catalog_literal(tree, "tokenizerRevision"), "huggingface")])
    for name, version, provider in dict.fromkeys(identities):
        if provider == "pypi":
            yield {"id": f"download:{name}@{version}", "ecosystem": "pypi", "name": name.removeprefix("pypi:"), "version": version, "source": f"https://pypi.org/project/{name.removeprefix('pypi:')}/{version}/", "license": "UNKNOWN", "scope": "runtime-download"}, []
            continue
        if provider.startswith("asset:"):
            yield {"id": f"download:{name}@{version}", "ecosystem": "release-asset", "name": name, "version": version, "source": provider[6:], "license": "SEE LICENSE TEXT", "scope": "runtime-download", "status": "needs-review"}, []
            continue
        repository = name
        if provider.startswith("github:"):
            repository, provider = provider.split(":", 1)[1], "github"
        host = "github.com" if provider == "github" else "huggingface.co"
        yield {"id": f"download:{name}@{version}", "ecosystem": provider, "name": name, "version": version, "source": f"https://{host}/{repository}/tree/{version}", "license": "SEE MODEL OR ENGINE TERMS", "scope": "runtime-download", "status": "needs-review"}, []
    seen = set()
    for line in [line for manifest in OMLX_MANIFESTS for line in (root / manifest).read_text().splitlines()]:
        if line in seen:
            continue
        seen.add(line)
        if "==" in line and not line.startswith("#"):
            name, version = line.split("==", 1)
            yield {"id": f"download:pypi:{name}@{version}", "ecosystem": "pypi", "name": name, "version": version, "source": f"https://pypi.org/project/{name}/{version}/", "license": "UNKNOWN", "scope": "runtime-download"}, []
        match = re.fullmatch(r"(.+) @ git\+https://github.com/(.+)\.git@([a-f0-9]{40})", line)
        if match:
            name, repo, version = match.groups()
            yield {"id": f"download:{name}@{version}", "ecosystem": "github", "name": name, "version": version, "source": f"https://github.com/{repo}/tree/{version}", "license": "SEE ENGINE TERMS", "scope": "runtime-download", "status": "needs-review"}, []
