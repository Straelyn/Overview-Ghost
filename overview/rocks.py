"""What a Material Analyzer scan says about a rock, in short: for the Saints' site and the line shown before you send it."""
import re

PIECES_MAX = 30
# What a material is made of: the variant's property bands worth a line in chat (the game gives about 40)
FRACTIONS = {46, 51, 52, 53, 54, 55, 57, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 111, 112, 113}
BAND_LOW, BANDS_MAX = 0.03, 6
VARIANTS_MAX, TRAITS_MAX = 10, 17               # the most the site takes (its _scans.js); one more and it refuses the whole scan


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
    out, traits, shares = [], [], {}
    for n, e in sorted(mix.items(), key=lambda x: -x[1]["share"]):
        vs = sorted(e["variants"], key=lambda k: -e["variants"][k])
        out.append({"name": n, "share": round(e["share"], 4), "variants": vs[:VARIANTS_MAX]})
        for v in vs[:VARIANTS_MAX]:
            shares[v] = round(e["variants"][v], 4)
            b = [x for x in bands[v][1] if x.get("property_id") in FRACTIONS and (x.get("low") or 0) >= BAND_LOW]
            b.sort(key=lambda x: -(x["low"] + x["high"]))
            if b:
                traits.append({"variant": v, "bands": [[re.sub(r" fraction$", "", x["name"]), round(x["low"], 3),
                                                            round(min(1, x["high"]), 3)] for x in b[:BANDS_MAX]]})
    # the biggest first, in case there are more than the site takes. variant_shares stays here for now: the site refuses fields it doesn't know
    traits = sorted((x for x in traits if any(x["variant"] in m["variants"] for m in out[:8])), key=lambda x: -shares[x["variant"]])
    return {"name": name, "pieces": len(reads), "by": by or "", "system": system or "", "voxels": solid,
            "analyzed": round(min(1, sum((r.get("analyzed_share") or 0) * (r.get("solid") or 1) for r in reads)
                                  / sum(r.get("solid") or 1 for r in reads)), 4),
            "mix": out[:8], "traits": traits[:TRAITS_MAX], "variant_shares": shares}


def _split(m, s):
    """" (450 59%, 510 27%)" for a material with more than one variant, else ""."""
    vs = m["variants"] if len(m["variants"]) > 1 else []
    return " (" + ", ".join(f"{v.rsplit('-', 1)[-1]} {s['variant_shares'][v]*100:.0f}%" for v in vs[:3]) + ")" if vs else ""


def line(s):
    """The post in one line, shown before you confirm it."""
    return s["name"] + (f" ({s['pieces']} pieces)" if s["pieces"] > 1 else "") + ": " + \
        ", ".join(f"{m['name']} {m['share']*100:.0f}%" + _split(m, s) for m in s["mix"][:3]) + f", {s['analyzed']*100:.0f}% analyzed"
