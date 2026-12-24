"""Offline candidate preflight and a separate, opt-in server-side command for paid generation."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))


def main():
    from app.ai.evaluation_inputs import (
        check_freeze,
        contract,
        inspect_cases,
        private_directory,
    )
    from app.ai.evaluation_runner import Blocked, run_frozen

    parser = argparse.ArgumentParser(description="独立合成题核对，默认不外发。")
    commands = parser.add_subparsers(dest="action", required=True)
    check = commands.add_parser(
        "preflight", help="本机结构检查，不读取标准答案、密钥或账本"
    )
    check.add_argument("directory", type=Path)
    check.add_argument("--frozen", action="store_true", help="同时核对冻结清单")
    execute = commands.add_parser(
        "run", help="仅供已获单独授权的服务端评测进程使用，会产生费用"
    )
    execute.add_argument("directory", type=Path)
    execute.add_argument("--resume-sha256", help="显式核对停机快照和原回执，仅启动剩余题")
    args = parser.parse_args()
    try:
        directory = private_directory(args.directory)
        if args.action == "preflight":
            summary, _ = inspect_cases(directory)
            summary.update(contract=contract(), freeze_checked=False, requests=0)
            if args.frozen:
                manifest, digest = check_freeze(directory, summary)
                summary.update(
                    freeze_checked=True,
                    manifest_sha256=digest,
                    max_cost_fen=manifest.max_cost_fen,
                )
            ok = summary["structurally_valid"]
        else:
            summary = run_frozen(directory, resume_sha256=args.resume_sha256)
            ok = not summary["stop_reason"]
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    except Blocked as exc:
        print(str(exc), file=sys.stderr)
    except Exception:  # noqa: BLE001
        # Raw file/DB/HTTP errors can include private data. Never echo them to job logs.
        print(
            "检查未通过或批次中断。请核对本机文件、冻结清单和已有回执，禁止重复发起。",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
