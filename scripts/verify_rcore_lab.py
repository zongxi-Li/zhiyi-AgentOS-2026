"""Exercise the native desktop gateway. Writes are opt-in, scoped and restored."""
import argparse
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port-offset", default=0, type=int, choices=range(1001), metavar="N")
    parser.add_argument("--tune", action="store_true", help="temporarily change and restore both settings")
    args = parser.parse_args()
    base = f"http://127.0.0.1:{18080 + args.port_offset}/ai/chat/"
    headers = {"Origin": f"http://127.0.0.1:{15200 + args.port_offset}",
               "X-Zhiyi-Local-Request": "1", "Content-Type": "application/json"}

    def call(path, payload=None):
        body = None if payload is None else json.dumps(payload).encode()
        with urlopen(Request(base + path, body, headers), timeout=15) as response:
            return json.load(response)

    if call("guest-workspace")["status"] != "connected":
        raise RuntimeError("Guest hello failed")
    initial = call("guest-lab")
    identity = {k: initial[k] for k in ("boot_id", "domain_id", "generation")}
    print("Connected", identity, "PID", initial["pid"])
    for _ in range(3):
        sample = call("guest-lab")
        if any(sample[k] != v for k, v in identity.items()) or sample["ticks"] < initial["ticks"]:
            raise RuntimeError("Guest or CPU counter changed unexpectedly")
    if not args.tune:
        return

    def apply(key, value):
        result = call("guest-lab/tune", dict(identity, parameter=key, value=value))
        current = call("guest-lab")
        if any(current[k] != v for k, v in identity.items()) or result[key] != value or current[key] != value:
            raise RuntimeError("Guest readback mismatch")
        print(key, value, "verified")

    for key, value in (("weight", 2 if initial["weight"] != 2 else 1),
                       ("heartbeat_ms", 500 if initial["heartbeat_ms"] != 500 else 0)):
        try:
            apply(key, value)
        finally:
            apply(key, initial[key])
    for change, expected in (({"weight": 17}, 422), ({"heartbeat_ms": 9}, 422),
                             ({"weight": initial["weight"], "generation": initial["generation"] + 1}, 409)):
        key = next(iter(change))
        try:
            call("guest-lab/tune", dict(identity, parameter=key, value=change[key],
                                         generation=change.get("generation", identity["generation"])))
        except HTTPError as exc:
            if exc.code != expected:
                raise
        else:
            raise RuntimeError("Invalid write was accepted")
    print("Range and generation checks passed")


if __name__ == "__main__":
    main()
