"""One public interface for preparation, execution, and offline reporting."""

import argparse
import json
import sys
from pathlib import Path

from .abra import checks, platform
from .data import environments
from .data.fetch import Fetch
from .data.recipe import DEFAULT, Recipe
from .engine import ledger, prepare, reconcile, run
from .engine.errors import public
from .engine.files import encoded, read, sha
from .paths import SetupError, initialize


def parser():
    cli = argparse.ArgumentParser(prog="rollout", description="通用基准评测 · eval-pre")
    cmds = cli.add_subparsers(dest="action", required=True)

    def selection(p):
        p.add_argument("--recipe", default=DEFAULT)
        p.add_argument("--dataset", action="append", help="仅选此项，可重复")

    p = cmds.add_parser("login", help="在工作目录登录 eval-pre")
    p.add_argument("--email", help="使用邮箱与密码登录，留空使用设备登录")
    cmds.add_parser("models", help="列出登记的模型别名及服务，不显示令牌")
    p = cmds.add_parser("doctor", help="检查安装和运行条件")
    selection(p)
    p.add_argument("--model", default="flash")
    p.add_argument("--online", action="store_true", help="只读检查平台、分析机和镜像")
    p = cmds.add_parser("images", help="导出配方镜像清单，可只读核验仓库")
    selection(p)
    p.add_argument("--check", action="store_true")
    p = cmds.add_parser("data", help="准备与核对评测数据")
    p.add_argument("operation", choices=["prepare", "verify"])
    p.add_argument("recipe", nargs="?", default=DEFAULT)
    p.add_argument("--dataset", action="append")
    p.add_argument("--source", type=Path, help="授权离线快照根目录")
    p.add_argument("--offline", action="store_true")
    p.add_argument(
        "--runtime", action="store_true", help="同时准备工具镜像所需的完整语料和索引"
    )
    p = cmds.add_parser("setup", help="准备隔离环境和分词器")
    p.add_argument(
        "component",
        choices=[
            "config",
            "automation",
            "validators",
            "math",
            "analysis-math",
            "tokenizer",
        ],
    )
    p.add_argument("--source", type=Path)
    p.add_argument("--wheels", type=Path)
    p.add_argument("--offline", action="store_true")
    p = cmds.add_parser("run", help="创建并运行一个正式批次")
    selection(p)
    p.add_argument("--model", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--slots", type=int, required=True, help="本批获准使用的作答并发数")
    p.add_argument("--offline-data", action="store_true")
    for sub, desc in [
        ("resume", "按原账本继续"),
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


def perform(args):
    initialize()
    action = args.action
    if action == "login":
        return platform.login(args.email)
    if action == "models":
        from .abra.service import private_text
        from .paths import PRIVATE

        if not (PRIVATE / "environment.json").is_file():
            raise SetupError("请先执行 rollout setup config")
        profiles = json.loads(private_text(PRIVATE / "environment.json"))["models"]
        return dict(
            models=[
                dict(alias=k, service=v["service"], model=v["model"], quota=v["quota"])
                for k, v in profiles.items()
            ]
        )
    if action == "setup":
        kind = args.component
        if kind == "config":
            return environments.templates()
        if kind == "tokenizer":
            if not args.source:
                raise SetupError("请使用 --source 指定授权的 K3 分词器目录")
            environments.tokenizer(args.source, args.wheels, args.offline)
        elif kind == "analysis-math":
            from .grading.install_math import install

            install(Fetch(args.source, args.offline))
        else:
            environments.setup(kind, args.offline)
        return dict(installed=kind)
    if action in ("doctor", "data", "run", "images"):
        recipe = Recipe(args.recipe, args.dataset)
        if action == "images":
            from .engine.files import freeze
            from .paths import LOCAL, secure

            refs = checks.image_inventory(recipe, verify=args.check, standalone=True)
            path = secure(LOCAL / "images") / (sha(encoded(refs)) + ".json")
            freeze(path, refs)
            return dict(count=len(refs), checked=args.check, manifest=str(path))
        if action == "doctor":
            checks_by_name = checks.local(recipe, args.model)
            result = dict(
                recipe=recipe.name,
                count=recipe.count,
                checks=checks_by_name,
                ready=all(checks_by_name.values()),
            )
            if args.online and result["ready"]:
                result["online"] = checks.online(
                    recipe, run.config(recipe, args.model, 1), set()
                )
            return result
        if action == "data":
            idx = recipe.prepare(
                Fetch(args.source, args.offline),
                args.runtime,
                lambda n: print(f"准备 {n}", file=sys.stderr, flush=True),
            )
            result = dict(
                recipe=recipe.name,
                datasets=recipe.order,
                count=recipe.count,
                index_sha256=sha(encoded(idx)),
            )
            if args.operation == "verify":
                schedule = recipe.schedule(idx)
                cases = prepare.assemble(
                    dict(solve_timeout_sec=recipe.config["solve_timeout_sec"]), schedule
                )
                result.update(recipe.verify(cases, schedule))
            return result
        if not 1 <= args.slots <= recipe.config["limits"]["slots"]:
            raise SetupError("并发数超出配方范围")
        missing = [k for k, v in checks.local(recipe, args.model).items() if not v]
        if missing:
            raise SetupError(
                "请先完成 doctor 检查，缺少或无效的项目有 " + ", ".join(missing)
            )
        return run.execute(
            run.directory(args.name),
            dict(
                recipe=args.recipe,
                datasets=recipe.order,
                model=args.model,
                slots=args.slots,
            ),
            args.offline_data,
        )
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
        from .abra import abra, analysis_host
        from .engine.grade import quota

        c = read(root / "config.json")
        analysis_host.configure(c)
        if (root / "decisions.json").exists():
            raise SetupError("已封存的评测不可修改")
        ledger.manifest(root, prepare.BASE)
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
