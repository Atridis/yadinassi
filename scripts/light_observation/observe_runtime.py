"""In-container observer: only emit validated, bounded witnesses."""
from pathlib import Path
import json
import re
import sys

import packet

MODULE = "Launcher/Forms/Main/Ext/Form/Module.bsl"
FORM_FILES = (
    "Launcher.xml", "Launcher/Ext/ObjectModule.bsl",
    "Launcher/Forms/Main.xml", "Launcher/Forms/Main/Ext/Form.xml",
)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def observation(raw, nonce):
    if len(raw) > 8192:
        raise ValueError("oversized marker")
    marker = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs)
    if (type(marker) is not dict or set(marker) != {"nonce", "lines"}
            or marker["nonce"] != nonce or type(marker["lines"]) is not list
            or len(marker["lines"]) != len(packet.RULES) + 2
            or any(type(line) is not str or not line.isascii() or len(line) > 112
                   or "\n" in line or "\r" in line for line in marker["lines"])):
        raise ValueError("invalid marker")
    return packet.validate(("\n".join(marker["lines"]) + "\n").encode("ascii"))


def run(nonce, stage, suite):
    root = stage.ROOT
    evidence = root / "light-case"
    database = root / "db"
    config = root / "config"
    evidence.mkdir(mode=0o700)
    config.mkdir(mode=0o700)
    create_log, create_result = evidence / "create.log", evidence / "create.result"
    stage.process([str(stage.ONEC), "CREATEINFOBASE", f'File="{database}";',
                   "/Lru", "/Out", str(create_log), "/DumpResult", str(create_result)],
                  evidence, evidence / "create-console.log")
    stage.require_zero_result(create_result, 0)
    stage.batch("config", database, evidence, ["/DumpConfigToFiles", str(config),
                                               "-Format", "Hierarchical"])
    report = stage.run()
    if (report["status"] != "ok" or not all(report[flag] is True for flag in stage.FLAGS)
            or report["actual_version"] != stage.EXPECTED_VERSION
            or report["version_source"] != "SystemInfo.AppVersion"):
        raise ValueError("unverified bootstrap")
    src = evidence / "source"
    templates = stage.INPUTS / "launcher/launcher_1c"
    for relative in FORM_FILES:
        target = src / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(suite.secure_bytes(templates / relative, 65536))
    module = suite.secure_bytes(stage.INPUTS / "light-observation/Module.bsl", 65536)
    target = src / MODULE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(module)
    suite.client_wiring(src)
    epf = evidence / "Observer.epf"
    stage.batch("build", database, evidence,
                ["/LoadExternalDataProcessorOrReportFromFiles", str(src / "Launcher.xml"),
                 str(epf)], "NativeSmoke")
    stage.require_epf(epf)
    dumped = evidence / "roundtrip"
    dumped.mkdir()
    stage.batch("redump", database, evidence,
                ["/DumpExternalDataProcessorOrReportToFiles", str(dumped / "Launcher.xml"),
                 str(epf)], "NativeSmoke")
    suite.client_wiring(dumped)
    if suite.generated_module(suite.secure_bytes(dumped / MODULE, 65536)) != module:
        raise ValueError("observer changed in Designer")
    marker = evidence / "observation.json"
    stage.absent(marker)
    log = evidence / "enterprise.log"
    stage.process(stage.command("ENTERPRISE", database, "NativeSmoke")
                  + ["/RunModeManagedApplication", "/VL", "ru_RU", "/Execute", str(epf),
                     "/C", nonce, "/Out", str(log)],
                  evidence, evidence / "enterprise-console.log")
    if not suite.native_processes_quiet(stage.ONEC):
        raise ValueError("native process remains")
    from hashlib import sha256
    return {"version": report["actual_version"], "nonce": nonce,
            "module_sha256": sha256(module).hexdigest(),
            "observations": observation(suite.secure_bytes(marker, 8192), nonce)}


def main(arguments):
    if len(arguments) != 1 or not re.fullmatch(r"[0-9a-f]{32}", arguments[0]):
        return 2
    try:
        sys.path.insert(0, "/smoke/bootstrap")
        import full_suite
        import run_stage
        result = run(arguments[0], run_stage, full_suite)
    except Exception:
        print("native-observation: not verified", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
