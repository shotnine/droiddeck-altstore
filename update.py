#!/usr/bin/env python3
"""Builds source.json, an AltStore / SideStore source, from the GitHub releases of DroidDeck for iOS.

Version numbers, iOS requirement and permissions are read from each IPA, because AltStore refuses an
app that differs from its listing. IPAs already listed with the same SHA-256 are not downloaded again."""
import hashlib, io, json, os, plistlib, re, sys, time, urllib.error, urllib.request, zipfile
from concurrent.futures import ThreadPoolExecutor

UPSTREAM = "Droid-Deck/DroidDeck-iOS"
BUNDLE_ID = "com.droiddeck.ios"
RAW = f"https://raw.githubusercontent.com/{UPSTREAM}/main"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "source.json")
# Every sideloading tool handles these itself; AltStore does not want them listed.
IGNORED_ENTITLEMENTS = {"get-task-allow", "application-identifier", "com.apple.developer.team-identifier"}

DESCRIPTION = """Runs your Steam library on an iPhone or iPad, without a jailbreak and without streaming. An early version: expect rough edges.

Before you install:
• iOS 26 or later, an A15 chip or newer, and about 2 GB of free space.
• Keep the app's extension if you are asked about it. It is what unlocks the app.
• Games need Apple's "Increased Memory Limit" right. The developers recommend iloader, which gives it. If the app says that games can't run, that right is missing.
• The app must be unlocked at every start: on iOS 27 with the free Clash Mi VPN app, on iOS 26 with StikDebug. The app guides you through it.
• It does not start inside LiveContainer.

Steam is downloaded from Valve at the first start. DroidDeck has no connection to Valve or Apple.

This listing is unofficial. The downloads are the developers' own files on GitHub: https://github.com/Droid-Deck/DroidDeck-iOS"""


def get(url, accept=None):
    headers = {"User-Agent": "droiddeck-altstore"}
    if accept:
        headers["Accept"] = accept
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            permanent = isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429
            if permanent or attempt == 3:
                raise
            time.sleep(2 ** attempt)


