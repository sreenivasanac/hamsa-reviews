"""Phase 1D: Compute accuracy, macro-F1, genuine/noise FPR, per-class metrics, Pangram diagnostic, and cost extrapolation."""
from __future__ import annotations

import collections
import json
from pathlib import Path
from typing import Any

ROOT = Path("/Users/sreenivasanac/SoftwareProjects/hamsa-reviews")
PHASE1 = ROOT / "data" / "phase1"
RESULTS_DIR = PHASE1 / "results"

CLASSES = [
    "genuine_detailed", "genuine_brief", "ai_generated", "staff_solicited", "generic", "empty", "suspicious"
]
GENUINE = {"genuine_detailed", "genuine_brief"}


def score_arm(gold: list[dict[str, Any]], preds: dict[str, Any]) -> dict[str, Any]:
    rows = [(r, preds[r["id"]]) for r in gold if r["id"] in preds and preds[r["id"]].get("verdict")]
    if not rows:
        return {"n": 0}
    n = len(rows)
    exact = sum(1 for r, p in rows if p["verdict"] == r["gold_label"])

    # Per-class P/R/F1 and macro-F1 (over classes present in gold)
    per_class: dict[str, dict[str, Any]] = {}
    f1s: list[float] = []
    for c in CLASSES:
        tp = sum(1 for r, p in rows if r["gold_label"] == c and p["verdict"] == c)
        fp = sum(1 for r, p in rows if r["gold_label"] != c and p["verdict"] == c)
        fn = sum(1 for r, p in rows if r["gold_label"] == c and p["verdict"] != c)
        support = tp + fn
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        per_class[c] = {"support": support, "pred": tp + fp, "tp": tp, "prec": round(prec, 3), "rec": round(rec, 3), "f1": round(f1, 3)}
        if support > 0:
            f1s.append(f1)

    # Binary genuine vs non-genuine
    # FPR here = share of GOLD GENUINE wrongly dropped as non-genuine (critical consumer risk!)
    g_tp = sum(1 for r, p in rows if (r["gold_label"] in GENUINE) and (p["verdict"] in GENUINE))
    g_fn = sum(1 for r, p in rows if (r["gold_label"] in GENUINE) and (p["verdict"] not in GENUINE))
    g_fp = sum(1 for r, p in rows if (r["gold_label"] not in GENUINE) and (p["verdict"] in GENUINE))
    g_tn = sum(1 for r, p in rows if (r["gold_label"] not in GENUINE) and (p["verdict"] not in GENUINE))

    bin_acc = (g_tp + g_tn) / n
    noise_leak = g_fp / (g_fp + g_tn) if (g_fp + g_tn) else 0.0
    genuine_drop_rate = g_fn / (g_tp + g_fn) if (g_tp + g_fn) else 0.0
    g_prec = g_tp / (g_tp + g_fp) if (g_tp + g_fp) else 0.0
    g_rec = g_tp / (g_tp + g_fn) if (g_tp + g_fn) else 0.0

    # Formal / long genuine prose false-drop check
    formal_rows = [(r, p) for r, p in rows if r["gold_label"] == "genuine_detailed" and len((r.get("text") or "").split()) >= 60]
    formal_dropped = sum(1 for _, p in formal_rows if p["verdict"] not in GENUINE)
    four_star_gen = [(r, p) for r, p in rows if r["stars"] == 4 and r["gold_label"] in GENUINE]
    four_dropped = sum(1 for _, p in four_star_gen if p["verdict"] not in GENUINE)

    # Biggest confusions
    conf = collections.Counter((r["gold_label"], p["verdict"]) for r, p in rows if r["gold_label"] != p["verdict"])

    return {
        "n": n,
        "acc_7class": round(exact / n, 3),
        "macro_f1_present": round(sum(f1s) / len(f1s), 3) if f1s else 0.0,
        "binary_acc": round(bin_acc, 3),
        "genuine_precision": round(g_prec, 3),
        "genuine_recall": round(g_rec, 3),
        "genuine_false_drop_rate": round(genuine_drop_rate, 3),
        "noise_leak_rate": round(noise_leak, 3),
        "formal_long_genuine_dropped": f"{formal_dropped}/{len(formal_rows)}",
        "four_star_genuine_dropped": f"{four_dropped}/{len(four_star_gen)}",
        "per_class": per_class,
        "top_confusions": [{"gold": g, "pred": pr, "count": cnt} for (g, pr), cnt in conf.most_common(8)],
        "confusion_examples": [
            {"id": r["id"], "slug": r["slug"], "stars": r["stars"], "gold": r["gold_label"], "pred": p["verdict"], "text": (r.get("text") or "")[:120]}
            for r, p in rows if r["gold_label"] != p["verdict"]
        ][:15],
    }


