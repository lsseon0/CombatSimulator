"""마영전 KR 90~115 공식 데이터 DB 적재(SQLite·표준 라이브러리).

- 연결마다 foreign_keys를 켠다. 한 판(revision)은 한 트랜잭션으로 적재하고, 어느 행이든 실패하면 판 전체를 취소한다.
- 같은 시드(내용 해시 동일)를 다시 넣으면 새 판을 만들지 않는다(중복 0). 새 시드는 새 판이 되고 이전 판은 superseded로 보존한다.
- 시드는 data/heroes_kr/seeds/*.json(정형 추출본에서 결정적으로 생성). 팀 편집·실험 값은 공식 시드를 바꾸지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEEDS = ROOT / "data" / "heroes_kr" / "seeds"
SCHEMA = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = "46.2"
REFERENCE_DATE = "2026-12-20"
SEED_FILES = ("sources", "items", "accessory_costs", "accessory_fail_bonus", "enhance_rates", "gear_enhance_costs",
              "gear_fail_bonus", "enchant_restore_ap", "prob_tables", "prob_lines", "mining_outcomes", "shops",
              "medal_seals", "seal_dismantle", "mission_rewards", "mission_resets", "weekly_raid", "core_boost",
              "tower_rewards", "hero_road", "leap_rewards", "squad", "expedition", "level_stats", "ein_titles",
              "goddess_grace", "loot", "craft_changes", "profession_grades", "supply_gear", "level_states",
              "level_transitions", "structured_tables", "limits", "claim_rules", "verification_backlog")


class LoadError(Exception):
    pass


def connect(path=":memory:"):
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def install(conn):
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.execute("INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    conn.commit()


def read_seeds(seeds_dir=SEEDS):
    seeds = {}
    for name in SEED_FILES:
        p = Path(seeds_dir) / f"{name}.json"
        if not p.exists():
            raise LoadError(f"시드 파일이 없습니다: {name}.json")
        seeds[name] = json.loads(p.read_text(encoding="utf-8"))
    return seeds


def seed_sha(seeds):
    return hashlib.sha256(json.dumps(seeds, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _k(*parts):
    return ":".join(str(p) for p in parts)


def load_revision(conn, seeds=None, label="KR 90~115", seeds_dir=SEEDS, now=None):
    """시드 한 벌을 한 판으로 적재. 반환 {rev_id, created(bool)}. 실패하면 LoadError(아무것도 남기지 않음)."""
    seeds = seeds if seeds is not None else read_seeds(seeds_dir)
    from growthsim.heroes_kr import validate
    errs = validate.check_all(seeds)
    if errs:
        raise LoadError(f"시드 검사 실패 {len(errs)}건: {errs[:3]}")
    sha = seed_sha(seeds)
    row = conn.execute("SELECT rev_id FROM data_revisions WHERE seed_sha256 = ?", (sha,)).fetchone()
    if row:
        return {"rev_id": row[0], "created": False}
    now = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        conn.execute("BEGIN")
        rid = (conn.execute("SELECT COALESCE(MAX(rev_id), 0) + 1 FROM data_revisions").fetchone()[0])
        conn.execute("INSERT INTO data_revisions(rev_id, label, reference_date, seed_sha256, loaded_at, status) "
                     "VALUES (?,?,?,?,?, 'active')", (rid, label, REFERENCE_DATE, sha, now))
        _load(conn, rid, seeds)
        conn.execute("UPDATE data_revisions SET status = 'superseded' WHERE rev_id <> ?", (rid,))
        bad = conn.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise LoadError(f"참조 무결성 위반 {len(bad)}건: {bad[:3]}")
        conn.execute("COMMIT")
        return {"rev_id": rid, "created": True}
    except Exception as e:
        conn.execute("ROLLBACK")
        if isinstance(e, LoadError):
            raise
        raise LoadError(f"판 적재 실패(전부 취소): {e}") from e


def _ins(conn, table, row):
    cols = list(row)
    conn.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                 [row[c] for c in cols])


def _evi(conn, rid, table, key, field, e, status):
    """근거 한 칸: (문서, 표, 행, 열). 각주 근거는 표 없이 단락 번호를 행에 둔다."""
    if not e:
        return
    row = e.get("row") if e.get("row") is not None else e.get("para")
    conn.execute("INSERT OR IGNORE INTO field_evidence VALUES (?,?,?,?,?,?,?,?,?)",
                 (rid, table, key, field, e["doc"], e.get("table"), row, e.get("col"), status))


def _guarantee_fails(text):
    import re
    m = re.search(r"(\d+)\s*회", text or "")
    return int(m.group(1)) if m else None


def _load(conn, rid, S):
    for s in S["sources"]:
        _ins(conn, "sources", {"rev_id": rid, "source_id": s["source_id"], "url": s["url"], "title": s["title"],
                               "source_type": s["source_type"], "basis_date": s["basis_date"] or None,
                               "revision_dates": s["revision_dates"] or None,
                               "response_sha256": s["response_sha256"], "fetched_at": s["fetched_at"],
                               "status": s["status"]})
    names = {}
    for it in S["items"]:
        _ins(conn, "master_items", {"rev_id": rid, "item_id": it["item_id"], "name": it["name"], "kind": it["kind"],
                                    "bound": it.get("bound"), "id_shareable": int(bool(it.get("id_shareable"))),
                                    "gift": int(bool(it.get("gift"))), "period_days": it.get("period_days")})
        names[it["name"]] = it["item_id"]

    def iid(name):
        if name not in names:
            raise LoadError(f"품목 사전에 없는 이름: {name}")
        return names[name]

    _curves(conn, rid, S)
    _costs(conn, rid, S)
    _probs(conn, rid, S)
    _shops(conn, rid, S, iid)
    _rewards(conn, rid, S, iid)
    _contents(conn, rid, S)
    _effects(conn, rid, S)
    _recipes(conn, rid, S)
    _structured(conn, rid, S)
    _seed_facts(conn, rid, S)
    for lim in S["limits"]:
        _ins(conn, "limit_rules", {"rev_id": rid, **{k: lim.get(k) for k in (
            "limit_id", "subject", "kind", "qty", "period", "reset", "share_scope", "overflow", "source_id")}})
        _evi(conn, rid, "limit_rules", lim["limit_id"], "qty", lim["evidence"], lim["status"])
    for c in S["claim_rules"]:
        _ins(conn, "claim_rules", {"rev_id": rid, **{k: c.get(k) for k in (
            "claim_id", "subject", "offered", "choose", "reset", "claim_after_reset", "expire_unclaimed",
            "share_group", "starts", "ends")}, "source_ids": ",".join(e["doc"] for e in c["evidence"])})
        for e in c["evidence"]:
            _evi(conn, rid, "claim_rules", c["claim_id"], "rule", e, "OFFICIAL")
    for s in S["level_states"]:
        _ins(conn, "master_levels", {"rev_id": rid, "level": s["level"], "exp_to_next": None, "cumulative_xp": None,
                                     "scope": "character", "status": "UNVERIFIED" if s["level"] < 115 else "WINDOW_END"})
    for b in S["level_stats"]:
        _ins(conn, "level_stat_bonuses", {"rev_id": rid, "level_min": b["level_min"], "level_max": b["level_max"],
                                          "attack_and_magic": b["attack_and_magic"], "critical": b["critical"],
                                          "balance": b["balance"], "source_id": b["evidence"]["doc"]})
    for b in S["verification_backlog"]:
        _ins(conn, "verification_backlog", {"rev_id": rid, **{k: b.get(k) for k in (
            "backlog_id", "domain", "subject", "field", "status", "reason", "blocks", "next_step")}})


def _curves(conn, rid, S):
    for i, r in enumerate(S["enhance_rates"]):
        cid = _k(r["family"], r["band"], r["stage_from"], r["status"], i)
        _ins(conn, "master_enhance_curves", {"rev_id": rid, "curve_id": cid, "family": r["family"], "band": r["band"],
                                             "equipment_level": r["equip_level"], "stage_from": r["stage_from"],
                                             "stage_to": r["stage_to"], "success_rate_pct": r["rate_pct"],
                                             "status": r["status"], "source_id": r["evidence"]["doc"]})
        _evi(conn, rid, "master_enhance_curves", cid, "success_rate_pct", r["evidence"], r["status"])
    for r in S["accessory_fail_bonus"]:
        _ins(conn, "bonus_curves", {"rev_id": rid, "family": "accessory", "kind": "rate_bonus_pct",
                                    "stage_to_min": r["stage_to_from"], "stage_to_max": r["stage_to_to"],
                                    "consecutive_fails": r["consecutive_fails"], "bonus_pct": r["bonus_pct"],
                                    "guaranteed": int(bool(r["guaranteed"])), "status": r["status"],
                                    "source_id": r["evidence"]["doc"]})
    for r in S["gear_fail_bonus"]:
        fails = r["consecutive_fails"] if r["consecutive_fails"] is not None else _guarantee_fails(r.get("value"))
        if fails is None:
            raise LoadError(f"G66 보너스 행 해석 실패: {r}")
        _ins(conn, "bonus_curves", {"rev_id": rid, "family": "weapon_armor", "kind": r["kind"],
                                    "stage_to_min": r["stage_to"], "stage_to_max": r["stage_to"],
                                    "consecutive_fails": fails, "bonus_pct": r["pct"],
                                    "guaranteed": int(r["kind"] == "guarantee"), "status": r["status"],
                                    "source_id": r["evidence"]["doc"]})


def _costs(conn, rid, S):
    acts = set()

    def act(aid, **kw):
        if aid not in acts:
            acts.add(aid)
            _ins(conn, "growth_actions", {"rev_id": rid, "action_id": aid, **kw})

    def cost(aid, r, item_id):
        _ins(conn, "cost_lines", {"rev_id": rid, "action_id": aid, "item_id": item_id, "qty": r["qty"],
                                  "status": r["status"], "source_id": r["evidence"]["doc"],
                                  "doc_table": r["evidence"].get("table"), "doc_row": r["evidence"].get("row"),
                                  "doc_col": r["evidence"].get("col")})
        _evi(conn, rid, "cost_lines", _k(aid, item_id), "qty", r["evidence"], r["status"])

    for r in S["accessory_costs"]:
        aid = _k("acc", r["equip_level"], r["stage_from"])
        act(aid, kind="accessory_enhance", family="accessory", band=f"{r['equip_level']}레벨",
            equipment_level=r["equip_level"], stage_from=r["stage_from"], stage_to=r["stage_to"],
            fail_result="단계 유지", curve_id=None, in_window=int(bool(r["in_window"])))
        if r["status"] == "OFFICIAL":       # '-' 칸(EXPLICIT_NONE)은 비용 줄을 만들지 않는다(0과 구분, 근거는 남김)
            cost(aid, r, r["cost_item_id"])
        else:
            _evi(conn, rid, "cost_lines", _k(aid, r["cost_item_id"]), "qty", r["evidence"], r["status"])
    for r in S["gear_enhance_costs"]:
        aid = _k("gear", r["family"], r["equip_level_min"], r["stage_from"])
        act(aid, kind="gear_enhance", family=r["family"], band=r["band"], equipment_level=r["equip_level_min"],
            stage_from=r["stage_from"], stage_to=r["stage_to"], fail_result=r["fail_result"], curve_id=None,
            in_window=int(bool(r["in_window"])))
        cost(aid, r, r["cost_item_id"])
    for r in S["enchant_restore_ap"]:
        aid = _k("restore", r["equip_level"], r["enhance_stage"])
        act(aid, kind="enchant_restore", family=None, band=f"{r['equip_level']}레벨", equipment_level=r["equip_level"],
            stage_from=r["enhance_stage"], stage_to=r["enhance_stage"], fail_result=None, curve_id=None,
            in_window=int(90 <= r["equip_level"] <= 115))
        if r["status"] == "OFFICIAL":
            cost(aid, r, r["cost_item_id"])


def _probs(conn, rid, S):
    for t in S["prob_tables"]:
        _ins(conn, "prob_tables", {"rev_id": rid, "source_id": t["doc"], "table_no": t["table"], "title": t["title"],
                                   "tr_count": t["tr_count"], "header_rows": t["header_rows"],
                                   "logical_rows": t["logical_rows"], "fragment_sha256": t["fragment_sha256"],
                                   "scope": t["scope"], "scope_reason": t["scope_reason"]})
    for l in S["prob_lines"]:
        _ins(conn, "prob_lines", {"rev_id": rid, "source_id": l["doc"], "table_no": l["table"], "row_no": l["row"],
                                  "col_no": l["col"], "kind": l["kind"], "class": l["class"],
                                  "keys_json": json.dumps(l["keys"], ensure_ascii=False, sort_keys=True),
                                  "condition": l.get("condition"), "pct": l.get("pct")})
    mo = S["mining_outcomes"]
    if mo:
        e0 = mo[0]["evidence"]
        _ins(conn, "outcome_rules", {"rev_id": rid, "outcome_id": "mining:PR23", "subject": "채광 1회 결과",
                                     "draw_mode": "random_exclusive", "source_id": e0["doc"], "doc_table": e0["table"]})
        names = dict(conn.execute("SELECT name, item_id FROM master_items WHERE rev_id=?", (rid,)).fetchall())
        for i, r in enumerate(mo):
            for nm, q in (("뉴에라의 광석", r["new_era_ore"]), ("여명의 광석", r["dawn_ore"])):
                if nm not in names:
                    raise LoadError(f"채광 결과 품목 없음: {nm}")
                _ins(conn, "outcome_lines", {"rev_id": rid, "outcome_id": "mining:PR23", "line_no": i, "pct": r["pct"],
                                             "item_id": names[nm], "qty": q, "doc_row": r["evidence"]["row"]})


def _shops(conn, rid, S, iid):
    for s in S["shops"]:
        e = s["evidence"]
        sid = _k(e["doc"], e.get("table") or "note", e.get("row"), s["item_id"])
        _ins(conn, "master_seals_shops", {"rev_id": rid, "shop_line_id": sid, "shop": s["shop"], "item_id": s["item_id"],
                                          "qty_per_purchase": s["qty_per_purchase"], "price_item_id": s["price_item_id"],
                                          "price": s["price"], "limit_qty": s.get("limit"),
                                          "limit_period": s.get("limit_period"), "limit_owner": s.get("limit_owner"),
                                          "limit_kind": s["limit_kind"], "qty_inferred": int(bool(s["qty_inferred"])),
                                          "limit_raw": s.get("limit_raw"), "result_share": s.get("result_share"),
                                          "source_id": e["doc"], "doc_table": e.get("table"),
                                          "doc_row": e.get("row") if e.get("table") else e.get("para")})
        _evi(conn, rid, "master_seals_shops", sid, "price", e, s["status"])
    for i, s in enumerate(S["seal_dismantle"]):
        e = s["evidence"]
        _ins(conn, "conversions", {"rev_id": rid, "conversion_id": _k("dismantle", e["row"]), "kind": "dismantle_to_seal",
                                   "input_item_id": s["input_item_id"], "input_qty": 1,
                                   "output_item_id": iid(s["output_item"]), "output_qty": s["qty"],
                                   "source_id": e["doc"], "doc_table": e["table"], "doc_row": e["row"]})
    for m in S["medal_seals"]:
        e = m["evidence"]
        _ins(conn, "conversions", {"rev_id": rid, "conversion_id": _k("medal", m["medal"]), "kind": "medal_to_seal",
                                   "input_item_id": m["medal_item_id"], "input_qty": 1,
                                   "output_item_id": m["seal_item_id"], "output_qty": m["qty"],
                                   "source_id": e["doc"], "doc_table": e["table"], "doc_row": e["row"]})


def _rewards(conn, rid, S, iid):
    def rule(rule_id, kind, subject, period, mode, e, n=None):
        _ins(conn, "reward_rules", {"rev_id": rid, "rule_id": rule_id, "kind": kind, "subject": subject,
                                    "period": period, "draw_mode": mode, "choose_n": n, "source_id": e["doc"],
                                    "doc_table": e.get("table"), "doc_row": e.get("row")})

    def line(rule_id, no, item_id, status, **kw):
        _ins(conn, "reward_lines", {"rev_id": rid, "rule_id": rule_id, "line_no": no, "item_id": item_id,
                                    "qty": kw.get("qty"), "qty_alt": kw.get("qty_alt"), "qty_min": kw.get("qty_min"),
                                    "qty_max": kw.get("qty_max"), "prob_pct": kw.get("prob"),
                                    "boost_doubles_prob": int(bool(kw.get("boost"))),
                                    "boost_only": int(bool(kw.get("boost_only"))), "status": status})

    for per in ("daily", "weekly", "monthly"):
        rows = [m for m in S["mission_rewards"] if m["period"] == per]
        if not rows:
            continue
        rid_ = f"mission:{per}"
        rule(rid_, "period_mission", f"기간 미션 {per}", per, "list_unassigned", rows[0]["evidence"])
        for i, m in enumerate(rows):
            line(rid_, i, m["item_id"], m["status"], qty=m["qty"], qty_alt=m["qty_alt"])
    for i, w in enumerate(S["weekly_raid"]):
        rid_ = f"weekly_raid:{i + 1}"
        rule(rid_, "weekly_raid_choice", w["mission"], "weekly", "fixed_bundle", w["evidence"])
        line(rid_, 0, w["reward_item_id"], "OFFICIAL", qty=w["qty"])
    for t in S["tower_rewards"]:
        rid_ = f"tower:{t['floor']}"
        rule(rid_, "tower_floor", f"미혹의 탑 {t['mode_required']} {t['floor']}층", "season", "fixed_bundle", t["evidence"])
        line(rid_, 0, t["reward_item_id"], "OFFICIAL", qty=t["qty"])
        if t["components"]:
            mode = {"choose_1": "choose_n", "random_1": "random_exclusive"}[t["open_mode"]]
            rule(f"{rid_}:open", "box_open", t["reward"], None, mode, t["evidence"], 1)
            for j, c in enumerate(t["components"]):
                fixed = c.get("qty_min") == c.get("qty_max")
                line(f"{rid_}:open", j, c["item_id"], "OFFICIAL" if mode == "choose_n" else "PROB_UNVERIFIED",
                     qty_min=c.get("qty_min"), qty_max=c.get("qty_max"), qty=c.get("qty_min") if fixed else None)
    groups = {}
    for l in S["leap_rewards"]:
        groups.setdefault((l["category"], l["step"], l["mission"]), []).append(l)
    for i, ((cat, step, mis), ls) in enumerate(groups.items()):
        rid_ = f"leap:{i + 1:03d}"
        rule(rid_, "leap_bundle" if ls[0]["bundle_reward"] else "leap_mission", f"[{cat}] {step} · {mis}", "event",
             "fixed_bundle", ls[0]["evidence"])
        for j, l in enumerate(ls):
            line(rid_, j, l["item_id"], l["status"], qty=l["qty"])
    for i, l in enumerate(S["loot"]):
        rid_ = f"loot:{i + 1:04d}"
        rule(rid_, "battle_loot", f"{l['battle']} · {l['category']}", None, "obtainable_only", l["evidence"])
        line(rid_, 0, l["item_id"], "QTY_PROB_UNVERIFIED", boost=l["boost_doubles_prob"], boost_only=l["boost_only"])
    hr = [h for h in S["hero_road"] if h["table"] == "season3_completion"]
    if hr:
        rule("hero_road:s3", "hero_road_completion", f"영웅의 길 시즌3 완료({hr[0]['completion_level']}레벨)", None,
             "fixed_bundle", hr[0]["evidence"])
        for j, h in enumerate(hr):
            line("hero_road:s3", j, h["item_id"], "OFFICIAL", qty=h["qty"])
    for i, b in enumerate(S["squad"]["boxes"]):
        rid_ = f"squad_box:{i + 1}"
        rule(rid_, "box_open", b["box"], None, "list_unassigned", b["evidence"])
        for j, c in enumerate(b["contents"]):
            line(rid_, j, c["item_id"], "DRAW_UNVERIFIED", qty=c.get("qty"))


def _contents(conn, rid, S):
    seen = set()

    def content(cid, **kw):
        if cid not in seen:
            seen.add(cid)
            _ins(conn, "master_contents", {"rev_id": rid, "content_id": cid, **{k: kw.get(k) for k in (
                "name", "kind", "difficulty", "min_level", "recommended_level", "unlock", "source_id")}})

    for b in S["squad"]["battles"]:
        content(_k("squad", b["battle"]), name=b["battle"], kind="결사대", min_level=b["min_level"], unlock=b["unlock"],
                source_id=b["evidence"]["doc"])
    for l in S["loot"]:
        content(_k("battle", l["battle"]), name=l["battle"], kind="전투", recommended_level=l["recommended_level"],
                source_id=l["doc"])
    for g in S["goddess_grace"]:
        cid = _k("grace", g["battle"], g["difficulty"])
        content(cid, name=g["battle"], kind="여신의 가호 대상 전투", difficulty=g["difficulty"],
                source_id=g["evidence"]["doc"])
        conn.execute("INSERT OR IGNORE INTO content_points VALUES (?,?,?,?,?,?,?)",
                     (rid, cid, "여신의 가호", g["points_pct"], g["max_pct"], g["status"], g["evidence"]["doc"]))


def _effects(conn, rid, S):
    for e in S["squad"]["achievement_effects"]:
        if e.get("duplicate_of"):
            _evi(conn, rid, "stat_effects", _k("squad", e["battle"], e["threshold"], e["stat"]), "value",
                 e["evidence"], "OFFICIAL")     # 중복 근거: 효과는 한 번만, 근거는 둘 다
            continue
        eid = _k("squad", e["battle"], e["threshold"], e["stat"])
        _ins(conn, "stat_effects", {"rev_id": rid, "effect_id": eid, "effect_source": "결사대 보유효과",
                                    "subject": e["battle"], "threshold": f"달성도 {e['threshold']}%", "stat": e["stat"],
                                    "value": str(e["value"]), "sum_group": e["stat"], "permanence": "영구(중복 적용)",
                                    "excluded_contents": None, "source_id": e["evidence"]["doc"]})
        _evi(conn, rid, "stat_effects", eid, "value", e["evidence"], "OFFICIAL")
    for i, x in enumerate(S["expedition"]):
        for stat, v in sorted(x["effects"].items()):
            if v:
                eid = _k("expedition", i + 1, stat)
                _ins(conn, "stat_effects", {"rev_id": rid, "effect_id": eid, "effect_source": "파르홀른 원정단",
                                            "subject": x["grade"], "threshold": f"105레벨 이상 {x['members_105']}",
                                            "stat": stat.strip("'"), "value": v, "sum_group": stat.strip("'"),
                                            "permanence": "원정단 등급 유지 중", "excluded_contents": None,
                                            "source_id": x["evidence"]["doc"]})


def _recipes(conn, rid, S):
    for i, c in enumerate(S["craft_changes"]):
        e = c["evidence"]
        rcp = _k(c["kind"], e["doc"], e["table"], e["row"])
        _ins(conn, "master_recipes", {"rev_id": rid, "recipe_id": rcp, "kind": c["kind"], "product": c.get("product") or "",
                                      "before_text": c.get("before"), "after_text": c.get("after"),
                                      "partial": int(bool(c.get("partial_recipe", True))), "source_id": e["doc"],
                                      "doc_table": e["table"], "doc_row": e["row"]})
        for l in c.get("after_lines") or []:
            conn.execute("INSERT OR IGNORE INTO recipe_lines (rev_id, recipe_id, item_id, qty, raw) VALUES (?,?,?,?,?)", (rid, rcp, l["item_id"], l["qty"], None))


def _box_rule(conn, rid, key, r, st, mode, kind):
    """구조 표 한 행 → 보상 규칙(고정 묶음·목록) + 품목 줄. 확률이 없는 목록은 줄 상태를 PROB_UNVERIFIED로 둔다."""
    subj = r.get("table_subject") if kind == "box_contents" else r.get("subject")
    _ins(conn, "reward_rules", {"rev_id": rid, "rule_id": key, "kind": kind,
                                "subject": f"{subj or r['heading'][:50]}" + (f" · {r.get('subject')}" if kind == "box_open" else ""),
                                "period": None, "draw_mode": mode, "choose_n": None, "source_id": r["doc"],
                                "doc_table": r["table"], "doc_row": r["row"], "status": st, "effective_from": r["date"]})
    for j, o in enumerate(r.get("outputs") or []):
        if o.get("item_id"):
            _ins(conn, "reward_lines", {"rev_id": rid, "rule_id": key, "line_no": j, "item_id": o["item_id"],
                                        "qty": o.get("qty"), "qty_alt": None, "qty_min": None, "qty_max": None,
                                        "prob_pct": None, "boost_doubles_prob": 0, "boost_only": 0,
                                        "status": "PROB_UNVERIFIED" if mode == "obtainable_only" else st})
    _evi(conn, rid, "reward_rules", key, "lines", {"doc": r["doc"], "table": r["table"], "row": r["row"]}, st)


# 다른 사실 표에 정형 열이 없는 시드: 원행을 table_facts에 행 단위로 둔다(관계를 JSON 파일 안에만 두지 않음).
SEED_FACTS = {"supply_gear": ("item", "level"), "ein_titles": ("title", None), "mission_resets": ("mission", None),
              "profession_grades": ("grade", "min"), "core_boost": ("target", None)}


def _seed_facts(conn, rid, S):
    for kind, (subj, stage) in SEED_FACTS.items():
        for i, r in enumerate(S[kind]):
            e = r["evidence"]
            vals = {k: v for k, v in r.items() if k != "evidence"}
            st = r.get("status", "OFFICIAL")
            _ins(conn, "table_facts", {"rev_id": rid, "fact_id": _k(kind, i + 1), "kind": kind, "subject": r[subj],
                                       "table_subject": None, "stage": "" if stage is None else str(r[stage]),
                                       "values_json": json.dumps(vals, ensure_ascii=False, sort_keys=True),
                                       "source_id": e["doc"], "doc_table": e.get("table"), "doc_row": e.get("row"),
                                       "status": st, "effective_from": r.get("guide_date")})
            _evi(conn, rid, "table_facts", _k(kind, i + 1), subj, e, st)


ST_STATUS = {"CURRENT": "OFFICIAL", "SUPERSEDED": "SUPERSEDED", "TEST_SERVER": "TEST_SERVER"}


def _structured(conn, rid, S):
    """패치 노트·가이드 구조 표. 현행(CURRENT)=OFFICIAL, 이전 공지=SUPERSEDED, 테스트 서버=TEST_SERVER로 보존."""
    for r in S["structured_tables"]:
        st = ST_STATUS[r["status"]]
        key = _k(r["kind"], r["doc"], r["table"], r["row"], r.get("item_no", 0))
        e = {"doc": r["doc"], "table": r["table"], "row": r["row"]}
        k = r["kind"]
        if k == "material_list":      # 표 하나 = 레시피 하나(행 = 재료 줄)
            rcp = _k("material_list", r["doc"], r["table"], r["status"])
            if conn.execute("SELECT 1 FROM master_recipes WHERE rev_id=? AND recipe_id=?", (rid, rcp)).fetchone() is None:
                _ins(conn, "master_recipes", {"rev_id": rid, "recipe_id": rcp, "kind": k,
                                              "product": r.get("table_subject") or r["heading"][:60],
                                              "before_text": r["heading"][:120], "after_text": None, "partial": 0,
                                              "source_id": r["doc"], "doc_table": r["table"], "doc_row": 0, "stage": "",
                                              "status": st, "effective_from": r["date"]})
            for m in r["materials"]:
                if m.get("item_id"):
                    conn.execute("INSERT OR IGNORE INTO recipe_lines (rev_id, recipe_id, item_id, qty, raw) VALUES "
                                 "(?,?,?,?,?)", (rid, rcp, m["item_id"], m["qty"], m["raw"]))
            _evi(conn, rid, "master_recipes", rcp, "materials:" + str(r["row"]), e, st)
        elif k in ("upgrade", "recipe", "polish_cost", "polish_stat"):
            _ins(conn, "master_recipes", {"rev_id": rid, "recipe_id": key, "kind": k, "product": r.get("subject") or r["heading"][:60],
                                          "before_text": r["heading"][:120],
                                          "after_text": json.dumps(r.get("values"), ensure_ascii=False) if r.get("values") else None,
                                          "partial": 0, "source_id": r["doc"], "doc_table": r["table"], "doc_row": r["row"],
                                          "stage": str(r.get("stage") or ""), "status": st, "effective_from": r["date"]})
            agg = {}
            for m in r["materials"]:
                if m.get("item_id"):
                    a = agg.setdefault(m["item_id"], [0, []])
                    a[0] = None if (a[0] is None or m["qty"] is None) else a[0] + m["qty"]
                    a[1].append(m["raw"])
            for iid_, (q, raws) in agg.items():
                _ins(conn, "recipe_lines", {"rev_id": rid, "recipe_id": key, "item_id": iid_, "qty": q, "raw": " + ".join(raws)})
            _evi(conn, rid, "master_recipes", key, "materials", e, st)
        elif k == "enhance_table":
            aid = "x" + key
            _ins(conn, "growth_actions", {"rev_id": rid, "action_id": aid, "kind": "item_enhance", "family": "item",
                                          "band": r["subject"], "equipment_level": None, "stage_from": (r["stage"] or 1) - 1,
                                          "stage_to": r["stage"], "fail_result": None, "curve_id": "c" + key,
                                          "in_window": 0, "status": st, "source_id": r["doc"], "effective_from": r["date"]})
            _ins(conn, "master_enhance_curves", {"rev_id": rid, "curve_id": "c" + key, "family": "item", "band": r["subject"],
                                                 "equipment_level": None, "stage_from": (r["stage"] or 1) - 1,
                                                 "stage_to": r["stage"], "success_rate_pct": r.get("rate_pct"),
                                                 "status": st, "source_id": r["doc"]})
            for m in r["materials"]:
                if m.get("item_id") and m["qty"] is not None:
                    conn.execute("INSERT OR IGNORE INTO cost_lines (rev_id, action_id, item_id, qty, status, source_id, doc_table, doc_row, doc_col) VALUES (?,?,?,?,?,?,?,?,?)",
                                 (rid, aid, m["item_id"], m["qty"], st, r["doc"], r["table"], r["row"], None))
            _evi(conn, rid, "growth_actions", aid, "cost·rate", e, st)
        elif k == "dismantle":
            fee = r["materials"][0] if r["materials"] else None
            for j, o in enumerate(r.get("outputs") or []):
                if o.get("item_id") and r.get("subject_item_id"):
                    _ins(conn, "conversions", {"rev_id": rid, "conversion_id": f"{key}:{j}", "kind": "dismantle",
                                               "input_item_id": r["subject_item_id"], "input_qty": 1,
                                               "output_item_id": o["item_id"], "output_qty": o["qty"],
                                               "source_id": r["doc"], "doc_table": r["table"], "doc_row": r["row"],
                                               "fee_item_id": fee["item_id"] if fee else None,
                                               "fee_qty": fee["qty"] if fee else None, "status": st,
                                               "effective_from": r["date"]})
        elif k == "shop":
            p = r["materials"][0] if r["materials"] else None
            if not p or not p.get("item_id") or p["qty"] is None:
                continue        # 화폐 미확인 행은 verification_backlog로 간다
            _ins(conn, "master_seals_shops", {"rev_id": rid, "shop_line_id": key, "shop": (r.get("shop_title") or r["heading"])[:60],
                                              "item_id": r["subject_item_id"], "qty_per_purchase": r.get("qty_per_purchase") or 1,
                                              "price_item_id": p["item_id"], "price": p["qty"], "limit_qty": r.get("limit"),
                                              "limit_period": r.get("limit_period"), "limit_owner": r.get("limit_owner"),
                                              "limit_kind": r.get("limit_kind") or "UNSTATED",
                                              "qty_inferred": int(bool(r.get("qty_inferred"))), "source_id": r["doc"],
                                              "doc_table": r["table"], "doc_row": r["row"], "limit_raw": r.get("limit_raw"),
                                              "status": st, "effective_from": r["date"]})
            _evi(conn, rid, "master_seals_shops", key, "price", e, st)
        elif k in ("piece_shop", "box_shop", "npc_price"):
            p = r["materials"][0] if r["materials"] else None
            if p and p.get("item_id") and p["qty"] is not None and r.get("subject_item_id"):
                shop = {"npc_price": "NPC 상점", "box_shop": (r.get("shop_title") or r["heading"])[:60]}.get(k, r.get("table_subject") or r["heading"][:60])
                _ins(conn, "master_seals_shops", {"rev_id": rid, "shop_line_id": key, "shop": shop,
                                                  "item_id": r["subject_item_id"], "qty_per_purchase": r.get("qty_per_purchase") or 1,
                                                  "price_item_id": p["item_id"], "price": p["qty"], "limit_qty": r.get("limit"),
                                                  "limit_period": r.get("limit_period"), "limit_owner": r.get("limit_owner"),
                                                  "limit_kind": r.get("limit_kind") or "UNSTATED",
                                                  "qty_inferred": int(bool(r.get("qty_inferred"))), "source_id": r["doc"],
                                                  "doc_table": r["table"], "doc_row": r["row"], "limit_raw": r.get("limit_raw"),
                                                  "status": st, "effective_from": r["date"]})
                _evi(conn, rid, "master_seals_shops", key, "price", e, st)
            if k == "npc_price":
                for o in r.get("outputs") or []:
                    if o.get("item_id") and r.get("subject_item_id") and o["qty"] is not None:
                        _ins(conn, "conversions", {"rev_id": rid, "conversion_id": key + ":sell", "kind": "npc_sell",
                                                   "input_item_id": r["subject_item_id"], "input_qty": 1,
                                                   "output_item_id": o["item_id"], "output_qty": o["qty"],
                                                   "source_id": r["doc"], "doc_table": r["table"], "doc_row": r["row"],
                                                   "fee_item_id": None, "fee_qty": None, "status": st,
                                                   "effective_from": r["date"]})
            if k == "box_shop" and r.get("outputs") and r.get("subject_item_id"):
                _box_rule(conn, rid, key + ":open", r, st, "fixed_bundle", "box_open")
        elif k in ("battle_gold", "profession_bonus", "item_list"):
            kind = {"battle_gold": "battle_gold", "profession_bonus": "profession_bonus", "item_list": "box_contents"}[k]
            mode = "obtainable_only" if k == "item_list" else "fixed_bundle"
            _box_rule(conn, rid, key, r, st, mode, kind)
        elif k == "item_link":
            if r.get("subject_item_id"):
                link = "use" if "사용처" in (r.get("link") or "") else "source"
                for j, line in enumerate(r.get("lines") or []):
                    _ins(conn, "item_links", {"rev_id": rid, "link_id": f"{key}:{j}", "item_id": r["subject_item_id"],
                                              "link": link, "text": line, "source_id": r["doc"], "doc_table": r["table"],
                                              "doc_row": r["row"], "status": st, "effective_from": r["date"]})
        elif k in ("infuse", "material_matrix"):
            if k == "infuse":
                rcp, product, mats = key, r.get("subject"), r["materials"]
                _ins(conn, "master_recipes", {"rev_id": rid, "recipe_id": rcp, "kind": "required_material", "product": product,
                                              "before_text": r["heading"][:120], "after_text": None, "partial": 0,
                                              "source_id": r["doc"], "doc_table": r["table"], "doc_row": r["row"],
                                              "stage": "", "status": st, "effective_from": r["date"]})
                for m in mats:
                    if m.get("item_id"):
                        _ins(conn, "recipe_lines", {"rev_id": rid, "recipe_id": rcp, "item_id": m["item_id"],
                                                    "qty": m["qty"], "raw": m["raw"]})
            else:      # 행=재료, 열=산출물: 열마다 레시피 하나
                for col, q in (r.get("values") or {}).items():
                    rcp = _k("matrix", r["doc"], r["table"], col, r["status"])
                    if conn.execute("SELECT 1 FROM master_recipes WHERE rev_id=? AND recipe_id=?", (rid, rcp)).fetchone() is None:
                        _ins(conn, "master_recipes", {"rev_id": rid, "recipe_id": rcp, "kind": "material_matrix",
                                                      "product": col, "before_text": r["heading"][:120], "after_text": None,
                                                      "partial": 0, "source_id": r["doc"], "doc_table": r["table"],
                                                      "doc_row": 0, "stage": "", "status": st, "effective_from": r["date"]})
                    if r.get("subject_item_id"):
                        _ins(conn, "recipe_lines", {"rev_id": rid, "recipe_id": rcp, "item_id": r["subject_item_id"],
                                                    "qty": q, "raw": None})
            _evi(conn, rid, "master_recipes", key, "materials", e, st)
        elif k in ("gold_split", "fail_bonus_matrix"):
            _ins(conn, "table_facts", {"rev_id": rid, "fact_id": key, "kind": k, "subject": r.get("subject"),
                                       "table_subject": r.get("table_subject"), "stage": str(r.get("stage") or ""),
                                       "values_json": json.dumps(r.get("values") or {}, ensure_ascii=False, sort_keys=True),
                                       "source_id": r["doc"], "doc_table": r["table"], "doc_row": r["row"], "status": st,
                                       "effective_from": r["date"]})
        elif k in ("reward_change", "grade_reward", "loot_list"):
            mode = "obtainable_only" if k == "loot_list" else "fixed_bundle"
            _ins(conn, "reward_rules", {"rev_id": rid, "rule_id": key, "kind": k,
                                        "subject": f"{r['heading'][:50]} · {r.get('subject')} {r.get('stage') or ''}".strip(),
                                        "period": None, "draw_mode": mode, "choose_n": None, "source_id": r["doc"],
                                        "doc_table": r["table"], "doc_row": r["row"], "status": st,
                                        "effective_from": r["date"]})
            outs = r.get("outputs") or []
            if k == "loot_list" and r.get("subject_item_id"):
                outs = [{"item_id": r["subject_item_id"], "qty": None}]
            for j, o in enumerate(outs):
                if o.get("item_id"):
                    _ins(conn, "reward_lines", {"rev_id": rid, "rule_id": key, "line_no": j, "item_id": o["item_id"],
                                                "qty": o.get("qty"), "qty_alt": None, "qty_min": None, "qty_max": None,
                                                "prob_pct": None, "boost_doubles_prob": 0, "boost_only": 0,
                                                "status": "QTY_PROB_UNVERIFIED" if k == "loot_list" else st})


def counts(conn, rid):
    out = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        cols = [c[1] for c in conn.execute(f"PRAGMA table_info({t})")]
        if "rev_id" in cols:
            out[t] = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE rev_id = ?", (rid,)).fetchone()[0]
    return out


def rollback_revision(conn, rid):
    """판 하나를 지우고 직전 판을 다시 active로 둔다(한 트랜잭션). 실험·원장이 그 판을 쓰면 거부한다."""
    used = conn.execute("SELECT COUNT(*) FROM scenarios WHERE rev_id = ?", (rid,)).fetchone()[0]
    if used:
        raise LoadError(f"판 {rid}을 쓰는 시나리오 {used}개가 있어 되돌릴 수 없습니다")
    order = ["recipe_lines", "master_recipes", "outcome_lines", "outcome_rules", "claim_rules", "content_points",
             "master_contents", "verification_backlog", "level_stat_bonuses", "master_levels", "stat_effects",
             "limit_rules", "reward_lines", "reward_rules", "conversions", "master_seals_shops", "prob_lines",
             "prob_tables", "bonus_curves", "cost_lines", "growth_actions", "master_enhance_curves",
             "field_conflicts", "field_evidence", "master_items", "sources", "data_revisions"]
    try:
        conn.execute("BEGIN")
        for t in order:
            conn.execute(f"DELETE FROM {t} WHERE rev_id = ?", (rid,))
        prev = conn.execute("SELECT MAX(rev_id) FROM data_revisions").fetchone()[0]
        if prev is not None:
            conn.execute("UPDATE data_revisions SET status = CASE WHEN rev_id = ? THEN 'active' ELSE 'superseded' END",
                         (prev,))
        conn.execute("COMMIT")
        return prev
    except Exception:
        conn.execute("ROLLBACK")
        raise


def rebuild(path, seeds_dir=SEEDS):
    """DB 파일을 처음부터 다시 만든다(같은 시드 → 같은 행)."""
    p = Path(path)
    if p.exists():
        p.unlink()
    conn = connect(p)
    install(conn)
    load_revision(conn, seeds_dir=seeds_dir)
    return conn


def active_revision(conn):
    row = conn.execute("SELECT rev_id FROM data_revisions WHERE status = 'active'").fetchone()
    return row[0] if row else None