def releases():
    page = 1
    while True:
        batch = json.loads(get(f"https://api.github.com/repos/{UPSTREAM}/releases?per_page=100&page={page}",
                               "application/vnd.github+json"))
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def plain(markdown):
    """AltStore shows release notes as plain text."""
    t = (markdown or "").replace("\r\n", "\n")
    t = re.sub(r"\[How to install\]\([^)]*\)", "", t)
    t = re.sub(r"^```.*\n?", "", t, flags=re.M)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"^#+\s*", "", t, flags=re.M)
    t = re.sub(r"^[-*] ", "• ", t, flags=re.M)
    t = re.sub(r"[ \t]+$", "", t, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def entitlements(binary):
    """The entitlements in a Mach-O file's signature (blob magic 0xfade7171)."""
    found = set()
    for m in re.finditer(b"\xfa\xde\x71\x71", binary):
        size = int.from_bytes(binary[m.end():m.end() + 4], "big")
        try:
            found |= set(plistlib.loads(binary[m.end() + 4:m.start() + size]))
        except Exception:
            pass  # the same four bytes by chance, not a signature
    return found


def read_ipa(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    app, rights, privacy = None, set(), {}
    for name in sorted(z.namelist(), key=len):
        m = re.fullmatch(r"(Payload/[^/]+\.app/(?:(?:PlugIns|Extensions)/[^/]+\.appex/)?)Info\.plist", name)
        if not m:
            continue
        info = plistlib.loads(z.read(name))
        app = app or info  # the shortest path is the app itself
        for k, v in info.items():
            if k.startswith("NS") and k.endswith("UsageDescription"):
                privacy.setdefault(k, v)
        rights |= entitlements(z.read(m[1] + info["CFBundleExecutable"]))
    return {
        "bundle": app["CFBundleIdentifier"],
        "version": app["CFBundleShortVersionString"],
        "build": app["CFBundleVersion"],
        "min_os": app["MinimumOSVersion"],
        "permissions": {"entitlements": sorted(rights - IGNORED_ENTITLEMENTS), "privacy": privacy},
    }


def load_old():
    try:
        with open(OUT) as f:
            app = json.load(f)["apps"][0]
        return {v["sha256"]: v for v in app["versions"]}, app["appPermissions"]
    except FileNotFoundError:
        return {}, None


def main():
    known, permissions = load_old()
    found = []
    for r in releases():
        if r["draft"] or r["prerelease"] or not re.fullmatch(r"v\d+(\.\d+)*", r["tag_name"]):
            continue  # "windows-..." releases hold the Windows runtime, not the app
        ipa = next((a for a in r["assets"] if a["name"].endswith(".ipa") and a["state"] == "uploaded"), None)
        if ipa:  # a release exists for a moment before its IPA is uploaded
            found.append((r, ipa, (ipa.get("digest") or "").removeprefix("sha256:")))
    found.sort(key=lambda f: [int(n) for n in f[0]["tag_name"][1:].split(".")], reverse=True)
    if not found:
        sys.exit("No releases with an IPA found; source.json is left as it is.")

    def inspect(item):
        r, ipa, sha = item
        if sha in known:
            return None
        data = get(ipa["browser_download_url"])
        actual = hashlib.sha256(data).hexdigest()
        if sha and actual != sha:
            raise ValueError(f"{r['tag_name']}: the download does not match GitHub's SHA-256")
        return {**read_ipa(data), "sha256": actual, "size": len(data)}

    with ThreadPoolExecutor(6) as pool:
        inspected = list(pool.map(inspect, found))

    versions = []
    for i, ((r, ipa, sha), new) in enumerate(zip(found, inspected)):
        if new and new["bundle"] != BUNDLE_ID:
            sys.exit(f"{r['tag_name']}: unexpected bundle identifier {new['bundle']}")
        if new and i == 0:
            permissions = new["permissions"]
        old = known.get(sha, {})
        versions.append({
            "version": new["version"] if new else old["version"],
            "buildVersion": new["build"] if new else old["buildVersion"],
            "date": r["published_at"],
            "localizedDescription": plain(r["body"]) or r["name"],
            "downloadURL": ipa["browser_download_url"],
            "size": new["size"] if new else old["size"],
            "sha256": new["sha256"] if new else old["sha256"],
            "minOSVersion": new["min_os"] if new else old["minOSVersion"],
        })

    source = {
        "name": "DroidDeck (unofficial)",
        "identifier": "io.github.shotnine.droiddeck-altstore",
        "subtitle": "New DroidDeck for iOS releases",
        "description": "Follows the releases of DroidDeck for iOS on GitHub. Not run by the DroidDeck developers.",
        "iconURL": f"{RAW}/app/AppIcon60x60%403x.png",
        "website": f"https://github.com/{UPSTREAM}",
        "tintColor": "#1A9FFF",
        "featuredApps": [BUNDLE_ID],
        "apps": [{
            "name": "DroidDeck",
            "bundleIdentifier": BUNDLE_ID,
            "developerName": "Droid-Deck",
            "subtitle": "Your Steam library on iPhone",
            "localizedDescription": DESCRIPTION,
            "iconURL": f"{RAW}/app/AppIcon60x60%403x.png",
            "tintColor": "#1A9FFF",
            "category": "games",
            "screenshots": [{"imageURL": f"{RAW}/docs/{n}.webp", "width": 1398, "height": 645}
                            for n in ("mangohud", "performance", "profile", "steam-menu")],
            "appPermissions": permissions,
            "versions": versions,
        }],
        "news": [],
    }
    with open(OUT, "w") as f:
        json.dump(source, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"{len(versions)} versions, newest {versions[0]['version']}, {sum(map(bool, inspected))} IPAs read")


if __name__ == "__main__":
    main()