def main() -> None:
    gold = json.loads((PHASE1 / "gold_eval.json").read_text())
    metrics: dict[str, Any] = {"gold_total": len(gold), "gold_dist": dict(collections.Counter(r["gold_label"] for r in gold)), "arms": {}}

    for arm_name in ("jev_raw", "jev_forensic", "gemini_text", "gemini_mm", "grok_judge", "jev_plus_pangram", "gemini_plus_pangram"):
        p = RESULTS_DIR / f"{arm_name}.json"
        if not p.exists():
            continue
        data = json.loads(p.read_text())
        sc = score_arm(gold, data.get("predictions") or {})
        sc["model"] = data.get("model")
        sc["cost_usd"] = data.get("cost_usd")
        sc["wall_seconds"] = data.get("wall_seconds")
        sc["cost_per_500_est_usd"] = round((data.get("cost_usd") or 0.0) * (500 / max(1, data.get("count") or 1)), 4)
        sc["wall_per_500_est_s"] = round((data.get("wall_seconds") or 0.0) * (500 / max(1, data.get("count") or 1)), 1)
        metrics["arms"][arm_name] = sc

    # Print summary table
    print(f"Gold eval set: n={len(gold)} dist={metrics['gold_dist']}\n")
    print(f"{'Arm':<20} {'N':>4} {'7-Acc':>6} {'M-F1':>6} {'BinAcc':>6} {'GenDrop':>7} {'NoiseLk':>7} {'Cost':>8} {'$/500':>8} {'Wall':>6}")
    print("-" * 90)
    for name, s in metrics["arms"].items():
        if not s.get("n"):
            continue
        print(
            f"{name:<20} {s['n']:>4} {s['acc_7class']*100:>5.1f}% {s['macro_f1_present']:>6.3f} "
            f"{s['binary_acc']*100:>5.1f}% {s['genuine_false_drop_rate']*100:>6.1f}% {s['noise_leak_rate']*100:>6.1f}% "
            f"${s.get('cost_usd',0):>7.4f} ${s.get('cost_per_500_est_usd',0):>7.4f} {s.get('wall_seconds',0):>5.1f}s"
        )

    # 31-photo subset comparison (all photo-bearing items, and live-image subset where images_sent > 0)
    jf_path = RESULTS_DIR / "jev_forensic.json"
    gt_path = RESULTS_DIR / "gemini_text.json"
    gm_path = RESULTS_DIR / "gemini_mm.json"
    if jf_path.exists() and gt_path.exists() and gm_path.exists():
        jf_preds = json.loads(jf_path.read_text()).get("predictions") or {}
        gt_preds = json.loads(gt_path.read_text()).get("predictions") or {}
        gm_preds = json.loads(gm_path.read_text()).get("predictions") or {}
        photo_gold = [r for r in gold if r.get("photos")]
        live_img_gold = [r for r in photo_gold if (gm_preds.get(r["id"]) or {}).get("images_sent", 0) > 0]

        def photo_stats(subset: list[dict[str, Any]]) -> dict[str, Any]:
            out_sub: dict[str, Any] = {}
            for lbl, pr in (("jev_forensic", jf_preds), ("gemini_text", gt_preds), ("gemini_mm", gm_preds)):
                sc = score_arm(subset, pr)
                five_star = [r for r in subset if r["stars"] == 5]
                five_kept = sum(1 for r in five_star if (pr.get(r["id"]) or {}).get("verdict") in GENUINE)
                five_gen = [r for r in five_star if r["gold_label"] in GENUINE]
                five_gen_kept = sum(1 for r in five_gen if (pr.get(r["id"]) or {}).get("verdict") in GENUINE)
                sc["five_star_kept"] = f"{five_kept}/{len(five_star)}"
                sc["five_star_genuine_kept"] = f"{five_gen_kept}/{len(five_gen)}"
                out_sub[lbl] = sc
            return out_sub

        pmv_by_gold: dict[str, list[float]] = collections.defaultdict(list)
        for r in live_img_gold:
            v = (gm_preds.get(r["id"]) or {}).get("photo_matches_visit")
            if isinstance(v, (int, float)):
                pmv_by_gold[r["gold_label"]].append(v)
        pmv_summary = {
            lbl: {"n": len(vals), "mean": round(sum(vals) / len(vals), 3), "min": round(min(vals), 3), "max": round(max(vals), 3)}
            for lbl, vals in sorted(pmv_by_gold.items())
        }

        metrics["photo_subset_compare"] = {
            "all_photo_items_n": len(photo_gold),
            "all_photo_items": photo_stats(photo_gold),
            "live_images_sent_n": len(live_img_gold),
            "live_images_sent": photo_stats(live_img_gold),
            "photo_matches_visit_by_gold": pmv_summary,
        }
        print(f"\nPhoto subset (all n={len(photo_gold)}, live images sent n={len(live_img_gold)}):")
        for tag, blk in (("all_photo_items", metrics["photo_subset_compare"]["all_photo_items"]), ("live_images_sent", metrics["photo_subset_compare"]["live_images_sent"])):
            print(f"  [{tag}]")
            for lbl, v in blk.items():
                if not v.get("n"):
                    continue
                print(
                    f"    {lbl:<14} n={v['n']:>2} 7-Acc={v['acc_7class']*100:>5.1f}% BinAcc={v['binary_acc']*100:>5.1f}% "
                    f"GenDrop={v['genuine_false_drop_rate']*100:>5.1f}% NoiseLk={v['noise_leak_rate']*100:>5.1f}% "
                    f"5★kept={v['five_star_kept']} (gen {v['five_star_genuine_kept']})"
                )
        print("  photo_matches_visit by gold label (live images only):", pmv_summary)

    # Subset comparison for Pangram+Jev / Pangram+Gemini vs baseline on exact same subset
    pg_path = RESULTS_DIR / "jev_plus_pangram.json"
    gp_path = RESULTS_DIR / "gemini_plus_pangram.json"
    if pg_path.exists() and jf_path.exists():
        pg_preds = json.loads(pg_path.read_text()).get("predictions") or {}
        jf_preds = json.loads(jf_path.read_text()).get("predictions") or {}
        sub_gold = [r for r in gold if r["id"] in pg_preds]
        pg_comp: dict[str, Any] = {
            "jev_forensic_on_subset": score_arm(sub_gold, jf_preds),
            "jev_plus_pangram_on_subset": score_arm(sub_gold, pg_preds),
        }
        if gp_path.exists() and gt_path.exists():
            gp_preds = json.loads(gp_path.read_text()).get("predictions") or {}
            gt_preds = json.loads(gt_path.read_text()).get("predictions") or {}
            pg_comp["gemini_text_on_subset"] = score_arm(sub_gold, gt_preds)
            pg_comp["gemini_plus_pangram_on_subset"] = score_arm(sub_gold, gp_preds)
        metrics["pangram_subset_compare"] = pg_comp
        print("\nPangram subset (same items):")
        for k, v in pg_comp.items():
            print(f"  {k}: 7-Acc={v['acc_7class']*100:.1f}% BinAcc={v['binary_acc']*100:.1f}% GenDrop={v['genuine_false_drop_rate']*100:.1f}% NoiseLk={v['noise_leak_rate']*100:.1f}%")

    (PHASE1 / "eval_metrics.json").write_text(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
