"""One public interface for preparation, execution, and offline reporting."""

import argparse
import json
import sys
from pathlib import Path

from . import config
from .abra import abra, checks
from .data.fetch import Fetch
from .data.recipe import DEFAULT, Recipe
from .engine import ledger, prepare, reconcile, run
from .engine.errors import public
from .engine.files import encoded, read, sha
from .paths import BASE, SetupError, initialize


def slot_count(value):
    if not value.isascii() or not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("必须是正整数")
    return int(value)


def parser():
    cli = argparse.ArgumentParser(prog="rollout", description="通用基准评测")
    cmds = cli.add_subparsers(dest="action", required=True)

    def selection(p):
        p.add_argument("--recipe", default=DEFAULT)
        p.add_argument(
            "--repo",
            choices=("abranext", "abralite"),
            help="选择配方中已验证的 Harness",
        )
        p.add_argument("--commit", help="校验所选 repo 的完整 40 位提交")
        p.add_argument("--dataset", action="append", help="仅选此项，可重复")

    cmds.add_parser("models", help="列出已登记的原始模型 ID 和 provider")
    p = cmds.add_parser("doctor", help="检查安装和运行条件")
    selection(p)
    p.add_argument("--model")
    p.add_argument("--online", action="store_true", help="只读检查平台和判分环境")
    p = cmds.add_parser("images", help="导出、核验或同步锁定镜像")
    selection(p)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="通过分析机只读核验原始镜像清单"
    )
    mode.add_argument(
        "--inspect", action="store_true", help="在本机读取原始清单并计算摘要"
    )
    mode.add_argument(
        "--sync",
        nargs=2,
        metavar=("SOURCE", "TARGET"),
        help="将来源镜像同步至锁定的目标地址",
    )
    p = cmds.add_parser("data", help="准备与核对评测数据")
    p.add_argument("operation", choices=["prepare", "verify"])
    p.add_argument("recipe", nargs="?", default=DEFAULT)
    p.add_argument("--dataset", action="append")
    p.add_argument("--source", type=Path, help="授权离线快照根目录")
    p.add_argument("--offline", action="store_true")
    p.add_argument(
        "--runtime", action="store_true", help="同时准备工具镜像所需的完整语料和索引"
    )
    p = cmds.add_parser("setup", help="准备数据及判分环境并预检，全程不发题")
    selection(p)
    p.add_argument("--source", type=Path, help="导入已授权的原始快照")
    p.add_argument("--offline-data", action="store_true", help="禁用数据和判分依赖下载")
    p = cmds.add_parser("run", allow_abbrev=False, help="创建并运行一个正式批次")
    selection(p)
    p.add_argument("--name", required=True)
    p.add_argument("--model", required=True, help="服务提供的原始模型 ID")
    p.add_argument(
        "--slots", required=True, type=slot_count, help="本批可用的作答并发数"
    )
    p.add_argument(
        "--judge-slots",
        type=slot_count,
        help="模型裁判并发，所选基准使用模型裁判时必填",
    )
    p.add_argument(
        "--verification-slots",
        type=slot_count,
        help="独立沙盒验证并发，所选基准需要独立验证时必填",
    )
    p.add_argument("--offline-data", action="store_true")
    for sub, desc in [
        ("resume", "沿用原批次的并发和账本继续"),
        ("status", "查看本地进度"),
        ("report", "从已复核的结果生成报告"),
        ("recover", "处理已核实的运行故障"),
    ]:
        p = cmds.add_parser(sub, help=desc)
        p.add_argument("name")
        if sub == "report":
            p.add_argument("--baseline", type=Path)
        if sub == "recover":
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--run-id")
            group.add_argument("--evidence", type=Path)
            group.add_argument("--quota", choices=["answer", "judge"])
    return cli


def prepare_data(recipe, fetch, verify, runtime=False):
    idx = recipe.prepare(
        fetch, runtime, lambda n: print(f"准备 {n}", file=sys.stderr, flush=True)
    )
    result = dict(
        recipe=recipe.name,
        datasets=recipe.order,
        count=recipe.count,
        index_sha256=sha(encoded(idx)),
    )
    if verify:
        schedule = recipe.schedule(idx)
        cases = prepare.assemble(
            dict(solve_timeout_sec=recipe.config["solve_timeout_sec"]), schedule
        )
        result.update(recipe.verify(cases, schedule))
    return result


