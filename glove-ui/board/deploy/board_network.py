"""通过已验证的 SSH 会话在香橙派上执行，只调整直连网口。"""

import http.client
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from contextlib import closing


HOST = "192.168.50.2"
GATEWAY = "192.168.50.1"
BACKUP = Path.home() / ".local/share/glove-board/ethernet-before.json"


def run(*args, check=True, timeout=18):
    result = subprocess.run(args, text=True, capture_output=True, timeout=timeout,
                            env={**os.environ, "LC_ALL": "C"})
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or "Failed " + args[0])
    return result.stdout.strip()


def report(**items):
    print("LINK_RESULT " + json.dumps(items), flush=True)


def network():
    addresses = json.loads(run("ip", "-j", "-4", "address", "show"))
    found = [dev["ifname"] for dev in addresses if any(
        addr.get("local") == HOST and addr.get("prefixlen") == 24 for addr in dev["addr_info"])]
    if len(found) != 1:
        raise RuntimeError("Expected one direct interface with 192.168.50.2/24")
    return found[0]


def routes():
    return json.loads(run("ip", "-j", "-4", "route", "show", "default"))


def apply_profile(dev, uuid, values):
    args = [word for key, value in values.items() for word in ("ipv4." + key, value)]
    run("sudo", "-n", "nmcli", "connection", "modify", "uuid", uuid, *args)
    # 不断开直连网口，避免中断 SSH 和沟通板。
    run("sudo", "-n", "nmcli", "device", "reapply", dev)


def configure(dev, uuid, dns, restore):
    if restore:
        previous = json.loads(BACKUP.read_text())
        if previous["uuid"] != uuid or previous["device"] != dev:
            raise RuntimeError("Backup does not match this connection")
        apply_profile(dev, uuid, previous["settings"])
        report(restored=True)
        return
    if any(row.get("dev") != dev or row.get("gateway") != GATEWAY for row in routes()):
        raise RuntimeError("Another default route exists. No changes made.")
    def value(key):
        text = run("nmcli", "-g", "ipv4." + key, "connection", "show", "uuid", uuid)
        return "" if text == "--" else text
    if value("method") != "manual":
        raise RuntimeError("Expected a manually addressed NetworkManager profile")
    previous = {key: value(key) for key in ("never-default", "gateway", "dns")}
    if previous["gateway"] not in ("", GATEWAY):
        raise RuntimeError("Profile has another gateway. No changes made.")
    if not BACKUP.exists():
        with BACKUP.open("x") as out:
            json.dump({"uuid": uuid, "device": dev, "settings": previous}, out)
    elif json.loads(BACKUP.read_text())["uuid"] != uuid:
        raise RuntimeError("Existing backup belongs to another connection")
    settings = {"never-default": "no", "gateway": GATEWAY, "dns": ",".join(dns)}
    try:
        apply_profile(dev, uuid, settings)
        for _ in range(12):
            if any(row.get("dev") == dev and row.get("gateway") == GATEWAY for row in routes()):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Gateway missing after reapply")
    except Exception:
        apply_profile(dev, uuid, previous)
        raise
    report(gateway=GATEWAY, dns=dns, saved=True)


def check():
    resolved = False
    try:
        resolved = bool(run("getent", "ahostsv4", "api.deepseek.com", check=False, timeout=9))
    except subprocess.TimeoutExpired:
        pass
    report(resolver_ok=resolved, default_gateways=[row.get("gateway") for row in routes()])
    if not resolved:
        return False
    try:
        with closing(http.client.HTTPSConnection("api.deepseek.com", timeout=7)) as conn:
            conn.connect()
        report(tls="ok")
        return True
    except OSError as exc:
        report(tls=type(exc).__name__, reason=str(exc))
        return False


def main():
    os.umask(0o077)
    mode = sys.argv[1]
    dns = [str(ipaddress.IPv4Address(ip)) for ip in sys.argv[2:]]
    if mode not in ("enable", "restore") or (mode == "enable" and not dns):
        raise ValueError("Choose enable with DNS addresses, or restore")
    dev = network()
    uuid = run("nmcli", "-g", "GENERAL.CON-UUID", "device", "show", dev, check=False) if shutil.which("nmcli") else ""
    report(interface=dev, network_manager=bool(uuid and uuid != "--"),
           networkd=run("systemctl", "is-active", "systemd-networkd", check=False),
           resolv_conf=str(Path("/etc/resolv.conf").resolve()))
    if not uuid or uuid == "--":
        raise RuntimeError("No NetworkManager profile for the direct Ethernet interface")
    configure(dev, uuid, dns, mode == "restore")
    time.sleep(1)
    if mode == "enable" and not check():
        raise RuntimeError("Gateway configured but internet check failed")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        report(error=str(error))
        sys.exit(1)
