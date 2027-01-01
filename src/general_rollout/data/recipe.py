"""Assemble the evaluation index without a training pool or previous experiment."""

import json
from importlib import import_module

from general_rollout.abra import abra, checks
from general_rollout.benchmarks import adapter, benchmark_id, describe, directory
from general_rollout.engine.files import encoded, freeze, read, sha
from general_rollout.engine.ledger import Sample, locked, sample_counts
from general_rollout.paths import LOCAL, POOLS, RAW, RECIPES, SetupError, secure

from .fetch import Fetch


class Recipe:
    def __init__(self, name, selected=None, *, repo=None, commit=None):
        if not name.isidentifier() or not (RECIPES / name / "recipe.json").exists():
            raise SetupError("找不到评测配方")
        self.name = name
        self.folder = RECIPES / name
        self.protocol = read(self.folder / "recipe.json")
        if commit is not None and repo is None:
            raise SetupError("--commit 需要同时指定 --repo")
        self.config = self.protocol.copy()
        if repo is not None:
            self.config["repo"] = repo
            build = checks.build(self)
            if commit is not None and commit != build["commit"]:
                raise SetupError(
                    "--commit 与所选 repo 的已验证构建不符，请使用配方锁定的完整提交"
                )
            self.config.update(
                {
                    k: build[k]
                    for k in (
                        "commit",
                        "lite_defaults",
                        "lite_settings",
                    )
                    if k in build
                }
            )
        self.inventory = read(self.folder / "inventory.json")
        order = self.config["order"]
        if len(set(order)) != len(order) or set(order) != set(
            self.inventory["datasets"]
        ):
            raise ValueError("invalid recipe")
        if not set(self.protocol["image_inputs"]) <= set(order):
            raise ValueError("invalid image input requirements")
        tools = {
            n
            for n in order
            if adapter(n)[2] == "dind" or hasattr(adapter(n)[0], "verification_env")
        }
        if tools or "dind" in self.config:
            abra.validate_dind(self.config.get("dind"), tools)
        self.order = [n for n in order if not selected or n in selected]
        if not self.order or selected and set(selected) != set(self.order):
            raise SetupError("配方中没有指定的基准")
        for n in self.order:
            if benchmark_id(describe(n).title) != n:
                raise SetupError("基准 ID 与完整数据集名称不匹配")
            lock = directory(n) / "source.lock.json"
            if sha(lock.read_bytes()) != self.inventory["datasets"][n]["source_lock"]:
                raise SetupError(f"{n} 的版本清单与配方不符")

    @property
    def count(self):
        return sum(
            sum(
                sample_counts(
                    dict(self.config, samples_per_case=1),
                    n,
                    self.inventory["datasets"][n]["count"],
                )
            )
            for n in self.order
        )

    @property
    def needs_judge(self):
        return any(hasattr(adapter(n)[0], "judge_payload") for n in self.order)

    @property
    def needs_verification(self):
        return any(hasattr(adapter(name)[0], "verification") for name in self.order)

    def prepare(self, fetch=None, runtime=False, progress=None):
        fetch = fetch or Fetch()
        sources = {
            k: self.inventory["sources"][k]
            for k in ("active", "blacklist", *self.order)
        }
        rows = []
        with locked(secure(LOCAL / "prepare")):
            for name in self.order:
                step = import_module(f"general_rollout.benchmarks.{name}.prepare")
                info = self.inventory["public"][name]
                lock = adapter(name)[1]
                if progress:
                    progress(name)
                local = Fetch(fetch.source, fetch.offline, raw=RAW / name)
                ids = step.prepare(local, lock, info)
                if runtime and hasattr(step, "runtime"):
                    step.runtime(local, lock)
                if (
                    len(set(ids)) != len(ids)
                    or len(ids) != self.inventory["datasets"][name]["count"]
                ):
                    raise SetupError(f"{name} 数量或唯一性不符")
                for cid in ids:
                    Sample(name, cid, 1)
                    digest = sha(
                        json.dumps(
                            [sources[name], info, cid],
                            sort_keys=True,
                            ensure_ascii=False,
                            allow_nan=False,
                            separators=(",", ":"),
                        ).encode()
                    )
                    rows.append(
                        dict(dataset=name, id=cid, item=name, material_sha256=digest)
                    )
            index = dict(sources=sources, rows=rows)
            digest = sha(encoded(index))
            if (
                self.order == self.config["order"]
                and digest != self.config["index_sha256"]
            ):
                raise SetupError("完整题单与配方不一致")
            freeze(secure(POOLS / self.name) / (digest + ".json"), index)
            return index

    def schedule(self, index):
        groups = {n: [] for n in self.order}
        for row in index["rows"]:
            groups[row["dataset"]].append(row["id"])
        bindings = {}
        for n in self.order:
            if getattr(adapter(n)[0], "corpus", False):
                bindings[n] = dict(
                    corpus=dict(
                        path=f"{n}/questions.jsonl",
                        sha256=self.inventory["public"][n]["decrypted_sha256"],
                    )
                )
        schedule = dict(
            order=self.order,
            samples_per_case=1,
            ids=groups,
            bindings=bindings,
            units={n: dict(dataset=n, ids=v) for n, v in groups.items()},
        )

        if "sample_counts" in self.config:
            schedule["sample_counts"] = {
                n: v for n, v in self.config["sample_counts"].items() if n in self.order
            }
        return schedule

    def verify(self, cases, schedule):
        ordered = []
        materials = []
        for name in self.order:
            ids = schedule["ids"][name]
            if set(cases[name]) != set(ids):
                raise SetupError(f"{name} 材料不完整")
            group = [cases[name][cid] for cid in ids]
            if (
                sha(encoded(group))
                != self.inventory["datasets"][name]["materials_sha256"]
            ):
                raise SetupError(f"{name} 逐题输入或参考摘要与基准不一致")
            counts = sample_counts(schedule, name, len(ids))
            ordered.extend(
                vars(Sample(name, cid, i))
                for cid, n in zip(ids, counts, strict=True)
                for i in range(1, n + 1)
            )
            materials.extend(group)
        if self.order == self.config["order"]:
            if (
                sha(encoded(ordered)) != self.inventory["order_sha256"]
                or sha(encoded(materials)) != self.inventory["materials_sha256"]
            ):
                raise SetupError("题序或材料对照失败")
        return dict(
            count=len(ordered),
            order_sha256=sha(encoded(ordered)),
            materials_sha256=sha(encoded(materials)),
        )