def perform(args):
    action = args.action
    if action in ("setup", "doctor"):
        available = checks.tools()
        missing = [name for name, ok in available.items() if not ok]
        if missing:
            message = "缺少或无法运行的工具：" + "、".join(missing)
            if action == "setup":
                raise SetupError(message)
            return dict(ready=False, checks=available, hint=message)
    initialize()
    if action == "models":
        models = config.registered(config.load())
        return dict(
            models=[dict(id=mid, provider=name) for mid, name in models.items()]
        )
    if action == "setup" and config.create():
        return dict(
            created=".private/config.yaml",
            next="填写 .private/config.yaml 后再次执行 uv run rollout setup",
        )
    if action in ("doctor", "data", "run", "images", "setup"):
        recipe = Recipe(
            args.recipe,
            args.dataset,
            repo=getattr(args, "repo", None),
            commit=getattr(args, "commit", None),
        )
        target = {k: recipe.config[k] for k in ("repo", "commit")}
        if action == "images":
            from .abra import registry
            from .engine.files import freeze
            from .paths import LOCAL, secure

            refs = checks.images(recipe)
            if args.sync:
                source, target = args.sync
                if target not in refs:
                    raise SetupError("目标必须是当前配方中锁定的完整镜像地址")
                return dict(copied=registry.sync(source, target), verified=target)
            if args.check:
                registry.verify(refs, checks.build(recipe))
            if args.inspect:
                registry.inspect(refs, checks.build(recipe))
            path = secure(LOCAL / "images") / (sha(encoded(refs)) + ".json")
            freeze(path, refs)
            return dict(
                **target,
                count=len(refs),
                checked=args.check or args.inspect,
                manifest=str(path),
            )
        if action == "data":
            return prepare_data(
                recipe,
                Fetch(args.source, args.offline),
                args.operation == "verify",
                args.runtime,
            )
        if action == "doctor" and not config.CONFIG.exists():
            return dict(
                ready=False,
                checks=available | {".private/config.yaml": False},
                hint="请执行 uv run rollout setup",
            )
        if action == "run":
            root = run.directory(args.name)
            slots = run.concurrency(
                recipe, args.slots, args.judge_slots, args.verification_slots
            )
        models = config.registered(config.load())
        if action == "run" or (action == "doctor" and args.model is not None):
            selected = [config.select(models, args.model)]
        else:
            selected = [config.select(models, mid) for mid in models]
        if action == "run":
            missing = [
                k
                for k, v in checks.local(recipe, selected, checks.tools()).items()
                if not v
            ]
            if missing:
                raise SetupError(
                    "请执行 uv run rollout setup，缺少或无效的项目有 "
                    + ", ".join(missing)
                )
            return run.execute(
                root,
                dict(
                    recipe=args.recipe,
                    **target,
                    datasets=recipe.order,
                    model=args.model,
                    **slots,
                ),
                args.offline_data,
            )
        result = dict(
            **target,
            recipe=recipe.name,
            count=recipe.count,
            models=[m["model"] for m in selected],
        )
        result["checks"] = checks.local(recipe, selected, available)
        result["ready"] = all(result["checks"].values())
        if not result["ready"] and action == "setup":
            missing = [k for k, ok in result["checks"].items() if not ok]
            raise SetupError(
                "请检查配置和本机环境，缺少或无效的项目有 " + ", ".join(missing)
            )
        if result["ready"] and (action == "setup" or args.online):
            if action == "setup":
                result["data"] = prepare_data(
                    recipe, Fetch(args.source, args.offline_data), True
                )
            print(
                "检查 AgenticFS、本地判分、镜像版本锁和在途量",
                file=sys.stderr,
                flush=True,
            )
            result["online"] = checks.environment(recipe, None, set())
        return result
    root = run.directory(args.name)
    if not (root / "request.json").is_file():
        raise SetupError("运行目录不存在")
    if action == "status":
        return run.status(root)
    if action == "resume":
        return run.execute(root)
    with ledger.locked(root):
        if action == "report":
            from .reporting.report import generate

            return generate(root, args.baseline)
        from .engine.grade import quota

        c = read(root / "config.json")
        if (root / "decisions.json").exists():
            raise SetupError("已封存的评测不可修改")
        ledger.manifest(root, BASE)
        abra.preflight(c)
        if args.run_id:
            reconcile.resume(root, args.run_id)
        elif args.evidence:
            reconcile.release(root, args.evidence)
        else:
            quota(
                c if args.quota == "answer" else read(root / "schedule.json")["judge"]
            ).recover()
        return run.status(root)


def main():
    try:
        result = perform(parser().parse_args())
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result.get("ready", True) else 1
    except SetupError as exc:
        print(str(exc), file=sys.stderr)
    except BlockingIOError:
        print("相同目录的操作正在进行", file=sys.stderr)
    except Exception as exc:
        print("操作未完成", public(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
