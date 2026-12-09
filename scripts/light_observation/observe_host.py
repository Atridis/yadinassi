"""Run the fixed diagnostic only on a host with the approved image installed.

No registry access, credential lookup, or use of existing 1C databases.
Run on a dedicated runner with an authorized local Docker daemon.
"""
import argparse
import importlib.util
import json
from hashlib import sha256
from pathlib import Path
import tempfile
from uuid import uuid4

import packet
from observe_runtime import observation, unique_pairs
from stage_container import prepare, render_module


def load_script(root, name):
    spec = importlib.util.spec_from_file_location(name, root / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify(raw, *, version, nonce, expected_module):
    if type(raw) is not bytes or not 0 < len(raw) <= 8192:
        raise ValueError("invalid native result size")
    report = json.loads(raw.decode("ascii"), object_pairs_hook=unique_pairs)
    if (type(report) is not dict or set(report) != {"version", "nonce", "module_sha256", "observations"}
            or report["version"] != version or report["nonce"] != nonce
            or report["module_sha256"] != sha256(expected_module).hexdigest()):
        raise ValueError("native result does not match launch")
    rows = report["observations"]
    if type(rows) is not dict or tuple(rows) != tuple(packet.RULES):
        raise ValueError("unexpected observations")
    if any(type(value) is not str for value in rows.values()):
        raise ValueError("unexpected observation type")
    lines = ["light-remaining-v1", *(f"{key}: {value}" for key, value in rows.items()),
             "light-remaining-done"]
    observation(json.dumps({"nonce": nonce, "lines": lines}).encode("ascii"), nonce)
    return report


def run(root, *, start=None):
    smoke = load_script(root, "native_1c_smoke")
    lifecycle = load_script(root, "native_1c_docker_lifecycle")
    nonce = uuid4().hex
    name = "onec-light-observation-" + nonce
    with tempfile.TemporaryDirectory(prefix="light-observe-") as temporary:
        base = Path(temporary)
        config = base / "docker"
        config.mkdir(mode=0o700)
        command = prepare(smoke, base / "mount", nonce)
        if command[:2] != ["docker", "run"]:
            raise ValueError("unexpected launch command")
        create = ["docker", "create", "--label", f"{lifecycle.OWNER_LABEL}={nonce}", *command[2:]]
        code, raw = lifecycle.run_owned(
            create, smoke.docker_environment(config), name=name, nonce=nonce,
            image=smoke.IMAGE, seconds=960, output_limit=8192, runner=start,
        )
        if code != 0:
            raise ValueError("native observation failed")
        return verify(raw, version=smoke.EXPECTED_VERSION, nonce=nonce,
                      expected_module=render_module(nonce))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("output already exists")
        report = run(args.repository.resolve(strict=True))
        with args.output.open("x", encoding="ascii") as stream:
            json.dump(report, stream, separators=(",", ":"))
            stream.write("\n")
    except Exception:
        parser.exit(1, "Native observations not verified; no report published.\n")


if __name__ == "__main__":
    main()
