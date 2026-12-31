"""One public interface for preparation, execution, and offline reporting."""

import argparse
import json
import sys
from pathlib import Path

from . import config
from .abra import abra, agenticfs, checks
from .data.fetch import Fetch
from .data.recipe import Recipe
from .engine import allocation, ledger, prepare, reconcile, run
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

    def recipe_args(p):
        p.allow_abbrev = False
        p.add_argument("--recipe", required=True, help="recipes 下的配方目录名")
        p.add_argument(
            "--dataset", action="append", help="仅选此项，可重复，省略时运行配方全套"
        )

    def selection(p):
        recipe_args(p)
        p.add_argument(
            "--repo",
            required=True,
            help="指定 Harness，例如 abralite",
        )
        p.add_argument(
            "--commit",
            help="须与配方中所选 repo 的 40 位锁定提交一致，省略时使用该提交",
        )

    cmds.add_parser("init", help="仅创建 .private/config.yaml，已存在则跳过")
    cmds.add_parser("models", help="列出已登记的原始模型 ID 和 provider")
    p = cmds.add_parser(
        "build",
        allow_abbrev=False,
        help="开发维护：提交一次合成验证，核验 AbraLite 构建后更新配方锁",
    )
    for name in ("recipe", "repo", "commit", "provider", "model"):
        p.add_argument("--" + name, required=True)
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
        action="append",
        nargs=2,
        metavar=("SOURCE", "TARGET"),
        help="同步到配方锁定的目标，可重复指定来源和目标",
    )
    mode.add_argument(
        "--sync-locked",
        action="store_true",
        help="按来源锁去重、复用并同步所选工具镜像",
    )
    p = cmds.add_parser("data", help="准备与核对评测数据")
    p.add_argument("operation", choices=["prepare", "verify"])
    recipe_args(p)
    p.add_argument("--source", type=Path, help="授权离线快照根目录")
    p.add_argument("--offline", action="store_true")
    p.add_argument(
        "--runtime", action="store_true", help="同时准备工具镜像所需的完整语料和索引"
    )
    p = cmds.add_parser("setup", help="按配方准备数据和判分环境，在线预检，不发题")
    recipe_args(p)
    p.add_argument("--source", type=Path, help="导入已授权的原始快照")
    p.add_argument("--offline-data", action="store_true", help="禁用数据和判分依赖下载")
    p = cmds.add_parser("run", help="校验模型与 Harness 后运行评测")
    selection(p)
    p.add_argument("--name", required=True, help="评测名称，结果保存在 runs/<name>/")
    p.add_argument("--provider", required=True, help="配置中 providers 下的服务名")
    p.add_argument("--model", required=True, help="服务提供的原始模型 ID")
    p.add_argument("--slots", required=True, type=slot_count, help="作答并发数")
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
    p = cmds.add_parser(
        "scale", allow_abbrev=False, help="调整运行中的评测并发，缩容时保留在途任务"
    )
    p.add_argument("name", help="评测名称")
    for lane, label in zip(
        allocation.LANES, ("作答", "模型裁判", "独立验证"), strict=True
    ):
        p.add_argument(
            "--" + lane.replace("_", "-"), type=slot_count, help=label + "并发"
        )
    for sub, desc in [
        ("resume", "使用原评测名称和已保存的参数恢复评测"),
        ("status", "查看本地进度"),
        ("report", "从已复核的结果生成报告"),
        ("recover", "处理已核实的运行故障"),
    ]:
        p = cmds.add_parser(sub, help=desc)
        p.add_argument("name", help="评测名称")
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
        cases = prepare.assemble(recipe.config, schedule)
        result.update(recipe.verify(cases, schedule))
    return result


def perform(args):
    action = args.action
    if action == "init":
        return {"created" if config.create() else "skipped": ".private/config.yaml"}
    if action in ("setup", "data"):
        recipe = Recipe(args.recipe, args.dataset)
    elif action in ("run", "images"):
        recipe = Recipe(args.recipe, args.dataset, repo=args.repo, commit=args.commit)
        target = {k: recipe.config[k] for k in ("repo", "commit")}
    if action == "setup":
        available = checks.tools()
        missing = [name for name, ok in available.items() if not ok]
        if missing:
            raise SetupError("缺少或无法运行的工具：" + "、".join(missing))
    initialize()
    if action == "build":
        from .abra.build import build

        return build(
            Recipe(args.recipe), args.repo, args.commit, args.provider, args.model
        )
    if action == "models":
        models = config.registered(config.load())
        return dict(
            models=[
                dict(id=mid, provider=name)
                for name, ids in models.items()
                for mid in ids
            ]
        )
    if action == "setup":
        agenticfs.settings()
        data = prepare_data(recipe, Fetch(args.source, args.offline_data), True)
        print("检查 AgenticFS、本地判分和平台在途量", file=sys.stderr, flush=True)
        return dict(
            recipe=recipe.name,
            ready=True,
            checks=available,
            data=data,
            online=checks.environment(recipe, set()),
        )
    if action == "data":
        return prepare_data(
            recipe,
            Fetch(args.source, args.offline),
            args.operation == "verify",
            args.runtime,
        )
    if action == "run":
        root = run.directory(args.name)
        request = dict(
            recipe=recipe.name,
            **target,
            datasets=recipe.order,
            provider=args.provider,
            model=args.model,
            offline_data=args.offline_data,
            **run.concurrency(
                recipe, args.slots, args.judge_slots, args.verification_slots
            ),
        )
        return run.execute(root, request, recipe)
    if action == "images":
        from .abra import registry
        from .engine.files import freeze
        from .paths import LOCAL, secure

        refs = checks.images(recipe)
        if args.sync or args.sync_locked:
            from .abra.native_queue import synchronize

            pairs = checks.tool_images(recipe) if args.sync_locked else args.sync
            return dict(**target, **synchronize(pairs, refs, checks.build(recipe)))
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
    root = run.directory(args.name)
    if not (root / "request.json").is_file():
        raise SetupError("运行目录不存在")
    if action == "scale":
        return allocation.scale(root, **{k: getattr(args, k) for k in allocation.LANES})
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
        return 0
    except SetupError as exc:
        print(str(exc), file=sys.stderr)
    except BlockingIOError:
        print("相同目录的操作正在进行", file=sys.stderr)
    except Exception as exc:
        print("操作未完成", public(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
