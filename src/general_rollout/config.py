"""One private YAML per workspace. Only explicit public fields enter run records."""

import os
import re
import stat

import yaml

from .paths import CONFIG, EXAMPLE, PRIVATE, WORK, SetupError, secure


class Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    def construct_mapping(self, node, deep=False):
        value = super().construct_mapping(node, deep)
        if len(value) != len(node.value) or not all(type(k) is str for k in value):
            raise SetupError(".private/config.yaml 的键必须是字符串，同一层不能重名")
        return value


# A native thinkingLevelMap may use the literal keys "on" and "off".
Loader.yaml_implicit_resolvers = {
    k: [
        (tag, regex)
        for tag, regex in rules
        if tag not in {"tag:yaml.org,2002:bool", "tag:yaml.org,2002:timestamp"}
    ]
    for k, rules in Loader.yaml_implicit_resolvers.items()
}
Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$", re.I), list("tTfF")
)


def private_text(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
        ):
            raise SetupError("私有文件必须由当前用户持有，权限为 0600，不可使用链接")
        return stream.read()


def load():
    try:
        cfg = yaml.load(private_text(CONFIG), Loader=Loader)
    except FileNotFoundError:
        raise SetupError(
            "缺少 .private/config.yaml，请先执行 uv run rollout init 并填写配置"
        ) from None
    except (OSError, UnicodeError):
        raise SetupError(
            "无法安全读取 .private/config.yaml，请检查路径和权限"
        ) from None
    except (ValueError, yaml.YAMLError, RecursionError):
        # YAML parser errors include source lines, which may contain credentials.
        raise SetupError(".private/config.yaml 格式错误，请检查缩进和引号") from None
    sections = {"data"}
    if (
        not isinstance(cfg, dict)
        or not sections
        <= cfg.keys()
        <= sections | {"providers", "registry", "agenticfs"}
        or not all(isinstance(v, dict) for v in cfg.values())
    ):
        raise SetupError(
            ".private/config.yaml 配置区不完整或有未知项，请对照 config.example.yaml"
        )
    return cfg


def create():
    """Only the exclusive creation path can write a user configuration."""
    WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
    secure(PRIVATE)
    try:
        fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(EXAMPLE.read_bytes())
    return True


def required(section, key):
    value = section.get(key)
    if (
        not isinstance(value, str)
        or not value.strip()
        or any(c in value for c in "\r\n\0")
    ):
        raise SetupError("请在 .private/config.yaml 中填写 " + key + " 字符串")
    return value


def agenticfs():
    section = load().get("agenticfs", {})
    fields = ("host", "user", "password")
    if set(section) != set(fields):
        raise SetupError("agenticfs 只需填写 host、user、password")
    return {k: required(section, k) for k in fields}


def registered(cfg):
    """Index native IDs within each provider. Keep configuration fields intact."""
    result = {}
    if "providers" not in cfg:
        raise SetupError("请在 .private/config.yaml 中登记 providers")
    for name, spec in cfg["providers"].items():
        if not name.strip() or not isinstance(spec, dict):
            raise SetupError("请检查 .private/config.yaml 的 providers 配置")
        models = spec.get("models")
        if not isinstance(models, list) or not models:
            raise SetupError("每个 provider 的 models 必须是非空数组")
        result[name] = {}
        for model in models:
            if not isinstance(model, dict):
                raise SetupError("models 数组须包含带原始 id 的模型对象")
            mid = required(model, "id")
            if mid in result[name]:
                raise SetupError("同一 provider 内的模型 ID 不唯一，请删除重复登记")
            result[name][mid] = model
    if not result:
        raise SetupError("providers 尚未登记模型")
    return result


def select(models, provider, model_id):
    if provider not in models:
        raise SetupError("--provider 未登记，请用 uv run rollout models 查看服务和模型")
    if model_id not in models[provider]:
        raise SetupError(
            "--model 未登记在指定的 provider 下，请用 uv run rollout models 核对"
        )
    return models[provider][model_id]
