"""Posting a Material Analyzer scan to the tribe's Discord, through the same Cloudflare Worker as the enemy list.

The overview sends the numbers, the Worker writes the message. Nothing is sent without a press, and never a position.
"""
import json, os, re, urllib.error, urllib.parse, urllib.request
from places import _NoRedirect

PIECES_MAX = 30
# What a material is made of: the variant's property bands worth a line in chat (the game gives about 40)
FRACTIONS = {46, 54, 55, 57, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 111, 112, 113}
BAND_LOW, BANDS_MAX, MAIN_SHARE = 0.03, 4, 0.05


def analyzed(r):
    return not r.get("code") and not r.get("lost") and bool(r.get("materials"))


def _weight(r):
    """Solid voxels analyzed so far."""
    return (r.get("solid") or 0) * (r.get("analyzed_share") or 0) or sum(m.get("voxels") or 0 for m in r["materials"]) or 1


def summary(name, reads, by, system):
    """One post from get_rock_analysis replies: a whole rock, or the pieces of a Shocked one put together."""
    total = sum(_weight(r) for r in reads)
    solid = sum(r.get("solid") or 0 for r in reads)
    mix, bands = {}, {}
    for r in reads:
        w = _weight(r) / total
        for m in r["materials"]:
            e = mix.setdefault(m.get("type_name") or m.get("material") or "Unknown", {"share": 0.0, "variants": {}})
            s = (m.get("share") or 0) * w
            e["share"] += s
            v = m.get("variant") or {}
            vid = v.get("variant_id")
            if not vid:
                continue
            e["variants"][vid] = e["variants"].get(vid, 0) + s
            if vid not in bands or (r.get("snr") or 0) > bands[vid][0]:       # the clearest reading has the tightest bands
                bands[vid] = (r.get("snr") or 0, v.get("bands") or [])
    out, traits = [], []
    for n, e in sorted(mix.items(), key=lambda x: -x[1]["share"]):
        vs = sorted(e["variants"], key=lambda k: -e["variants"][k])
        out.append({"name": n, "share": round(e["share"], 4), "variants": vs[:3]})
        if vs and e["share"] >= MAIN_SHARE:
            b = [x for x in bands[vs[0]][1] if x.get("property_id") in FRACTIONS and (x.get("low") or 0) >= BAND_LOW]
            b.sort(key=lambda x: -(x["low"] + x["high"]))
            if b:
                traits.append({"variant": vs[0], "bands": [[re.sub(r" fraction$", "", x["name"]), round(x["low"], 3),
                                                            round(min(1, x["high"]), 3)] for x in b[:BANDS_MAX]]})
    return {"name": name, "pieces": len(reads), "by": by or "", "system": system or "", "voxels": solid,
            "analyzed": round(min(1, sum((r.get("analyzed_share") or 0) * (r.get("solid") or 1) for r in reads)
                                  / sum(r.get("solid") or 1 for r in reads)), 4),
            "mix": out[:8], "traits": traits[:4]}


def line(s):
    """The post in one line, shown before you confirm it."""
    return s["name"] + (f" ({s['pieces']} pieces)" if s["pieces"] > 1 else "") + ": " + \
        ", ".join(f"{m['name']} {m['share']*100:.0f}%" for m in s["mix"][:3]) + f", {s['analyzed']*100:.0f}% analyzed"


class Poster:
    def __init__(self, path):
        self.path, self.url, self.key, self.system = path, "", "", True
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.url, self.key, self.system = str(d.get("url") or ""), str(d.get("key") or ""), d.get("system") is not False
        except Exception:
            pass

    def _save(self, url, key, system):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"url": url, "key": key, "system": system}, f)
        self.url, self.key, self.system = url, key, system

    def show_system(self, on):
        self._save(self.url, self.key, bool(on))

    def set(self, url, key):
        """The Worker's address (any page of it) and the posting key. An empty address turns posting off."""
        url, key = str(url or "").strip(), str(key or "").strip()
        if not url:
            self._save("", "", self.system)
            return {"note": "rock posting is off"}
        u = urllib.parse.urlsplit(url)
        if not u.hostname or not (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"))):
            return {"code": "bad_url", "message": "the address must start with https://"}
        url = f"{u.scheme}://{u.netloc}/rocks"
        if not key and url != self.url:                 # never send a saved key to a new address
            return {"code": "no_key", "message": "type the rock key too"}
        key = key or self.key
        if not re.fullmatch(r"[\x21-\x7e]{16,200}", key):
            return {"code": "bad_key", "message": "the key is 16 characters or more, without spaces or special letters"}
        self._save(url, key, self.system)
        return {"note": "saved: rock scans can be posted"}

    def info(self):
        return {"url": self.url, "has_key": bool(self.key), "system": self.system}

    def post(self, s):
        """Returns "" once the bot posted it, or why not."""
        req = urllib.request.Request(self.url, json.dumps(s).encode("utf-8"), method="POST", headers={
            "User-Agent": "OverviewGhost", "Content-Type": "application/json", "Authorization": "Bearer " + self.key})
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=15) as r:
                d = json.loads(r.read(4096) or b"{}")
                return "" if d.get("ok") else "the bot gave no answer"
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return "wrong key: ask for the current one"
            if e.code in (404, 405):
                return "the bot at that address can't post rocks yet (deploy the new version)"
            try:
                return str(json.loads(e.read(4096))["error"])[:300]
            except Exception:
                return f"the address answered {e.code}"
        except Exception as e:
            return f"could not reach the bot: {getattr(e, 'reason', None) or e}"
