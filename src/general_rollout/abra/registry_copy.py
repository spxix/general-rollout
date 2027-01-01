"""Same-instance ACR mounts, also executable in memory on the AgenticFS host."""

import base64
import hashlib
import json
import re
import sys
import urllib.parse as parse
import urllib.request as http
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError

MEDIA = (
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
)


class Strict(http.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check(ok):
    if not ok:
        raise ValueError("registry verification failed")


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


class Registry:
    def __init__(self, host, auth, src, dst):
        self.base = "https://" + host + "/v2/"
        self.opener = http.build_opener(http.ProxyHandler({}), Strict())
        self.headers = {}
        try:
            with self.send(""):
                raise ValueError("missing challenge")
        except HTTPError as e:
            challenge = e.headers.get("WWW-Authenticate", "")
            check(e.code == 401 and challenge.lower().startswith("bearer "))
            attrs = http.parse_keqv_list(http.parse_http_list(challenge[7:]))
        realm = parse.urlsplit(attrs["realm"])
        check(
            realm.scheme == "https"
            and realm.netloc == "dockerauth-vpc.cn-shanghai.aliyuncs.com"
            and not realm.query
            and not realm.fragment
        )
        scopes = ["repository:" + src + ":pull"]
        if src != dst:
            scopes.append("repository:" + dst + ":pull,push")
        query = parse.urlencode(
            dict(service=attrs["service"], scope=scopes), doseq=True
        )
        key = base64.b64encode(":".join(auth).encode()).decode()
        with self.open(
            attrs["realm"] + "?" + query, headers={"Authorization": "Basic " + key}
        ) as res:
            self.headers = {"Authorization": "Bearer " + json.load(res)["token"]}

    def open(self, url, method="GET", body=None, headers=None):
        request = http.Request(url, method=method, data=body, headers=headers or {})
        return self.opener.open(request, timeout=40)

    def send(self, path, method="GET", body=None, **headers):
        return self.open(self.base + path, method, body, self.headers | headers)

    def manifest(self, repo, ref, pin):
        with self.send(repo + "/manifests/" + ref, Accept=", ".join(MEDIA)) as r:
            raw = r.read(4 * 1024**2 + 1)
            check(
                r.code == 200
                and digest(raw) == pin == r.headers.get("Docker-Content-Digest")
            )
            return raw

    def config(self, repo, descriptor):
        path = repo + "/blobs/" + descriptor["digest"]
        try:
            response = self.send(path)
        except HTTPError as exc:
            # Object storage receives a signed URL only, never ACR headers.
            url = exc.headers.get("Location", "")
            parts = parse.urlsplit(url)
            check(
                exc.code in (302, 307)
                and parts.scheme == "https"
                and (parts.hostname or "").endswith(".aliyuncs.com")
                and not parts.username
            )
            response = self.open(url)
        with response:
            raw = response.read(4 * 1024**2 + 1)
            check(
                len(raw) == descriptor["size"] and digest(raw) == descriptor["digest"]
            )
            return json.loads(raw)

    def present(self, repo, pin, size):
        try:
            with self.send(repo + "/blobs/" + pin, "HEAD") as r:
                check(
                    r.code == 200
                    and int(r.headers["Content-Length"]) == size
                    and r.headers.get("Docker-Content-Digest", pin) == pin
                )
                return True
        except HTTPError as exc:
            if exc.code != 404:
                raise
            return False

    def copy(self, src, dst, pin, tag, commit=None):
        raw = self.manifest(src, pin, pin)
        data = json.loads(raw)
        # Some OCI publishers omit the optional top-level mediaType. ACR
        # expects the type of the original manifest when mounting by digest.
        oci = (
            data["config"].get("mediaType")
            == "application/vnd.oci.image.config.v1+json"
        )
        media = data.get("mediaType", MEDIA[1] if oci else MEDIA[0])
        check(data["schemaVersion"] == 2 and media in MEDIA)
        blobs = {}
        for d in [data["config"], *data["layers"]]:
            key, size = d["digest"], d["size"]
            check(
                re.fullmatch("sha256:[a-f0-9]{64}", key)
                and type(size) is int
                and size >= 0
            )
            check(blobs.setdefault(key, size) == size)
        cfg = self.config(src, data["config"])
        check(cfg["os"] == "linux" and cfg["architecture"] == "amd64")
        if commit:
            check(
                cfg["config"]["Labels"]["org.opencontainers.image.revision"] == commit
            )

        def attach(key):
            if self.present(dst, key, blobs[key]):
                return False
            check(src != dst)
            query = parse.urlencode({"from": src, "mount": key})
            with self.send(dst + "/blobs/uploads/?" + query, "POST", b"") as r:
                check(r.code == 201 and r.headers.get("Docker-Content-Digest") == key)
            check(self.present(dst, key, blobs[key]))
            return True

        with ThreadPoolExecutor(4) as pool:
            mounted = sum(pool.map(attach, blobs))
        if src != dst:
            check(tag == "sha-" + pin[7:31])
            with self.send(
                dst + "/manifests/" + tag, "PUT", raw, **{"Content-Type": media}
            ) as r:
                check(r.code == 201 and r.headers.get("Docker-Content-Digest") == pin)
            check(self.manifest(dst, tag, pin) == raw == self.manifest(dst, pin, pin))
        return dict(
            digest=pin,
            mounted=mounted,
            existing=len(blobs) - mounted,
            bytes=sum(blobs.values()),
            layer_transfer_bytes=0,
        )


def execute(args):
    try:
        client = Registry(args["registry"], args["auth"], args["src"], args["dst"])
        return client.copy(
            args["src"], args["dst"], args["digest"], args["tag"], args.get("commit")
        )
    except Exception as exc:
        return dict(error=type(exc).__name__, status=getattr(exc, "code", None))


if __name__ == "__main__":
    print(json.dumps(execute(json.load(sys.stdin))))
